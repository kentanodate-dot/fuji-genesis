"""地下のテスト（GPT_TASK:008-4 地下）。固定 fixture（seed 1・30h）。skip しない。"""
import copy
import unittest

import numpy as np

import sim.underground as U
from sim import growth as G
from sim.season import apply_legacy
from sim.sim import Sim
from sim.tech import BIT


def run_hours(seed, h):
    s = Sim(seed)
    while s.t < h * 3600:
        s.step()
    return s


class TestUnderground(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = run_hours(1, 30)

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        ug = self.s.underground
        alive = [st for st in self.s.settle.list if st["alive"]]
        alive.sort(key=lambda st: -float(ug.cap[ug.region(st)].sum()))   # 岩の多い地域の集落
        self.st = alive[0]
        self.assertGreater(float(ug.cap[ug.region(self.st)].sum()), 100)
        self.mem = np.nonzero((self.s.settle.home[: self.s.n] == self.st["id"]) & self.s.alive[: self.s.n])[0]

    def ok(self):
        self.assertEqual(self.s.economy.audit_ok(), {})

    def wood(self, st, v):
        self.s.settle.stats["wood_cut"] += v - st["wood"]          # （テストで木材を置いた分を収支に入れる）
        st["wood"] = v

    def know(self, *ks):
        for k in ks:
            self.st["known"] = int(self.st.get("known", 0)) | int(BIT[k])

    def miners(self, n):
        self.s.job[self.mem[:n]] = G.J_MINER

    def test_no_tunnel_without_tech_or_wood(self):
        s, ug, st = self.s, self.s.underground, self.st
        self.miners(5)
        ug.step()
        self.assertEqual(float(ug.dug.sum()), 0.0)                  # 技術がなければ掘れない
        self.know(12, 11, U.T_TUNNEL)
        self.wood(st, 0.0)
        ug.step()
        self.assertEqual(float(ug.dug.sum()), 0.0)                  # 支えの木材がなければ掘れない
        self.ok()

    def test_digging_is_finite_and_costs_wood(self):
        s, ug, st = self.s, self.s.underground, self.st
        self.know(12, 11, U.T_TUNNEL)
        self.miners(min(10, self.mem.size))
        self.wood(st, 1e6)
        r = ug.region(st)
        for _ in range(2000):
            ug.step()
            self.wood(st, 1e6)
        self.assertLessEqual(float(ug.dug[r].sum()), float(ug.cap[r].sum()) * 0.9 + 1e-6)   # 有限（上限の 9 割まで）
        self.assertGreater(float(ug.dug[r][2]), 0.0)                # 下の階層へ進む
        self.assertGreater(ug.stats["support_wood"], 0.0)
        self.assertGreaterEqual(ug.stats["entrances"], 1)
        self.ok()

    def test_deep_ore_needs_reach_and_is_hauled(self):
        s, ug, st = self.s, self.s.underground, self.st
        r = ug.region(st)
        dp = {"id": len(s.magic.deposits), "x": st["x"], "y": st["y"], "kind": "鉄", "amount": 500.0, "state": "未発見", "level": 2}
        s.magic.deposits.append(dp)
        s.magic.ore_initial += 500.0
        self.assertNotIn(dp, s.magic.deposits_in(st))               # 地上からは見えない
        self.know(12, 11, U.T_TUNNEL)
        self.miners(min(200, self.mem.size))
        self.wood(st, 1e6)
        ug.step()
        self.assertEqual(dp["amount"], 500.0)                       # まだ 3 層目に届いていない
        before = float(ug.dug.sum())
        ug.dug[r][:] = np.minimum(ug.cap[r], [100.0, 100.0, U.REACH_VOL])
        ug.dug_initial += float(ug.dug.sum()) - before            # （テストで掘った分を台帳に入れる）
        ug.step()
        taken = 500.0 - dp["amount"]
        self.assertGreater(taken, 0.0)
        self.assertLessEqual(taken, U.HAUL * ug.site(st)["entrances"] + 1e-9)   # 入口から運び出せる量まで
        self.ok()

    def test_city_rooms_upkeep_and_cave_in(self):
        s, ug, st = self.s, self.s.underground, self.st
        r = ug.region(st)
        self.know(12, 11, 9, U.T_TUNNEL, U.T_UG_CITY)
        self.miners(min(3, self.mem.size))
        self.wood(st, 1e5)
        ug.dug[r][:] = np.minimum(ug.cap[r], 60.0)
        ug.dug_initial = float(ug.dug.sum())
        ug.step()
        self.assertTrue(ug.site(st)["city"])
        rooms = ug.rooms(st)
        self.assertGreater(rooms, 0)
        self.assertEqual(s.settle.rooms(st), st["houses"] * 4 + rooms)   # 地下の住まいも数える
        self.wood(st, 0.0)                                          # 維持の木材がない → 傷み → 落盤
        alive0 = int(s.alive[: s.n].sum())
        for _ in range(300):
            ug.step()
            self.wood(st, 0.0)
        self.assertGreater(ug.stats["cave_ins"], 0)
        self.assertGreater(ug.stats["collapsed"], 0.0)
        self.assertEqual(alive0 - int(s.alive[: s.n].sum()), ug.stats["deaths_cave"])
        self.assertTrue((s.cause[: s.n][~s.alive[: s.n] & (s.died_t[: s.n] >= s.t)] == 10).all())
        self.ok()

    def test_shelter_and_legacy(self):
        s, ug, st = self.s, self.s.underground, self.st
        r = ug.region(st)
        self.know(12, 11, 9, U.T_TUNNEL, U.T_UG_CITY)
        self.miners(1)
        self.wood(st, 1e5)
        ug.dug[r][:] = np.minimum(ug.cap[r], 80.0)
        ug.dug_initial = float(ug.dug.sum())
        ug.step()
        miners = int(((s.job[self.mem] == G.J_MINER) & (s.ug[self.mem] > 0)).sum()) if hasattr(G, "J_MINER") else 0
        self.assertLessEqual(ug.sheltered(st, self.mem).size, min(self.mem.size, ug.rooms(st)) + miners)   # 部屋の数まで避難（坑道で働く鉱夫は別に数える）
        self.assertGreaterEqual(ug.sheltered(st, self.mem).size, min(self.mem.size, ug.rooms(st)))
        ug.on_strike()                                              # 直撃: 落盤があってもなくても検算は合う
        self.ok()
        vol = float(ug.dug.sum())
        lg, ruins = ug.legacy(1)
        self.assertAlmostEqual(float(lg["dug"].sum()), vol * 0.6)   # 崩れて 6 割が残る
        self.assertTrue(any(x["kind"] in ("地下都市", "坑道跡") for x in ruins))
        s2 = Sim(1)
        s2.underground.apply(lg)
        self.assertAlmostEqual(float(s2.underground.dug.sum()), vol * 0.6, places=6)
        self.assertEqual(s2.underground.audit()["ug_volume"], 0.0)
        self.assertEqual(s2.underground.audit()["ug_over_cap"], 0.0)

    def test_abandoned_tunnel_reused(self):
        s, ug, st = self.s, self.s.underground, self.st
        r = ug.region(st)
        ug.dug[r][0] = 50.0
        ug.dug_initial = float(ug.dug.sum())
        ug.sites[r] = {"st": 10 ** 6, "city": False, "decay": 0.0, "entrances": 1, "since": 0, "lang": None}
        ug._upkeep()
        self.assertLess(float(ug.dug[r][0]), 50.0)                  # 持ち主のいない坑道は崩れていく
        self.know(12, 11, U.T_TUNNEL)
        self.miners(2)
        self.wood(st, 100.0)
        ug.step()
        self.assertEqual(ug.sites[r]["st"], st["id"])               # 引き継ぐ
        self.assertGreaterEqual(ug.stats["reused"], 1)
        self.ok()


    # ---------- 人の居場所（GPT_TASK:009） ----------
    def city(self):
        s, ug, st = self.s, self.s.underground, self.st
        r = ug.region(st)
        self.know(12, 11, 9, U.T_TUNNEL, U.T_UG_CITY)
        self.miners(min(3, self.mem.size))
        self.wood(st, 1e5)
        before = float(ug.dug.sum())
        ug.dug[r][:] = np.minimum(ug.cap[r], 80.0)
        ug.dug_initial += float(ug.dug.sum()) - before
        ug.step()
        return r

    def test_people_are_placed_one_by_one(self):
        s, ug, st = self.s, self.s.underground, self.st
        r = self.city()
        here = ug.people(r)
        self.assertGreater(here.size, 0)
        self.assertTrue((s.settle.home[here] == st["id"]).all())     # 持ち主の集落の人だけ
        self.assertTrue((s.x[here] == st["x"]).all())                 # 入口の位置
        miners = self.mem[s.job[self.mem] == G.J_MINER]
        self.assertTrue((s.ug[miners] == ug.code(r)).all())           # 鉱夫は坑道に
        self.assertLessEqual(int((s.job[here] != G.J_MINER).sum()), ug.rooms(st))   # 住民は住まいの数まで
        x0 = s.x[here].copy()
        s._act(np.nonzero(s.alive[: s.n])[0], 10)
        self.assertTrue((s.x[here] == x0).all())                      # 地下では地上を歩かない
        self.ok()

    def test_double_life_is_prevented(self):
        s, ug, st = self.s, self.s.underground, self.st
        r = self.city()
        i = int(ug.people(r)[0])
        other = next(x for x in s.settle.list if x["alive"] and x is not st)
        s.settle.home[i] = other["id"]                                # 別の集落へ移った
        s.underground.sync()
        self.assertEqual(int(s.ug[i]), 0)                             # 地下には残らない
        self.ok()

    def test_decay_stops_digging_warns_and_evacuates(self):
        s, ug, st = self.s, self.s.underground, self.st
        r = self.city()
        self.assertGreater(ug.people(r).size, 0)
        sv = ug.site(st)
        self.wood(st, 0.0)
        dug0 = float(ug.dug.sum())
        ev0 = len(s.events)
        for _ in range(8):
            ug.step()
            self.wood(st, 0.0)
        self.assertLessEqual(float(ug.dug.sum()), dug0)               # 傷みがあれば掘らない
        self.assertTrue(any("傷み始めた" in e["text"] for e in s.events[ev0:]))   # 危険を知らせる
        self.assertGreater(sv["decay"], U.EVACUATE)
        self.assertEqual(ug.people(r).size, 0)                        # 住民も鉱夫も避難した
        self.wood(st, 1e5)
        for _ in range(20):
            ug.step()
        self.assertLess(sv["decay"], U.EVACUATE)                      # 木材があれば修繕が進む
        self.ok()

    def test_cave_in_kills_only_people_below(self):
        s, ug, st = self.s, self.s.underground, self.st
        r = self.city()
        below = ug.people(r)
        above = self.mem[(s.ug[self.mem] == 0) & s.alive[self.mem]]
        ug.cave_in(st, ug.site(st), 1.0, "テスト")
        self.assertTrue(s.alive[above].all())                         # 地上の人は落盤で死なない
        self.assertEqual(int((~s.alive[below]).sum()), ug.stats["deaths_cave"])
        self.ok()

    def test_underground_ruin_needs_entrance_and_mining(self):
        from sim.season import Inheritance  # noqa: F401
        s, ug, st = self.s, self.s.underground, self.st
        far = (st["x"] + 200) % s.world.w
        r = {"id": "S0-Ux", "season": 0, "name": "古い地下都市", "x": far, "y": st["y"], "kind": "地下都市", "books": 0, "houses": 0,
             "state": 0.5, "materials": 5.0, "lang": None, "decoded": 0.0, "found_by": None, "fate": None, "underground": True,
             "entrance": [st["x"], st["y"]]}
        s.ruins = [r]
        st["known"] = int(st.get("known", 0)) & ~int(BIT[12])
        s.inheritance._ruins()
        self.assertIsNone(r["found_by"])                              # 採掘を知らなければ入れない
        self.know(12, 11)
        s.inheritance._ruins()
        self.assertIsNotNone(r["found_by"])                           # 入口（地域の中心ではない）で見つける


if __name__ == "__main__":
    unittest.main()
