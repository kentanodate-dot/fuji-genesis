"""長時間試験の合否の判定（tools/soak_judge.py）のテスト。合成の記録で: 合格・監視の間隔・予期しない異常・配信枠・記録が無い時の保留。skip しない。"""
import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from tools import soak_judge as SJ


class TestSoakJudge(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(dir="/tmp"))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def make(self, n=730, step=60, gap_at=None, unexpected=False, slot_len=42900, kills=(21600,), restarts=1, crash=(10800, 32400)):
        t0 = 1_800_000_000
        rows, t = [], t0
        for k in range(n):
            t += step + (35 if gap_at is not None and k == gap_at else 0)
            rows.append({"run_s": t - t0, "wall": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)), "eseq_gaps": 0, "duplicate_ids": 0,
                         "events": 100 + k, "kills": list(kills), "restarts": restarts, "page_crashes": list(crash), "gave_up": False,
                         "record": {"fps": 30.0, "bytes": 8_000_000}, "season": 1 if k < 100 else 2, "free_gb": 30.0, "live_rss_mb": 90,
                         "mem_avail_mb": 5000})
        (self.d / "metrics.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        wd = []
        for c in crash:
            wd += [{"t": t0 + c + 20, "kind": "検知", "state": "描画の停止", "intended": True}, {"t": t0 + c + 25, "kind": "復帰", "intended": True}]
        if unexpected:
            wd += [{"t": t0 + 5000, "kind": "検知", "state": "通信の停止", "intended": False}, {"t": t0 + 5005, "kind": "復帰", "intended": False}]
        (self.d / "watchdog.jsonl").write_text("\n".join(json.dumps(x) for x in wd) + "\n")
        (self.d / "longrun.log").write_text("".join(f"x 博物館の同期 code=0 1.0 秒\n" for _ in range(24)), encoding="utf-8")
        (self.d / "rotation.json").write_text(json.dumps({"slots": [
            {"part": 1, "state": "終了", "duration_status": "within" if slot_len < 43200 else "over", "final": True, "length_s": slot_len,
             "ann": {"himari": True, "chat": True, "desc": True}}, {"part": 2, "state": "配信中"}]}), encoding="utf-8")
        (self.d / "youtube_mock.json").write_text(json.dumps({"broadcasts": {"a": {"tag": "r-P01"}, "b": {"tag": "r-P02"}}}))

    def judge(self):
        return SJ.judge(self.d, 12, 1, 2, True, 1)

    def test_pass(self):
        self.make()
        r = self.judge()
        self.assertEqual(r["verdict"], "PASS", [c for c in r["checks"] if c["result"] != "PASS"])

    def test_metric_gap_fails(self):
        self.make(gap_at=300)
        r = self.judge()
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(next(c for c in r["checks"] if c["name"] == "監視の記録の間隔")["result"], "FAIL")

    def test_unexpected_anomaly_and_restart_fail(self):
        self.make(unexpected=True, restarts=2)
        names = {c["name"] for c in self.judge()["checks"] if c["result"] == "FAIL"}
        self.assertIn("予期しない異常", names)
        self.assertIn("本体の障害注入と再開", names)                       # 予期しない再開がある

    def test_slot_over_12h_fails(self):
        self.make(slot_len=43210)
        self.assertEqual(next(c for c in self.judge()["checks"] if c["name"] == "配信枠の分割")["result"], "FAIL")

    def test_short_run_and_missing_records_hold(self):
        self.make(n=100)
        self.assertEqual(next(c for c in self.judge()["checks"] if c["name"] == "時間")["result"], "FAIL")
        (self.d / "watchdog.jsonl").unlink()
        (self.d / "rotation.json").unlink()
        r = self.judge()
        self.assertIn("HOLD", [c["result"] for c in r["checks"]])
        (self.d / "metrics.jsonl").unlink()
        self.assertEqual(self.judge()["verdict"], "HOLD")                   # 記録が無ければ合格にしない


if __name__ == "__main__":
    unittest.main()
