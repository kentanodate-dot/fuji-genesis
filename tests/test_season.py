"""シーズン終焉・継承・転生のテスト（GPT_TASK:006-3〜6）。シーズンを 6 時間に縮めた固定 fixture。skip しない。
（本番の 120 時間・7200 人は長期試験で確認する。ここでは割合で同じ流れを短く通す）"""
import copy
import gzip
import tempfile
import unittest
from pathlib import Path

import numpy as np

from sim.config import FIXED
from sim.season import make_legacy
from sim.tech import BIT

SHORT = {"season_hours": 6, "fuji_births_per_season": 360}


class Short:
    def __enter__(self):
        self.saved = {k: FIXED[k] for k in SHORT}
        FIXED.update(SHORT)

    def __exit__(self, *a):
        FIXED.update(self.saved)


def season1(seed=1):
    from sim.sim import Sim
    with Short():
        s = Sim(seed)
        while not s.endtimes.done():
            s.step()
    return s


class TestSeason(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s1 = season1()
        cls.lg = make_legacy(copy.deepcopy(cls.s1))

    def balance(self, s):
        sn = s.snapshot()
        born = sn["fuji_births"] + sn["natural_births"]
        dead = (sn["deaths_starve"] + sn["deaths_age"] + sn["deaths_war"] + sn["deaths_disease"] + sn["deaths_magic"]
                + sn["deaths_monster"] + sn["deaths_disaster"])
        return born - dead - sn["pop"]

    def test_everyone_dies_with_recorded_causes(self):
        s = self.s1
        self.assertEqual(int(s.alive[: s.n].sum()), 0)                       # 生存者の持ち越しなし
        self.assertEqual(s.endtimes.phase, "全滅")
        self.assertEqual(s.stats["fuji_births"], SHORT["fuji_births_per_season"])   # 1 分 1 人のまま
        self.assertEqual(self.balance(s), 0)                                 # 記録なしに消していない
        self.assertGreater(s.endtimes.stats["deaths_end_starve"], 0)         # 終焉の飢えとして記録
        self.assertEqual(s.economy.audit_ok(), {})

    def test_legacy_keeps_world_not_people(self):
        s, lg = self.s1, self.lg
        self.assertTrue((lg["world"]["terrain"] == s.world.terrain).all())  # 地形（変化後）をそのまま
        self.assertAlmostEqual(lg["world"]["land_ratio"], float(s.world.walkable.mean()))
        self.assertEqual([d["amount"] for d in lg["deposits"]], [d["amount"] for d in s.magic.deposits])   # 鉱脈は残り量
        self.assertTrue(all(g["state"] == "休眠" for g in lg["gods"]))       # 神は死なず休眠
        self.assertTrue(all(it["q"] >= 3 or it.get("name") for it in lg["items"] if it["alive"]))   # 名品・伝説だけ残る
        self.assertEqual(len(lg["ruins"]), len(s.settle.list))               # 集落は遺跡に

    def test_new_season_starts_primitive(self):
        from sim.sim import Sim
        with Short():
            s2 = Sim(1, legacy=copy.deepcopy(self.lg))
            self.assertEqual(s2.season, 2)
            self.assertEqual(int(s2.alive[: s2.n].sum()), 0)                 # 人口 0
            self.assertEqual(len(s2.nations.list) + len(s2.economy.cur), 0)  # 国・通貨なし
            self.assertTrue((s2.world.terrain == self.s1.world.terrain).all())
            self.assertNotAlmostEqual(float(s2.world.walkable.mean()), 0.30, places=6) if self.lg["world"]["land_ratio"] != 0.30 else None
            while s2.t < 2 * 3600:
                s2.step()
            self.assertEqual(s2.economy.audit_ok(), {})
            self.assertEqual(self.balance(s2), 0)
            self.assertFalse(any(st.get("econ", 0) >= 2 for st in s2.settle.list))   # 原始から

    def test_ids_unique_across_seasons(self):
        h1 = {e["id"] for e in self.lg["history"][-1]["events"]}
        self.assertEqual(len(h1), len(self.lg["history"][-1]["events"]))
        self.assertTrue(all(i.startswith("S1-E") for i in h1))
        self.assertTrue(all(k.startswith("soul-S") for k in self.lg["souls"]))

    def test_reincarnation_within_fuji_births(self):
        from sim.sim import Sim
        lg = copy.deepcopy(self.lg)
        ranks = np.full(10, 7, np.int8)
        lg["souls"]["soul-S1-P5"] = {"lives": ["S1-P5"], "hero_count": 1, "candidate": True, "ranks": ranks, "exp": np.full(10, 1000.0)}
        lg["souls"]["soul-S1-P6"] = {"lives": ["S1-P6"], "hero_count": 1, "candidate": False, "deified": True}
        with Short():
            s2 = Sim(1, legacy=lg)
            s2.inheritance.on_fuji_birth_p = 1.0
            import sim.season as SE
            for _ in range(200):
                i = s2.new_person(*s2.world.fuji, 0, 20)
                s2.rng = np.random.default_rng(0)
                s2.inheritance.on_fuji_birth(i)
            got = [k for k in s2.soul_of.values()]
        self.assertEqual(got.count("soul-S1-P5"), 1)                       # 同じ魂は 1 回だけ
        self.assertNotIn("soul-S1-P6", got)                                # 神格化した魂は転生しない
        i = next(p for p, k in s2.soul_of.items() if k == "soul-S1-P5")
        self.assertTrue((s2.ranks[i] == 7).all())                          # 前世の才能
        self.assertEqual(float(s2.exp[i].sum()), 0.0)                      # 経験は 0 から（累積の上乗せなし）

    def test_two_lives_hero_deifies(self):
        from sim.sim import Sim
        lg = copy.deepcopy(self.lg)
        lg["souls"]["soul-S1-P7"] = {"lives": ["S1-P7"], "hero_count": 1, "candidate": True, "ranks": None, "exp": None}
        with Short():
            s2 = Sim(1, legacy=lg)
            i = s2.new_person(*s2.world.fuji, 0, 20)
            s2.soul_of[i] = "soul-S1-P7"
            L = s2.legends
            L.score[i] = 100.0
            L._recognize()
            self.assertEqual(s2.legends.souls_perm["soul-S1-P7"]["hero_count"], 2)
            s2.alive[i] = False
            n0 = len(s2.religion.gods)
            L._fallen()                                                    # 崇敬 0 でも、2 回目の英雄なので神格化
            self.assertEqual(len(s2.religion.gods), n0 + 1)

    def test_awakening_not_cumulative(self):
        from sim.sim import Sim
        lg = copy.deepcopy(self.lg)
        lg["souls"]["soul-S1-P8"] = {"lives": ["S1-P8"], "hero_count": 1, "candidate": True, "ranks": None, "exp": np.full(10, 1000.0)}
        with Short():
            s2 = Sim(1, legacy=lg)
            i = s2.new_person(*s2.world.fuji, 0, 20)
            s2.soul_of[i] = "soul-S1-P8"
            s2.kills[i] = 3
            s2.inheritance._awaken()
            e1 = float(s2.exp[i].sum())
            s2.inheritance._awaken()
            self.assertAlmostEqual(e1, 300.0 * 10)                         # 前世の 3 割
            self.assertAlmostEqual(float(s2.exp[i].sum()), e1)             # もう一度目覚めて増えることはない

    def test_ruins_decoded_or_scavenged(self):
        from sim.sim import Sim
        lg = copy.deepcopy(self.lg)
        with Short():
            s2 = Sim(1, legacy=lg)
            while s2.t < 2 * 3600:
                s2.step()
            st = next(x for x in s2.settle.list if x["alive"])
            r = {"id": "S1-Rx", "season": 1, "name": "古い村", "x": st["x"], "y": st["y"], "kind": "村", "books": int(BIT[0] | BIT[2]),
                 "houses": 4, "state": 0.5, "decoded": 0.0, "found_by": None, "fate": None}
            s2.ruins.append(r)
            st["known"] = int(st.get("known", 0)) | int(BIT[9])               # 文字を知る集落
            mem = np.nonzero((s2.settle.home[: s2.n] == st["id"]) & s2.alive[: s2.n])[0]
            s2.job[mem[:3]] = 5
            s2.know[mem[:3]] |= BIT[9]
            for _ in range(80):
                s2.inheritance._ruins()
            self.assertIsNotNone(r["found_by"])
            self.assertTrue(r.get("read"))                                 # 解読して
            self.assertTrue(((s2.know[mem[:3]] & BIT[0]) != 0).all())      # 知識を取り戻す
            self.assertEqual(s2.economy.audit_ok(), {})


class TestSeasonRunner(unittest.TestCase):
    def test_restart_skips_finished_and_backup_recovers(self):
        from sim import seasons as SS
        with Short(), tempfile.TemporaryDirectory() as d:
            out = Path(d)
            r1 = SS.run_seasons(2, 1, out)
            self.assertFalse(r1[0].get("skipped"))
            self.assertTrue((out / "legacy_S1.pkl.gz").exists() and (out / "history_S1.jsonl").exists())
            (out / "legacy_S1.pkl.gz").write_bytes(b"broken")              # 本番のファイルが壊れても
            lg = SS.load_legacy(out, 1)
            self.assertIsNotNone(lg)                                       # 予備から戻せる
            r2 = SS.run_seasons(2, 2, out)                                 # 再起動
            self.assertTrue(r2[0].get("skipped"))                          # 終わったシーズンは回し直さない
            self.assertFalse(r2[1].get("skipped"))
            self.assertTrue((out / "legacy_S2.pkl.gz").exists())


if __name__ == "__main__":
    unittest.main()
