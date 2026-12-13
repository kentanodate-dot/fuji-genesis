"""データ契約のテスト（GPT_TASK:009-2）。事件の種類・重要度・ID・座標・重複防止、構造化記録、期の地図。skip しない。"""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from sim import maps
from sim.sim import EVENT_TYPE, EXTRA_EVENT_TYPES, Sim


class TestContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = Sim(1)
        while s.t < 6 * 3600:
            s.step()
        cls.s = s

    def test_events_are_machine_readable(self):
        s = self.s
        self.assertTrue(s.events)
        for i, e in enumerate(s.events):
            self.assertEqual(e["id"], f"S{s.season}-E{i}")              # 永続 ID は順番と一致
            self.assertIn(e["type"], set(EVENT_TYPE.values()) | EXTRA_EVENT_TYPES | {"その他"})
            self.assertIn(e["level"], (1, 2, 3))
            self.assertIsInstance(e["t"], int)
            if "x" in e:
                self.assertTrue(0 <= e["x"] < s.world.w and 0 <= e["y"] < s.world.h)
        self.assertTrue(any(e["level"] == 3 for e in s.events))         # 世界で初めて・最初の誕生など

    def test_event_dedupe_and_coordinates(self):
        s = self.s
        st = next(x for x in s.settle.list if x["alive"])
        n0 = len(s.events)
        e1 = s.event("テストの事件", settlement=st["id"])
        e2 = s.event("テストの事件", settlement=st["id"])
        self.assertIs(e1, e2)                                            # 同じ時刻・同じ文は 1 つ
        self.assertEqual(len(s.events), n0 + 1)
        self.assertEqual((e1["x"], e1["y"]), (st["x"], st["y"]))         # 関係する物の実際の位置
        s.events.pop()

    def test_history_has_structured_records(self):
        from sim.seasons import write_history
        d = Path(tempfile.mkdtemp(dir="/tmp"))
        write_history(d, self.s)
        kinds = {json.loads(l)["kind"] for l in open(d / f"history_S{self.s.season}.jsonl", encoding="utf-8")}
        self.assertTrue({"event", "person", "settlement"} <= kinds)
        rows = [json.loads(l) for l in open(d / f"history_S{self.s.season}.jsonl", encoding="utf-8")]
        ev = [r for r in rows if r["kind"] == "event"]
        self.assertTrue(all("type" in r and "level" in r for r in ev))

    def test_season_map(self):
        d = Path(tempfile.mkdtemp(dir="/tmp"))
        n = maps.write(d, self.s, "start")
        self.assertLess(n, 2_000_000)                                    # 軽い（数十 KB 程度）
        z = np.load(d / f"map_S{self.s.season}_start.npz")
        self.assertEqual(z["terrain"].shape, (self.s.world.h, self.s.world.w))
        js = json.loads((d / f"map_S{self.s.season}_start.json").read_text(encoding="utf-8"))
        self.assertEqual(js["schema_version"], maps.SCHEMA)
        self.assertTrue(all(x["id"].startswith(f"S{self.s.season}-ST") for x in js["settlements"]))
        self.assertFalse(list(d.glob("*.tmp")))                          # 一時ファイルは残らない


class TestUpgrade(unittest.TestCase):
    def test_old_save_gets_missing_fields_and_modules(self):
        s = Sim(1)
        for _ in range(360):
            s.step()
        for f in ("goal_met", "crimes", "friend", "desire"):          # 古い保存（欄がない）
            delattr(s, f)
        for m in ("info", "orgs", "lifeai", "law"):
            delattr(s, m)
        s.upgrade()
        self.assertTrue((s.friend[: s.n] == -1).all())                   # 関係は「なし」から
        self.assertTrue(hasattr(s, "law") and hasattr(s, "lifeai"))
        a = np.nonzero(s.alive[: s.n])[0]
        self.assertTrue((s.desire[a].sum(axis=1) > 0).all())             # 生きている人の欲望を補う
        for _ in range(60):
            s.step()                                                     # そのまま進められる
        self.assertEqual(s.economy.audit_ok(), {})


if __name__ == "__main__":
    unittest.main()
