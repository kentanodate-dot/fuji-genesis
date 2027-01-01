"""046-A: 終焉の生存者の名前の保存・復元・補完名（博物館の読み取りだけ。原本は変えない）。"""
import json
import tempfile
import unittest
from pathlib import Path

from museum import build as B
from tools import name_audit


def _w(p: Path, rows):
    p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")


def person(pid, name, soul=None, **kw):
    return {"kind": "person", "id": pid, "name": name, "soul": soul or f"soul-{pid}", "species": "エルフ", "sex": 0, "born_t": 0, "died_t": 10,
            "cause": "病死", "mother": None, "father": None, "settlement": None, "nation": None, "kills": 0, "hero": False, "display_name": None, **kw}


class NamesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.src, self.out = self.tmp / "src", self.tmp / "out"
        self.src.mkdir()
        roster1 = [{"soul": "soul-S1-P5", "person": "S1-P5", "species": "エルフ", "name": None, "default_name": "名もなき生存者（S1-P5）"},
                   {"soul": "soul-S1-P6", "person": "S1-P6", "species": "人間", "name": "ハナ", "default_name": "名もなき生存者（S1-P6）", "birth_name": "ミカ"},
                   {"soul": "soul-S1-P7", "person": "S1-P7", "species": "人間", "name": None, "default_name": "名もなき生存者（S1-P7）"}]   # P7 は歴史に無い＝復元不能
        _w(self.src / "history_S1.jsonl", [person("S1-P5", "リュシア"), person("S1-P6", "ミカ"),
                                           {"kind": "title", "person": "S1-P5", "title": "名匠", "t": 5, "why": "x"}])
        (self.src / "end_roster_S1.json").write_text(json.dumps({"season": 1, "roster": roster1}), encoding="utf-8")
        # 第 2 期: 同じ番号 P5 の別人（前世ではない）と、旧版の既定名で生まれた転生者（魂は S1-P5）
        _w(self.src / "history_S2.jsonl", [person("S2-P5", "ダル"),
                                           person("S2-P9", "名もなき生存者（S1-P5）", soul="soul-S1-P5", display_name="名もなき生存者（S1-P5）"),
                                           person("S2-P10", "名もなき生存者（S1-P7）", soul="soul-S1-P7", display_name="名もなき生存者（S1-P7）")])
        self.idx = B.build(self.src, self.out)
        self.g = self.out / json.loads((self.out / "current.json").read_text())["gen"]

    def load(self, rel):
        return json.loads((self.g / rel).read_text(encoding="utf-8"))

    def test_roster_names_restored_from_same_id_only(self):
        r = {x["person"]: x for x in self.load("S1/roster.json")}
        self.assertEqual((r["S1-P5"]["shown"], r["S1-P5"]["name_origin"]), ("リュシア", "歴史から復元"))   # S2-P5 の「ダル」ではない
        self.assertEqual((r["S1-P6"]["shown"], r["S1-P6"]["life_name"]), ("ハナ", "ミカ"))             # 来世の命名は生涯の名前を書き換えない

    def test_unrecoverable_gets_fixed_supplement_name(self):
        x = {x["person"]: x for x in self.load("S1/roster.json")}["S1-P7"]
        self.assertTrue(x["name_is_supplement"] and x["shown"].endswith("（補完名・原名不明）"))
        self.assertEqual(x["shown"], B.roster_view(x, 1, {})["shown"])            # 何度作っても同じ
        self.assertNotIn("名もなき", x["shown"])

    def test_rebirth_with_old_default_name_is_repaired(self):
        rows = {p["id"]: p for p in self.load("S2/people_p0.json")["rows"]}
        self.assertEqual(rows["S2-P9"]["name"], "リュシア")
        self.assertEqual(rows["S2-P5"]["name"], "ダル")
        self.assertTrue(rows["S2-P10"]["name"].endswith("（補完名・原名不明）"))
        rep = {x["id"]: x for x in self.load("S2/name_repairs.json")}
        self.assertIn("魂 ID の一致", rep["S2-P9"]["method"])

    def test_titles_and_originals(self):
        self.assertEqual(self.load("S1/titles.json")[0]["name"], "リュシア")
        self.assertIn("名もなき", (self.src / "history_S2.jsonl").read_text(encoding="utf-8"))   # 原本は変えない

    def test_audit_counts(self):
        a = {r["season"]: r for r in name_audit.audit(self.out)}
        self.assertEqual((a[1]["roster"], a[1]["restored"], a[1]["unrecoverable"], a[1]["saved"], a[1]["id_primary"]), (3, 1, 1, 1, 0))

    def test_rebuild_is_stable_and_life_name_saved_at_judge(self):
        self.assertEqual(B.build(self.src, self.out)["gen"], self.idx["gen"])
        from sim import survivors
        r = {"name": None, "birth_name": "リュシア", "default_name": "名もなき生存者（S1-P5）"}
        self.assertEqual(survivors.shown_name(r), "リュシア")
        self.assertEqual(survivors.shown_name({"name": "ハナ", "birth_name": "リュシア"}), "ハナ")


if __name__ == "__main__":
    unittest.main()


class RepairDisplayTest(unittest.TestCase):
    def test_repair_display_names_by_soul(self):
        import types
        from sim import survivors
        tmp = Path(tempfile.mkdtemp())
        _w(tmp / "history_S1.jsonl", [person("S1-P5", "リュシア"), person("S1-P6", "ミカ")])
        (tmp / "end_roster_S1.json").write_text(json.dumps({"season": 1, "roster": [
            {"soul": "soul-S1-P5", "person": "S1-P5", "species": "エルフ", "name": None, "default_name": "x"}]}), encoding="utf-8")
        sim = types.SimpleNamespace(season=2, display_names={3: "名もなき生存者（S1-P5）", 4: "ハナ", 5: "名もなき生存者（S1-P9）"},
                                    soul_of={3: "soul-S1-P5", 4: "soul-S1-P6", 5: "soul-S1-P9"})
        self.assertEqual(survivors.repair_display_names(sim, tmp), 1)
        self.assertEqual(sim.display_names, {3: "リュシア", 4: "ハナ", 5: "名もなき生存者（S1-P9）"})   # 魂が確かめられない人は触らない
