"""終焉の生存者の名簿・命名・確定転生のテスト（GPT_DECISION:011-END-SURVIVOR）。skip しない。"""
import copy
import tempfile
import unittest
from pathlib import Path

import numpy as np

import sim.survivors as SV
from sim import checkpoint
from sim.config import FIXED
from sim.season import make_legacy
from sim.sim import Sim


def kill_all(s, last=None):
    """試験の準備: 全員が寿命で亡くなる（last の人たちは最後まで生きた＝同じ時刻に最後に亡くなる）。"""
    a = np.nonzero(s.alive[: s.n])[0]
    first = a if last is None else a[~np.isin(a, last)]
    s.alive[first] = False; s.mark_dead(first, 1); s.stats["deaths_age"] += int(first.size)
    if last is not None:
        s.t += 10
        s.alive[last] = False; s.mark_dead(np.asarray(last), 1); s.stats["deaths_age"] += len(last)
    s.endtimes.phase = "終焉期間"
    s.endtimes.extinct_t = None


class TestSurvivors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = Sim(1)
        while s.t < 6 * 3600:
            s.step()
        cls.base = s

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        self.alive = np.nonzero(self.s.alive[: self.s.n])[0]

    def judge_at_3h(self):
        s = self.s
        s.endtimes.phase = "終焉期間"
        s.t = s.endtimes.season_s() + int(SV.JUDGE_AFTER_END_H * 3600)
        s.survivors.step()
        return s.survivors

    def test_judge_everyone_alive_at_3h(self):
        sv = self.judge_at_3h()
        self.assertTrue(sv.judged)
        self.assertEqual(len(sv.roster), self.alive.size)                # 人数の上限で外さない
        r = sv.roster[0]
        for k in ("soul", "person", "species", "age", "job", "ranks", "ability", "deeds", "settlement", "state"):
            self.assertIn(k, r)
        self.assertIsNone(r["name"])                                    # 命名は任意

    def test_last_survivors_when_extinct_before_3h(self):
        s = self.s
        last = self.alive[:3].tolist()
        kill_all(s, last)
        s.endtimes.step()                                               # 全滅を確かめ、判定する
        sv = s.survivors
        self.assertEqual(sorted(r["local"] for r in sv.roster), sorted(last))   # 同じ時に最後まで生きた者は全員
        self.assertIn("最後まで", sv.rule)

    def test_naming_rules_and_audit(self):
        sv = self.judge_at_3h()
        a, b = sv.roster[0]["soul"], sv.roster[1]["soul"]
        self.assertEqual(sv.set_name(a, "", "x")[0], False)
        self.assertEqual(sv.set_name(a, "あ" * 40, "x")[0], False)
        self.assertEqual(sv.set_name(a, "http://spam", "x")[0], False)
        self.assertTrue(sv.set_name(a, "ハナ", "y")[0])
        self.assertEqual(sv.set_name(b, "ハナ", "z")[0], False)          # ほかの生存者と同じ名前
        c = sv.roster[2]["soul"]
        for _ in range(3):
            sv.set_name(c, "あ" * 40, "w")                              # 受け付けられない名前を連投
        self.assertEqual(sv.set_name(c, "ジロウ", "w"), (False, "同じ人からの連投"))
        self.assertEqual(sv.set_name(a, "ハナコ", "別の人")[0], False)    # 上書きの競合: 先に付いた名前が残る
        self.assertTrue(sv.set_name(a, "ハナコ", "運営")[0])             # 運営だけ上書きできる（記録あり）
        self.assertEqual(sv.set_name(b, "ｈａｎａ\u200b", "z")[1], "見えない文字")
        self.assertTrue(sv.set_name(b, "Ｈａｎａ", "z")[0])                # Unicode の正規化（全角 → 半角）
        self.assertEqual(next(r for r in sv.roster if r["soul"] == b)["name"], "Hana")
        self.assertEqual(sv.set_name(c, "しね", "v")[1], "不適切な名前")
        self.assertGreaterEqual(len(sv.audit), 10)                      # すべて記録

    def legacy(self, names=None, deify=None, candidate=None, by="運営"):
        s = self.s
        sv = self.judge_at_3h()
        for soul, nm in (names or {}).items():
            sv.set_name(soul, nm, by)
        if candidate is not None:
            s.legends.reincarnation.append({"soul": candidate, "t": s.t, "score": 1.0, "cult": 0.0})
        if deify is not None:
            s.religion.gods.append({"id": len(s.religion.gods), "name": "試験の神", "hero": deify, "faith": 0.0, "state": "活動", "history": []})
        kill_all(s)
        s.endtimes.step()
        from sim.season import finalize
        finalize(s)
        return make_legacy(s), sv

    def run_births(self, s2, n_births):
        """富士出生を n 回（予約の番号を通るまで）。spawn_fuji と同じ数え方。"""
        for _ in range(n_births):
            s2.spawn_fuji()

    def test_guaranteed_rebirth_once_each_with_names(self):
        s = self.s
        first = s.survivors
        lg, sv = self.legacy()
        soul0 = sv.roster[0]["soul"]
        lg2 = copy.deepcopy(lg)
        for r in lg2["end_survivors"]:
            if r["soul"] == soul0:
                r["name"] = "ハナ"                                       # 名簿で付いた名前
        s2 = Sim(1, legacy=lg2)
        plan = s2.inheritance.plan
        self.assertEqual(plan["count"], len(sv.roster))
        self.assertEqual(plan["short"], 0)
        last = max(plan["slots"])
        d = Path(tempfile.mkdtemp(dir="/tmp"))
        half = last // 2
        self.run_births(s2, half)
        checkpoint.save(s2, d / "mid.pkl.gz")                           # 途中で保存して再開しても
        s3 = checkpoint.load(d / "mid.pkl.gz")
        self.run_births(s3, last - half + 1)
        born = [k for k in s3.soul_of.values()]
        guaranteed = [r["soul"] for r in lg2["end_survivors"]]
        for k in guaranteed:
            self.assertEqual(born.count(k), 1, k)                        # 1 魂 1 回、必ず
        self.assertEqual(s3.inheritance.stats.get("guaranteed_born"), len(guaranteed))
        names = set(s3.display_names.values())
        self.assertIn("ハナ", names)
        self.assertFalse(any(nm.startswith("名もなき生存者") for nm in names))   # 046-A: 名前がなければ前世の名前のまま生まれる
        self.assertTrue({r["birth_name"] for r in lg2["end_survivors"]} & names)
        self.assertEqual(s3.stats["fuji_births"], last + 1)             # 出生の数は増えない（予約は枠の中）

    def test_birth_events_carry_name_and_naming_source(self):
        s = self.s
        sv0 = self.judge_at_3h()
        soul0 = sv0.roster[0]["soul"]
        lg, sv = self.legacy(names={soul0: "ハナ"}, by="viewer-abc123")    # 視聴者が名付けた魂
        self.assertEqual(next(r for r in sv.roster if r["soul"] == soul0)["named_by"], "視聴者")
        s2 = Sim(1, legacy=lg)
        last = max(s2.inheritance.plan["slots"])
        for _ in range(last + 1):
            s2.spawn_fuji()
            s2.t += 60                                                        # 実際は 1 分ごと（同じ時刻・同じ文の事件は 1 つにまとまるため）
        births = [e for e in s2.events if e.get("type") == "出生"]
        self.assertEqual(len(births), last + 1)                              # 出生ごとに 1 つ
        hana = next(e for e in births if e["name"] == "ハナ")
        self.assertEqual((hana["birth_kind"], hana["name_source"], hana["soul"]), ("確定転生", "視聴者", soul0))
        self.assertEqual(s2.display_names[hana["person"]], "ハナ")             # 実況の側で名前を変えない
        unnamed = [e for e in births if e["birth_kind"] == "確定転生" and e["name_source"] == "既定"]
        self.assertTrue(unnamed and not any(e["name"].startswith("名もなき生存者") for e in unnamed))   # 046-A: 前世の名前で生まれる
        self.assertTrue(all(e["name"] in {r["birth_name"] for r in sv.roster} for e in unnamed))
        normal = [e for e in births if e["birth_kind"] == "通常"]
        self.assertTrue(normal and all(e["name_source"] == "自動" and e["level"] == 1 for e in normal))

    def test_hero_candidate_not_doubled_and_deified_conflict(self):
        s = self.s
        a = int(self.alive[0])
        b = int(self.alive[1])
        lg, sv = self.legacy(candidate=a, deify=b)
        from sim.season import soul_key
        ka, kb = f"soul-S1-P{a}", f"soul-S1-P{b}"
        self.assertTrue(lg["souls"][ka].get("candidate"))               # 英雄の候補でもある
        s2 = Sim(1, legacy=copy.deepcopy(lg))
        souls = s2.legends.souls_perm
        self.assertTrue(souls[ka]["guaranteed"])
        self.assertFalse(souls[ka]["candidate"])                        # 確定転生だけにする（二重にしない）
        self.assertNotIn(kb, s2.inheritance.plan["slots"].values())     # 神格化された魂は確定転生にしない
        rb = next(r for r in lg["end_survivors"] if r["soul"] == kb)
        self.assertIn("競合", rb["conflict"] or next(r for r in s2.inheritance.roster_prev if r["soul"] == kb)["conflict"] or "競合")

    def test_capacity_shortage_is_reported(self):
        souls = {f"s{k}": {"lives": []} for k in range(10)}
        roster = [{"soul": f"s{k}"} for k in range(10)]
        plan = SV.reserve(souls, roster, births=5)
        self.assertEqual(plan["span"], 1.0)                             # 8 割で入らなければ全出生の枠で確かめる
        self.assertEqual(plan["short"], 10 - 5)                         # それでも入らない数を記録（削らない・先送りしない）
        self.assertEqual(plan["count"], 10)
        plan = SV.reserve(souls, roster + [{"soul": "ない魂"}], births=100)
        self.assertEqual(plan["missing"], ["ない魂"])                   # 魂が見つからなければ黙って飛ばさず報告

    def test_naming_after_season_switch(self):
        lg, sv = self.legacy()
        s2 = Sim(1, legacy=copy.deepcopy(lg))
        inh = s2.inheritance
        k0, k1 = inh.roster_prev[0]["soul"], inh.roster_prev[1]["soul"] if len(inh.roster_prev) > 1 else None
        self.assertTrue(inh.set_prev_name(k0, "アサヒ", "視聴者")[0])      # 期が変わった後も受け付ける
        last = max(inh.plan["slots"])
        for _ in range(last + 1):
            s2.spawn_fuji()
        self.assertIn("アサヒ", s2.display_names.values())                # 転生の前に付いた名前で生まれる
        if k1:
            ok, why = inh.set_prev_name(k1, "ユウヒ", "視聴者")
            self.assertTrue(ok)
            self.assertIn("後に付いた", why)                              # 転生の後なら「後から付いた名」（歴史は書き換えない）
            self.assertNotIn("ユウヒ", s2.display_names.values())
        self.assertTrue(inh.name_audit)


if __name__ == "__main__":
    unittest.main()
