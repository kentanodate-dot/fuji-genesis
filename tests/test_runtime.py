"""実行まわり: 途中集計の形式・保存の例外・保存と復元（GPT_TASK:003-6）。"""
import json
import os
import tempfile
import unittest

import numpy as np

from sim import checkpoint
from sim.run import _plain, run
from sim.sim import Sim


class TestRuntime(unittest.TestCase):
    def test_snapshot_row_is_json_with_audit(self):
        s = Sim(1)
        while s.t < 2 * 3600:
            s.step()
        row = s.snapshot()
        row["audit_bad"] = s.economy.audit_ok()
        row["x"] = np.float32(1.5)                                    # numpy の数値が混ざっても書ける
        text = json.dumps(row, ensure_ascii=False, default=_plain)
        back = json.loads(text)
        for k in ("t_h", "pop", "economy", "nations", "audit_bad"):
            self.assertIn(k, back)
        self.assertEqual(back["audit_bad"], {})

    def test_run_writes_live_rows(self):
        with tempfile.TemporaryDirectory() as d:
            live = os.path.join(d, "live.jsonl")
            r = run(3, 1.0, every_h=0.5, live=live)
            rows = [json.loads(l) for l in open(live, encoding="utf-8")]
            self.assertGreaterEqual(len(rows), 2)
            self.assertTrue(all("audit_bad" in x for x in rows))
            self.assertIn("wall_s", r)

    def test_unserializable_value_raises_clearly(self):
        with self.assertRaises(TypeError):
            json.dumps({"bad": object()}, default=lambda o: (_ for _ in ()).throw(TypeError("書けない値")))

    def test_checkpoint_restore_continues_identically(self):
        a = Sim(4)
        while a.t < 6 * 3600:
            a.step()
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "cp.pkl.gz")
            checkpoint.save(a, p)
            b = checkpoint.load(p)
        for s in (a, b):                                               # 止めずに続けた a と、保存から戻した b
            while s.t < 8 * 3600:
                s.step()
        self.assertEqual(json.dumps(a.snapshot(), default=_plain), json.dumps(b.snapshot(), default=_plain))
        self.assertEqual(b.economy.audit_ok(), {})


    def test_checkpoint_refuses_untrusted_places(self):
        with self.assertRaises(PermissionError):
            checkpoint.load("https://example.com/cp.pkl.gz")
        with self.assertRaises(PermissionError):
            checkpoint.load("/etc/passwd")


if __name__ == "__main__":
    unittest.main()
