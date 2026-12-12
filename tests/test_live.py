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
