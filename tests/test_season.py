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
                + sn["deaths_monster"] + sn["deaths_disaster"] + sn["deaths_mana"] + sn["deaths_sea"] + sn["deaths_cave"] + sn["deaths_murder"] + sn["deaths_executed"])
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

    def test_nature_survives_and_mana_capacity_kept(self):
        """終焉で知的種族は全滅しても、遠い地域の動物と深い海の魚はわずかに残り、間の時代に戻る。魔力の容量は災害の前のまま（008）。"""
        from sim.sim import Sim
        lg = copy.deepcopy(self.lg)
        self.assertTrue((np.asarray(lg["animals"]).sum(axis=(1, 2)) > 0).all())     # 兎・鹿・狼とも生き残りがいる
        self.assertGreater(float(np.sum(lg["fish"])), 0.0)
        with Short():
            s2 = Sim(1, legacy=lg)
            self.assertGreater(s2.season_ledger["animals_interlude"], 0.0)            # 間の時代の回復（記録）
            self.assertGreater(float(s2.ocean.fish.sum()), float(np.sum(lg["fish"])))
            cap1 = float(np.where(s2.world.walkable, self.s1.endtimes.mcap0, 0).sum())
            self.assertAlmostEqual(float(s2.magic.cap.sum()), cap1, places=3)      # 魔力の容量は 0 のまま引き継がない
            self.assertGreater(float(s2.magic.mana.sum()), 0.0)
            self.assertEqual(s2.economy.audit_ok(), {})

    def test_species_and_language_carry(self):
        from sim.sim import Sim
        lg = copy.deepcopy(self.lg)
        self.assertAlmostEqual(float(np.sum(lg["fuji_w"])), 1.0, places=9)
        self.assertTrue(all(w > 0 for w in lg["fuji_w"][:7]))                 # 基本の種族は再出現の可能性を残す
        self.assertTrue(lg["langs"] and lg["species_seasons"])
        lg["recognized"] = {8: {"name": "試験の民", "t": 0, "season": 1, "pop": 50}}
        with Short():
            s2 = Sim(1, legacy=lg)
            self.assertEqual(len(s2.language.langs), len(lg["langs"]))      # 言語（死語も）を引き継ぐ
            self.assertTrue(np.allclose(s2.peoples.fuji_w, lg["fuji_w"]))    # 富士出生の重み
            self.assertIn(8, s2.peoples.recognized)                         # 過去の新種族

    def test_legacy_requires_extinction(self):
        from sim.season import NotExtinct
        from sim.sim import Sim
        with Short():
            s = Sim(3)
            while s.t < 2 * 3600:
                s.step()
            with self.assertRaises(NotExtinct):                         # 生きている人がいれば引き継ぎを作らない
                make_legacy(s)

    def test_legacy_history_is_summary_only(self):
        h = self.lg["history"][-1]
        self.assertIn("file", h)
        self.assertIsInstance(h["events"], int)                         # 全文は永続の歴史ファイル（毎期の複製で増えない）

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
            while s2.t < 2 * 3600 or (sum(x["alive"] for x in s2.settle.list) < 2 and s2.t < 8 * 3600):
                s2.step()                                                  # 集落が 2 つ以上になるまで（最大 8h）
            st = next(x for x in s2.settle.list if x["alive"])
            r = {"id": "S1-Rx", "season": 1, "name": "古い村", "x": st["x"], "y": st["y"], "kind": "村", "books": int(BIT[0] | BIT[2]),
                 "houses": 4, "state": 0.5, "decoded": 0.0, "found_by": None, "fate": None}
            s2.ruins.append(r)
            st["known"] = int(st.get("known", 0)) | int(BIT[9])               # 文字を知る集落
            mem = np.nonzero((s2.settle.home[: s2.n] == st["id"]) & s2.alive[: s2.n])[0]
            s2.job[mem[:3]] = 5
            s2.know[mem[:3]] |= BIT[9]
            s2.job[mem[:3]] = 0                                             # 研究者がいない間は
            s2.job[mem[s2.job[mem] == 11]] = 0                              # 遺跡調査員（041・文字なしで読める）もいない前提にする
            for _ in range(80):
                s2.inheritance._ruins()
            self.assertIsNotNone(r["found_by"])
            self.assertEqual(r["decoded"], 0.0)                             # 解読は進まない（使い切りにもしない）
            s2.job[mem[:3]] = 5
            for _ in range(80):
                s2.inheritance._ruins()
            self.assertTrue(((s2.know[mem[:3]] & BIT[0]) != 0).all())      # 知識を取り戻す
            self.assertGreaterEqual(r["decoded"], 1.0)
            other = next(x for x in s2.settle.list if x["alive"] and x is not st)
            other["x"], other["y"] = st["x"], st["y"]
            om = np.nonzero((s2.settle.home[: s2.n] == other["id"]) & s2.alive[: s2.n])[0]
            s2.job[om[:2]] = 5; s2.know[om[:2]] |= BIT[9]
            other["known"] = int(other.get("known", 0)) | int(BIT[9])
            st["radius"] = -1
            for _ in range(5):
                s2.inheritance._ruins()
            self.assertTrue(((s2.know[om[:2]] & BIT[0]) != 0).all())      # 別の集落も同じ遺跡から読める
            self.assertEqual(s2.economy.audit_ok(), {})

    def test_ruins_investigator(self):
        """MUSE_TASK:041: 遺跡調査員は研究者がいなくても文献を解読し、材料を持ち帰り、研究の蓄えを増やす。"""
        from sim.sim import Sim
        from sim import growth as G
        with Short():
            s2 = Sim(1, legacy=copy.deepcopy(self.lg))
            while s2.t < 2 * 3600:
                s2.step()
            st = next(x for x in s2.settle.list if x["alive"])
            r = {"id": "S1-Rz", "season": 1, "name": "古い村", "x": st["x"], "y": st["y"], "kind": "村", "books": int(BIT[0]),
                 "houses": 4, "state": 0.5, "decoded": 0.0, "found_by": None, "fate": None, "materials": 3.0}
            s2.ruins.append(r)
            mem = np.nonzero((s2.settle.home[: s2.n] == st["id"]) & s2.alive[: s2.n])[0]
            s2.job[mem] = 0
            self.assertTrue(s2.inheritance.near_open(st))
            s2.job[mem[:2]] = G.J_RUINS
            res0, wood0 = st["research"], st["wood"]
            for _ in range(80):
                s2.inheritance._ruins()
            self.assertGreaterEqual(r["decoded"], 1.0)
            self.assertGreater(st["research"], res0)
            self.assertGreater(st["wood"], wood0)
            self.assertLess(r["materials"], 3.0)
            self.assertIn(st["name"], r["surveyed_by"])
            self.assertIsNone(r["fate"])                                   # 恐れて祀る・材料にする、にはならない
            s2.job[mem[:2]] = G.J_RUINS
            st["workers_dummy"] = 1
            s2.settle._assign_jobs(st, mem, mem)
            self.assertTrue((s2.job[mem[:2]] == G.J_RUINS).all())          # 割り振り直されない

    def test_ruin_materials_finite(self):
        from sim.sim import Sim
        with Short():
            s2 = Sim(1, legacy=copy.deepcopy(self.lg))
            while s2.t < 2 * 3600:
                s2.step()
            st = next(x for x in s2.settle.list if x["alive"])
            r = {"id": "S1-Ry", "season": 1, "name": "古い集落", "x": st["x"], "y": st["y"], "kind": "集落", "books": 0, "houses": 4,
                 "state": 0.5, "decoded": 0.0, "found_by": "x", "fate": "材料を取り出している", "materials": 2.0}
            s2.ruins.append(r)
            w0 = st["wood"]
            for _ in range(10):
                s2.inheritance._ruins()
            self.assertAlmostEqual(st["wood"] - w0, 2.0)                  # 材料は有限（2 だけ）
            self.assertEqual(r["fate"], "崩された")
            self.assertEqual(s2.economy.audit_ok(), {})


class TestSeasonRunner(unittest.TestCase):
    def test_survivors_block_transition_and_restart(self):
        """上限まで生存者が残ったら、生存者を別に保存して止める。再起動しても誤って次の期へ進まない（007-1）。"""
        from sim import seasons as SS
        from sim.season import NotExtinct
        with Short(), tempfile.TemporaryDirectory() as d:
            out = Path(d)
            with self.assertRaises(NotExtinct):
                SS.run_seasons(2, 2, out, limit_h=0.05)                 # 本編の直後で打ち切る（まだ生存者がいる）
            self.assertTrue((out / "survivors_S1.json").exists())
            self.assertTrue((out / "state_S1_unfinished.pkl.gz").exists())
            self.assertFalse((out / "legacy_S1.pkl.gz").exists())       # 引き継ぎは作らない
            import json
            rec = json.loads((out / "survivors_S1.json").read_text())
            self.assertGreater(len(rec["survivors"]), 0)
            with self.assertRaises(NotExtinct):
                SS.run_seasons(2, 2, out, limit_h=0.05)                 # 再起動しても移行しない
            self.assertFalse((out / "legacy_S1.pkl.gz").exists())

    def test_resume_from_unfinished_and_checks(self):
        """途中の状態から続ける・使えない引き継ぎでは止まる（008-3）。"""
        from sim import seasons as SS
        from sim.season import NotExtinct
        with Short(), tempfile.TemporaryDirectory() as d:
            out = Path(d)
            with self.assertRaises(NotExtinct):
                SS.run_seasons(6, 1, out, limit_h=0.05)
            r = SS.run_seasons(6, 1, out)                              # 上限なしで、途中の状態から続ける
            self.assertTrue(r[0].get("resumed_from_unfinished"))
            self.assertTrue((out / "legacy_S1.pkl.gz").exists())
            self.assertIsNotNone(SS.load_legacy(out, 1, 6))
            with self.assertRaises(SS.LegacyError):
                SS.load_legacy(out, 1, 7)                              # 別の seed の引き継ぎは使わない
            h = out / "history_S1.jsonl"
            h.write_text(h.read_text()[:-200])                         # 歴史が欠けたら
            with self.assertRaises(SS.LegacyError):
                SS.load_legacy(out, 1, 6)                              # 完成扱いにしない
            with self.assertRaises(SS.LegacyError):
                SS.run_seasons(6, 2, out)                              # 回し直さずに止まる

    def test_both_broken_stops(self):
        from sim import seasons as SS
        with Short(), tempfile.TemporaryDirectory() as d:
            out = Path(d)
            SS.run_seasons(8, 1, out)
            (out / "legacy_S1.pkl.gz").write_bytes(b"x")
            (out / "legacy_S1.pkl.gz.bak").write_bytes(b"y")
            with self.assertRaises(SS.LegacyError):
                SS.run_seasons(8, 2, out)                              # 両方壊れたら止める（作り直さない）
            self.assertFalse((out / "legacy_S2.pkl.gz").exists())

    def test_history_ids_and_people(self):
        import json
        from sim import seasons as SS
        with Short(), tempfile.TemporaryDirectory() as d:
            out = Path(d)
            SS.run_seasons(4, 1, out)
            recs = [json.loads(l) for l in open(out / "history_S1.jsonl", encoding="utf-8")]
        ids = [r["id"] for r in recs if "id" in r]
        self.assertEqual(len(ids), len(set(ids)))                       # ID は一意（戦いの ID が上書きされない）
        battles = [r for r in recs if r["kind"] == "battle"]
        self.assertTrue(all(r["id"].startswith("S1-B") for r in battles))
        people = [r for r in recs if r["kind"] == "person"]
        self.assertTrue(people and all(r["cause"] != "生きている" for r in people))   # 全員の死因（全滅後）
        self.assertTrue(all(r["died_t"] >= 0 for r in people))
        self.assertTrue(all(r["id"].startswith("S1-P") and r["soul"].startswith("soul-") for r in people))

    def test_three_seasons_souls(self):
        """3 期: 候補が転生しないまま残る・転生して英雄にならなくても魂は続く・2 生涯の英雄は神格化され次は転生しない（007-2）。"""
        from sim import seasons as SS
        from sim.season import make_legacy as ML
        from sim.sim import Sim
        with Short():
            s1 = season1(5)
            L = s1.legends
            dead = [i for i in range(s1.n)][:3]
            a, b, c = dead
            for i in (a, b, c):                                         # 3 人の英雄（崇敬なし → 転生の候補）
                L.heroes[i] = {"t": 0, "score": 50.0, "dead": 0}
                L.souls[i] = {"lives": [i], "hero_count": 1, "deify_next": False}
                L.reincarnation.append({"soul": i, "t": 0, "score": 50.0, "cult": 0.0})
            lg1 = ML(s1)
            ka, kb, kc = (f"soul-S1-P{i}" for i in (a, b, c))
            self.assertTrue(all(lg1["souls"][k]["candidate"] for k in (ka, kb, kc)))
            s2 = Sim(5, legacy=lg1)
            s2.inheritance.on_fuji_birth_p = 0.0                         # ふつうの出生では転生させず、
            ib = s2.new_person(*s2.world.fuji, 0, 20); s2.soul_of[ib] = kb; s2.inheritance.assigned.add(kb)   # b は転生（英雄にならない）
            ic = s2.new_person(*s2.world.fuji, 0, 20); s2.soul_of[ic] = kc; s2.inheritance.assigned.add(kc)   # c は転生して 2 回目の英雄
            s2.legends.score[ic] = 100.0
            s2.legends._recognize()
            self.assertEqual(s2.legends.souls_perm[kc]["hero_count"], 2)
            while not s2.endtimes.done():
                s2.step()
            from sim.season import finalize
            finalize(s2)
            lg2 = ML(s2)
            self.assertTrue(lg2["souls"][ka]["candidate"])               # a: 転生しなかった候補は残る
            self.assertIn(kb, lg2["souls"])                              # b: 同じ魂 ID のまま（新しい魂にならない）
            self.assertEqual(lg2["souls"][kb]["lives"][0], f"S1-P{b}")
            self.assertTrue(lg2["souls"][kc].get("deified"))             # c: 2 生涯の英雄で神格化（魂 ID に結びつく）
            self.assertFalse(lg2["souls"][kc].get("candidate"))
            s3 = Sim(5, legacy=lg2)
            s3.inheritance.on_fuji_birth_p = 1.0
            for _ in range(50):
                i = s3.new_person(*s3.world.fuji, 0, 20)
                s3.inheritance.on_fuji_birth(i)
            self.assertNotIn(kc, s3.soul_of.values())                    # 神格化した魂は転生しない
            self.assertEqual(len(set(s3.soul_of.values())), len(s3.soul_of))   # 同じ魂の二重出生なし

    def test_restart_skips_finished_and_backup_recovers(self):
        from sim import seasons as SS
        with Short(), tempfile.TemporaryDirectory() as d:
            out = Path(d)
            r1 = SS.run_seasons(2, 1, out)
            self.assertFalse(r1[0].get("skipped"))
            self.assertTrue((out / "legacy_S1.pkl.gz").exists() and (out / "history_S1.jsonl").exists())
            (out / "legacy_S1.pkl.gz").write_bytes(b"broken")              # 本番のファイルが壊れても
            lg = SS.load_legacy(out, 1, 2)
            self.assertIsNotNone(lg)                                       # 予備から戻せる
            r2 = SS.run_seasons(2, 2, out)                                 # 再起動
            self.assertTrue(r2[0].get("skipped"))                          # 終わったシーズンは回し直さない
            self.assertFalse(r2[1].get("skipped"))
            self.assertTrue((out / "legacy_S2.pkl.gz").exists())


if __name__ == "__main__":
    unittest.main()
