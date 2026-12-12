"""実時間 runner と観戦画面用データのテスト（GPT_TASK:009-4）。skip しない。"""
import json
import tempfile
import time
import unittest
from pathlib import Path

from sim.live import Live, resume
from sim.sim import Sim


class TestLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = Sim(1)
        while s.t < 6 * 3600:
            s.step()
        cls.base = s

    def make(self):
        import copy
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
        self.assertEqual(st["world"], "seed1")
        self.assertEqual(len(st["density"]), (512 // st["density_grid"]) ** 2)
        self.assertEqual(sum(st["density"]), st["pop"])                  # 密度の合計 = 人口
        self.assertFalse(list(d.glob("*.tmp")))                          # 書きかけは残らない
        text = (d / "state.json").read_text(encoding="utf-8") + (d / "stats.json").read_text(encoding="utf-8")
        for secret in ("GITHUB_TOKEN", "password", "api_key"):
            self.assertNotIn(secret, text)

    def test_events_once_and_resume_continues(self):
        lv, d = self.make()
        lv.run(3)
        t0, seq0 = lv.sim.t, lv.seq
        ids = [json.loads(l)["id"] for l in (d / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(ids), len(set(ids)))                        # 同じ事件は 1 回だけ
        time.sleep(0.2)
        lv2 = resume(d / "state.pkl.gz", d, 1e6)                         # 止めた所から
        self.assertEqual((lv2.sim.t, lv2.seq), (t0, seq0))               # 止めている間はゲームの時間も止まる
        lv2.run(2)
        ids2 = [json.loads(l)["id"] for l in (d / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(ids2), len(set(ids2)))                      # 再開しても重複しない
        self.assertEqual(lv2.seq, seq0 + 2)
        self.assertEqual(lv2.sim.economy.audit_ok(), {})

    def test_serve_reads_only_and_hides_partial_line(self):
        import threading
        from http.server import ThreadingHTTPServer
        from urllib.request import urlopen
        from urllib.error import HTTPError
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "viewer"))
        import serve
        lv, d = self.make()
        lv.run(2)
        with open(d / "events.jsonl", "a", encoding="utf-8") as f:
            f.write('{"id": "書きかけ')                                    # 書きかけの行
        srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.make_handler(d))
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            port = srv.server_address[1]
            r = json.loads(urlopen(f"http://127.0.0.1:{port}/api/events?after=0").read())
            self.assertTrue(all(e["id"] != "書きかけ" for e in r["events"]))
            with self.assertRaises(HTTPError):
                urlopen(f"http://127.0.0.1:{port}/data/state.pkl.gz")    # 保存の中身は出さない
            with self.assertRaises(HTTPError):
                urlopen(f"http://127.0.0.1:{port}/data/../../etc/passwd")
        finally:
            srv.shutdown()


if __name__ == "__main__":
    unittest.main()
