"""実時間 runner と観戦画面用データのテスト（GPT_TASK:009-4・010-1 復旧）。skip しない。"""
import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np

from sim.live import Live, RecoveryError, resume
from sim.sim import Sim


def lines(d):
    return [json.loads(l) for l in (d / "events.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]


def extinct(s):
    """テスト用: 全員が寿命で亡くなり、終焉が終わった状態にする（記録つき）。"""
    a = np.nonzero(s.alive[: s.n])[0]
    s.alive[a] = False
    s.mark_dead(a, 1)
    s.stats["deaths_age"] += int(a.size)
    s.endtimes.phase = "全滅"
    s.endtimes.extinct_t = s.t


class TestLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = Sim(1)
        while s.t < 6 * 3600:
            s.step()
        cls.base = s

    def make(self):
        d = Path(tempfile.mkdtemp(dir="/tmp"))
        return Live(copy.deepcopy(self.base), d, speed=1e6), d

    def test_outputs_are_complete_and_public(self):
        lv, d = self.make()
        lv.run(5)
        for name in ("state.json", "stats.json", "events.jsonl", "terrain.png", "territory.png", "map_S1_start.json"):
            self.assertTrue((d / name).exists(), name)
        st = json.loads((d / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(st["schema_version"], 1)
        self.assertEqual(st["seq"], 5)
        self.assertTrue(st["world"].startswith("seed1-"))               # 世界 ID（seed＋作った時の乱数）
        self.assertEqual(sum(st["density"]), st["pop"])
        self.assertFalse(list(d.glob("*.tmp")))
        text = (d / "state.json").read_text(encoding="utf-8") + (d / "stats.json").read_text(encoding="utf-8")
        for secret in ("GITHUB_TOKEN", "password", "api_key"):
            self.assertNotIn(secret, text)

    def test_crash_recovery_replays_without_rollback_or_duplicates(self):
        lv, d = self.make()
        lv.run(3)                                                        # 正常に保存した所
        ck = d / "state.pkl.gz"
        saved = d / "saved.pkl.gz"
        shutil.copy(ck, saved)
        for _ in range(4):                                               # 保存せずに 4 ティック公開 → 異常終了
            lv.tick()
        pub = json.loads((d / "state.json").read_text(encoding="utf-8"))
        ev_before = lines(d)
        shutil.copy(saved, ck)                                           # 1 分ごとの保存なので、保存は公開より古い
        lv2 = resume(ck, d, 1e6)
        self.assertEqual(lv2.seq, 3)
        self.assertEqual(lv2.pub_seq, pub["seq"])
        for _ in range(4):                                               # 公開済みの所までは書かない
            lv2.tick()
            self.assertEqual(json.loads((d / "state.json").read_text(encoding="utf-8"))["seq"], pub["seq"])   # seq は戻らない
        lv2.tick()
        self.assertEqual(json.loads((d / "state.json").read_text(encoding="utf-8"))["seq"], pub["seq"] + 1)
        ev = lines(d)
        es = [e["eseq"] for e in ev]
        self.assertEqual(es, sorted(set(es)))                            # 重複なし・順番どおり
        self.assertEqual([e["text"] for e in ev[: len(ev_before)]], [e["text"] for e in ev_before])   # 公開済みは書き直さない
        self.assertEqual(lv2.sim.economy.audit_ok(), {})

    def test_replay_is_deterministic(self):
        lv, d = self.make()
        lv.run(2)
        a = copy.deepcopy(lv.sim)
        b = copy.deepcopy(lv.sim)
        for _ in range(6):
            a.step()
            b.step()
        self.assertEqual([e["text"] for e in a.events], [e["text"] for e in b.events])   # 同じ保存からは同じ結果
        self.assertTrue(np.array_equal(a.x[: a.n], b.x[: b.n]))

    def test_corrupted_checkpoint_uses_backup(self):
        lv, d = self.make()
        lv.run(2)
        lv.checkpoint()                                                  # 前の保存は .bak に
        (d / "state.pkl.gz").write_bytes(b"broken")
        lv2 = resume(d / "state.pkl.gz", d, 1e6)
        self.assertGreaterEqual(lv2.seq, 2)
        (d / "state.pkl.gz.bak").write_bytes(b"broken")
        with self.assertRaises(RecoveryError):                           # 両方壊れていれば止まる（作り直さない）
            resume(d / "state.pkl.gz", d, 1e6)

    def test_other_world_is_refused(self):
        lv, d = self.make()
        lv.run(2)
        other = Live(copy.deepcopy(self.base), Path(tempfile.mkdtemp(dir="/tmp")), speed=1e6)
        other.run(1)
        shutil.copy(other.out / "state.pkl.gz", d / "x.pkl.gz")
        with self.assertRaises(RecoveryError):                           # 別の世界の保存で、この出力を続けない
            resume(d / "x.pkl.gz", d, 1e6)

    def test_season_switch_keeps_event_cursor_and_survives_stop(self):
        lv, d = self.make()
        lv.run(2)
        n1 = len(lines(d))
        extinct(lv.sim)
        lv.tick()                                                        # 全滅 → 期を締めて次の期の世界を作り、保存
        self.assertEqual(lv.sim.season, 2)
        self.assertEqual(lv.season_seen, 1)                              # 始まりの公開はまだ
        lv2 = resume(d / "state.pkl.gz", d, 1e6)                         # 切替の直後に止まった
        self.assertEqual(lv2.sim.season, 2)
        lv2.tick()                                                       # 再開すると始まりの公開からやり直す
        self.assertTrue((d / "map_S2_start.json").exists())
        self.assertEqual(lv2.season_seen, 2)
        ev = lines(d)
        self.assertGreaterEqual(len(ev), n1)                             # 期が変わっても空にしない
        es = [e["eseq"] for e in ev]
        self.assertEqual(es, sorted(set(es)))
        self.assertIn(2, {e["season"] for e in ev})
        self.assertTrue((d / "legacy_S1.pkl.gz").exists())

    def test_serve_cursor_incremental_and_hides_partial_line(self):
        import sys
        import threading
        from http.server import ThreadingHTTPServer
        from urllib.error import HTTPError
        from urllib.request import urlopen
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "viewer"))
        import serve
        lv, d = self.make()
        lv.run(2)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.make_handler(d))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            port = srv.server_address[1]
            get = lambda a: json.loads(urlopen(f"http://127.0.0.1:{port}/api/events?after={a}").read())
            r = get(0)
            got = [e["eseq"] for e in r["events"]]
            while r["events"]:
                r = get(r["next"])
                got += [e["eseq"] for e in r["events"]]
            self.assertEqual(got, [e["eseq"] for e in lines(d)])          # 続きから全部・重複なし
            with open(d / "events.jsonl", "a", encoding="utf-8") as f:
                f.write('{"eseq": 999999, "id": "書きかけ')
            self.assertEqual(get(got[-1])["events"], [])                 # 書きかけの行は返さない
            with self.assertRaises(HTTPError):
                urlopen(f"http://127.0.0.1:{port}/data/state.pkl.gz")
        finally:
            srv.shutdown()


if __name__ == "__main__":
    unittest.main()


class TestRecoveryP0(unittest.TestCase):
    """GPT_REVIEW:010 の P0（GPT_TASK:011-1）。"""
    @classmethod
    def setUpClass(cls):
        s = Sim(1)
        while s.t < 6 * 3600:
            s.step()
        cls.base = s

    def make(self, ticks=3):
        d = Path(tempfile.mkdtemp(dir="/tmp"))
        lv = Live(copy.deepcopy(self.base), d, speed=1e6)
        lv.run(ticks)
        return lv, d

    def api(self, d):
        import sys
        import threading
        from http.server import ThreadingHTTPServer
        from urllib.request import urlopen
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "viewer"))
        import serve
        srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.make_handler(d))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            port = srv.server_address[1]
            got, nxt = [], 0
            while True:
                r = json.loads(urlopen(f"http://127.0.0.1:{port}/api/events?after={nxt}").read())
                if not r["events"]:
                    return got, r["broken"]
                got += r["events"]
                nxt = r["next"]
        finally:
            srv.shutdown()

    def test_partial_line_resume_new_events_api(self):
        lv, d = self.make()
        with open(d / "events.jsonl", "a", encoding="utf-8") as f:
            f.write('{"eseq": 99999, "id": "書きか')                   # SIGKILL で残った書きかけ
        lv2 = resume(d / "state.pkl.gz", d, 1e6)
        for _ in range(30):
            lv2.tick()
        rows = [json.loads(l) for l in (d / "events.jsonl").read_text(encoding="utf-8").splitlines()]   # どの行も読める
        es = [e["eseq"] for e in rows]
        self.assertEqual(es, list(range(1, len(es) + 1)))                # 1 ずつ増える（書きかけと新しい行が連結しない）
        got, broken = self.api(d)
        self.assertIsNone(broken)
        self.assertEqual([e["eseq"] for e in got], es)                   # API で全部取れる

    def test_middle_corruption_stops_without_erasing(self):
        lv, d = self.make()
        p = d / "events.jsonl"
        lines = p.read_text(encoding="utf-8").splitlines(keepends=True)
        lines[1] = '{"壊れた行\n'
        p.write_text("".join(lines), encoding="utf-8")
        size = p.stat().st_size
        with self.assertRaises(RecoveryError):
            resume(d / "state.pkl.gz", d, 1e6)                           # 止めて知らせる
        self.assertEqual(p.stat().st_size, size)                         # 履歴は消さない
        got, broken = self.api(d)
        self.assertIsNotNone(broken)                                     # 画面のサーバーも壊れていると知らせる
        self.assertEqual(len(got), 1)

    def test_replayed_event_must_match_published(self):
        lv, d = self.make(2)
        saved = (d / "state.pkl.gz").read_bytes()
        e0 = lv.eseq
        for _ in range(2000):                                            # 事件が起きるまで進める
            lv.tick()
            if lv.eseq > e0:
                break
        self.assertGreater(lv.eseq, e0)
        n_ticks = lv.seq
        p = d / "events.jsonl"
        rows = p.read_text(encoding="utf-8").splitlines()
        k = next(i for i, l in enumerate(rows) if json.loads(l)["eseq"] > e0)
        r = json.loads(rows[k]); r["text"] = "改ざんされた文"
        rows[k] = json.dumps(r, ensure_ascii=False)
        p.write_text("\n".join(rows) + "\n", encoding="utf-8")
        (d / "state.pkl.gz").write_bytes(saved)                          # 古い保存から
        lv2 = resume(d / "state.pkl.gz", d, 1e6)
        with self.assertRaises(RecoveryError):                           # 番号だけで飛ばさずに止める
            for _ in range(n_ticks + 2):
                lv2.tick()

    def test_other_world_detected_before_first_state(self):
        d = Path(tempfile.mkdtemp(dir="/tmp"))
        (d / "world.json").write_text(json.dumps({"world": "seed1-ffffffff"}), encoding="utf-8")
        lv = Live(copy.deepcopy(self.base), d, speed=1e6)
        lv.checkpoint()
        with self.assertRaises(RecoveryError):                           # state.json が無くても別の世界を混ぜない
            resume(d / "state.pkl.gz", d, 1e6)
        with self.assertRaises(RecoveryError):
            lv.run(1)

    def test_trusted_path_boundary(self):
        from sim.live import _load
        with self.assertRaises(PermissionError):
            _load(Path("/tmpevil/state.pkl.gz"))                        # /tmp の前方一致では通さない

    def test_upgraded_replay_is_deterministic(self):
        a = copy.deepcopy(self.base)
        for f in ("goal_met", "crimes", "desire"):
            delattr(a, f)
        for m in ("lifeai", "law"):
            delattr(a, m)
        b = copy.deepcopy(a)
        a.upgrade(); b.upgrade()
        for _ in range(60):
            a.step(); b.step()
        self.assertEqual([e["text"] for e in a.events], [e["text"] for e in b.events])

    def test_kill_at_every_season_switch_stage(self):
        import os
        import subprocess
        import sys
        root = str(Path(__file__).resolve().parent.parent)
        for stage in ("after_finalize", "after_history", "after_legacy", "after_new_season_checkpoint", "season_start_mid"):
            lv, d = self.make(2)
            extinct(lv.sim)
            lv.checkpoint()
            code = ("from pathlib import Path; from sim.live import resume; "
                    f"lv = resume(Path('{d}') / 'state.pkl.gz', Path('{d}'), 1e6); lv.run(3)")
            r = subprocess.run([sys.executable, "-c", code], cwd=root, env={**os.environ, "FG_CRASH_AT": stage}, timeout=600)
            self.assertEqual(r.returncode, 9, stage)                     # 実際のプロセスがその段階で強制終了
            lv2 = resume(d / "state.pkl.gz", d, 1e6)
            for _ in range(3):
                lv2.tick()
            self.assertEqual(lv2.sim.season, 2, stage)
            st = json.loads((d / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(st["season"], 2, stage)                     # 状態・地図・引き継ぎ・歴史の世代がそろう
            self.assertTrue((d / "map_S2_start.json").exists(), stage)
            self.assertTrue((d / "legacy_S1.pkl.gz").exists(), stage)
            self.assertTrue((d / "history_S1.jsonl").exists(), stage)
            rows = [json.loads(l) for l in (d / "events.jsonl").read_text(encoding="utf-8").splitlines()]
            es = [e["eseq"] for e in rows]
            self.assertEqual(es, list(range(1, len(es) + 1)), stage)     # 事件は重複も欠けもない
            self.assertEqual(st["eseq"], es[-1], stage)


class TestRecoveryLongLines(unittest.TestCase):
    def test_repair_tail_keeps_history_behind_long_line(self):
        from sim.live import repair_tail
        d = Path(tempfile.mkdtemp(dir="/tmp"))
        p = d / "events.jsonl"
        big = json.dumps({"eseq": 1, "id": "S1-E0", "text": "あ" * (1 << 20)}, ensure_ascii=False)   # 1MiB を超える 1 行
        p.write_text(big + "\n" + '{"eseq": 2, "id": "書きか', encoding="utf-8")
        cut = repair_tail(p)
        self.assertGreater(cut, 0)
        rows = p.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(rows), 1)                                   # 長い行の前の履歴は消さない
        self.assertEqual(json.loads(rows[0])["eseq"], 1)

    def test_replay_checks_every_field(self):
        s = Sim(1)
        while s.t < 6 * 3600:
            s.step()
        d = Path(tempfile.mkdtemp(dir="/tmp"))
        lv = Live(s, d, speed=1e6)
        lv.run(2)
        saved = (d / "state.pkl.gz").read_bytes()
        e0 = lv.eseq
        for _ in range(2000):
            lv.tick()
            if lv.eseq > e0:
                break
        n_ticks = lv.seq
        rows = (d / "events.jsonl").read_text(encoding="utf-8").splitlines()
        k = next(i for i, l in enumerate(rows) if json.loads(l)["eseq"] > e0)
        r = json.loads(rows[k]); r["t"] = r["t"] + 1                     # 文は同じで時刻だけ違う
        rows[k] = json.dumps(r, ensure_ascii=False)
        (d / "events.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
        (d / "state.pkl.gz").write_bytes(saved)
        lv2 = resume(d / "state.pkl.gz", d, 1e6)
        with self.assertRaises(RecoveryError):                           # 全項目で照合する
            for _ in range(n_ticks + 2):
                lv2.tick()
