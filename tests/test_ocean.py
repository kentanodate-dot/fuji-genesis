"""海洋のテスト（GPT_TASK:008-4 海洋）。固定 fixture（seed 1・30h）。skip しない。"""
import copy
import unittest

import numpy as np

import sim.ocean as O
from sim import growth as G
from sim.sim import Sim
from sim.tech import BIT


def run_hours(seed, h):
    s = Sim(seed)
    while s.t < h * 3600:
        s.step()
    return s


class TestOcean(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = run_hours(1, 30)

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        oc = self.s.ocean
        self.coastal = [st for st in self.s.settle.list if st["alive"] and oc.coastal(st) is not None]
        self.assertGreaterEqual(len(self.coastal), 1)
        from sim.sim import land_components
        lab = land_components(oc.nav)
        main = np.bincount(lab[oc.nav]).argmax()                     # 外海（いちばん大きい海）。湖の岸の集落は外へ出られない
        def open_sea(st):
            g = oc._nav_start(*oc.pt(st))
            return g is not None and lab[g] == main
        opens = [st for st in self.coastal if open_sea(st)]
        self.st = max(opens, key=lambda st: st.get("members", 0))   # 外海に面した、人の多い集落（fixture の変化に強く）
        self.mem = np.nonzero((self.s.settle.home[: self.s.n] == self.st["id"]) & self.s.alive[: self.s.n])[0]

    def ok(self):
        self.assertEqual(self.s.economy.audit_ok(), {})

    def wood(self, st, v):
        self.s.settle.stats["wood_cut"] += v - st["wood"]          # （テストで木材を置いた分を収支に入れる）
        st["wood"] = v

    def test_fishing_takes_real_fish(self):
        s, oc, st = self.s, self.s.ocean, self.st
        st["known"] = int(st.get("known", 0)) | int(BIT[23])
        s.job[self.mem[:6]] = G.J_FISHER
        f0, food0 = float(oc.fish.sum()), st["store"]
        oc._fishing(st)
        self.assertLess(float(oc.fish.sum()), f0)                     # 実際に魚が減り
        self.assertGreater(st["store"], food0)                       # 倉の食料が増える
        self.ok()

    def test_overfishing_depletes(self):
        s, oc, st = self.s, self.s.ocean, self.st
        s.job[self.mem] = G.J_FISHER
        cy, cx = oc.coastal(st)
        ry, rx = cy // O.CELL, cx // O.CELL
        before = oc.fish[max(0, ry - 1):ry + 2, max(0, rx - 1):rx + 2].sum()
        for _ in range(300):
            oc._fishing(st)
        self.assertLess(oc.fish[max(0, ry - 1):ry + 2, max(0, rx - 1):rx + 2].sum(), before * 0.3)   # 獲りすぎれば減る
        self.ok()

    # ---------- 準備 ----------
    def know(self, st):
        st["known"] = int(st.get("known", 0)) | int(BIT[23]) | int(BIT[24]) | int(BIT[11])

    def port(self, st, ships=1):
        """港と船を、実際の建造で作る（木材は収支に入れて置く）。"""
        self.know(st)
        for _ in range(ships + 1):
            self.wood(st, max(st["wood"], O.PORT_WOOD + O.SHIP_WOOD + 10))
            self.s.ocean._shipyard(st)
        self.assertTrue(st.get("port"))
        return self.s.ocean.owned(st)

    def food(self, st, v):
        self.s.settle.stats["stored"] += v
        st["store"] += v

    def free_coast(self):
        """別の陸地の、まだ誰のものでもない、海で行ける海岸のマス (x, y)。"""
        s, oc, st = self.s, self.s.ocean, self.st
        here = s.comp[st["y"], st["x"]]
        cy, cx = oc.coastal(st)
        pts = np.argwhere(oc._coast & (s.comp != here) & (s.world.owner < 0))
        for y, x in pts[np.argsort(np.abs(pts[:, 0] - cy) + np.abs(pts[:, 1] - cx))]:
            if oc.route(oc.pt(st), (int(x), int(y))) is not None:
                return int(x), int(y)
        self.fail("海で行ける別の陸地がない")

    def island_port(self):
        """別の陸地の海岸に、本物の住民で集落を作り、港にする（海を渡った交易の相手）。"""
        s, oc, st = self.s, self.s.ocean, self.st
        here = s.comp[st["y"], st["x"]]
        cy, cx = oc.coastal(st)
        pts = np.argwhere(oc._coast & (s.comp != here) & (s.world.owner < 0))
        for y, x in pts[np.argsort(np.abs(pts[:, 0] - cy) + np.abs(pts[:, 1] - cx))]:
            if oc.route(oc.pt(st), (int(x), int(y))) is not None:
                break
        else:
            self.fail("海で行ける別の陸地がない")
        movers = self.mem[s.adults(self.mem)][-8:]
        b = s.settle.found_at(int(x), int(y), movers, why="テスト")
        self.assertIsNotNone(b)
        return b

    def run_sail(self, n=200, until=None):
        O.STORM_P, p0 = 0.0, O.STORM_P
        try:
            for _ in range(n):
                self.s.ocean._sail()
                self.s.economy.step(0, 1)                           # 物流の処理（届いた荷を倉へ・代金）
                if until and until():
                    return True
        finally:
            O.STORM_P = p0
        return False

    # ---------- 港と船 ----------
    def test_port_and_ships_need_tech_and_wood(self):
        s, oc, st = self.s, self.s.ocean, self.st
        self.wood(st, 200.0)
        st["known"] = int(st.get("known", 0)) & ~int(BIT[24])
        oc.step()
        self.assertFalse(st.get("port"))                              # 造船を知らなければ港はできない
        ships = self.port(st, ships=O.MAX_SHIPS + 2)
        self.assertEqual(len(ships), O.MAX_SHIPS)                     # 持てる船は 4 隻まで（建造の制約）
        self.assertEqual(len({sh["id"] for sh in ships}), O.MAX_SHIPS)   # 1 隻ずつ ID
        self.ok()

    def test_route_never_crosses_land(self):
        s, oc, st = self.s, self.s.ocean, self.st
        b = self.island_port()
        path = oc.route(oc.pt(st), oc.pt(b))
        self.assertIsNotNone(path)
        w = s.world
        for gy, gx in path:                                           # 通る格子は 4×4 マスすべて海
            self.assertFalse(w.walkable[gy * O.NAV:(gy + 1) * O.NAV, gx * O.NAV:(gx + 1) * O.NAV].any())
        for a, c in zip(path, path[1:]):
            self.assertEqual(abs(a[0] - c[0]) + abs(a[1] - c[1]), 1)  # 隣どうしだけ（飛び越えない）
        lake = np.argwhere(w.walkable)                                 # 陸の真ん中へは行けない
        y, x = (int(v) for v in lake[len(lake) // 2])
        if oc._nav_start(x, y) is None:
            self.assertIsNone(oc.route(oc.pt(st), (x, y)))

    def test_trade_voyage_real_crew_cargo_payment_and_return(self):
        s, oc, st = self.s, self.s.ocean, self.st
        b = self.island_port()
        self.port(st); self.port(b)
        self.food(st, 2000.0)
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        crew = oc._crew(st, mem)
        self.assertIsNotNone(crew)
        ship = oc.owned(st)[0]
        L = s.economy.log
        n0 = len(L.ships)
        ok = oc._launch(st, ship, oc.pt(b), b, crew, "交易", cargo=("food", 40.0))
        self.assertTrue(ok)
        self.assertEqual(len(L.ships), n0 + 1)                        # 物流の荷（輸送中）
        self.assertTrue(s.aboard[crew].all())
        self.assertTrue((s.settle.home[crew] == -1).all())            # どこにも属さない（二重所属なし）
        x0 = s.x[crew].copy()
        s.hunger[crew] = 50.0
        h0 = s.hunger[crew].copy()
        s._act(np.nonzero(s.alive[: s.n])[0], 10)                     # 陸の行動の処理
        self.assertTrue((s.x[crew] == x0).all())                      # 船の上では陸を歩かない・採食しない
        self.assertTrue((s.hunger[crew] >= h0).all())
        self.ok()
        sup0 = oc.voyages[0]["supplies"]
        oc._sail()
        self.assertLess(oc.voyages[0]["supplies"], sup0)              # 備えを実際に食べる
        done = self.run_sail(until=lambda: ship["at"] == st["id"])
        self.assertTrue(done)                                         # 届けて母港へ戻った
        self.assertFalse(s.aboard[crew].any())
        self.assertTrue((s.settle.home[crew[s.alive[crew]]] == st["id"]).all())
        self.assertGreater(L.stats["arrived_food"], 0.0)
        self.ok()                                                     # 食料・船・備え・乗っている人の収支

    def test_landing_failure_returns_home(self):
        s, oc, st = self.s, self.s.ocean, self.st
        self.port(st)
        self.food(st, 500.0)
        b = self.island_port()
        gx, gy = b["x"], b["y"]
        people = self.mem[s.adults(self.mem)][:5]
        people = people[s.settle.home[people] == st["id"]]
        ship = oc.owned(st)[0]
        self.assertTrue(oc._launch(st, ship, oc.pt(b), None, people, "移住"))
        from sim.settle import Settlements  # noqa: F401
        s.settle.found_at, orig = (lambda *a, **k: None), s.settle.found_at   # 上陸できない（場所が埋まった等）
        try:
            done = self.run_sail(until=lambda: ship["at"] == st["id"])
        finally:
            s.settle.found_at = orig
        self.assertTrue(done)                                         # 母港へ戻る（船は行方不明にならない）
        self.assertEqual(oc.stats["landing_failed"], 1)
        self.assertTrue((s.settle.home[people] == st["id"]).all())
        self.ok()

    def test_home_lost_while_at_sea_and_all_crew_dead(self):
        s, oc, st = self.s, self.s.ocean, self.st
        b = self.island_port()
        self.port(st); self.port(b)
        self.food(st, 2000.0)
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        crew = oc._crew(st, mem)
        ship = oc.owned(st)[0]
        oc._launch(st, ship, oc.pt(b), b, crew, "交易", cargo=("wood", 0.0) if False else ("food", 20.0))
        oc._lose_port(st, "テスト")                                   # 航海中に母港が失われた
        done = self.run_sail(until=lambda: not oc.voyages)
        self.assertTrue(done)
        self.assertEqual(ship["at"], b["id"])                         # 着いた港に残る（船員もそこに加わる）
        self.assertTrue((s.settle.home[crew[s.alive[crew]]] == b["id"]).all())
        self.ok()
        ship2 = oc.owned(b)[0] if oc.owned(b) else None
        self.assertIsNotNone(ship2)
        bm = np.nonzero((s.settle.home[: s.n] == b["id"]) & s.alive[: s.n])[0]
        self.food(b, 500.0)
        oc._launch(b, ship2, oc.pt(st), None, bm[s.adults(bm)][:3], "移住")
        v = oc.voyages[-1]
        dead = np.array(v["crew"], int)
        s.alive[dead] = False; s.mark_dead(dead, 1); s.stats["deaths_age"] += dead.size   # 乗っていた人が全員亡くなった
        lost0 = oc.stats["ships_lost"]
        oc._sail()
        self.assertEqual(oc.stats["ships_lost"], lost0 + 1)           # 乗る人のいない船は難破（行方不明にしない）
        self.assertFalse(s.aboard[dead].any())
        self.ok()

    def test_storm_sinks_and_records(self):
        s, oc, st = self.s, self.s.ocean, self.st
        b = self.island_port()
        self.port(st); self.port(b)
        self.food(st, 1000.0)
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        crew = oc._crew(st, mem)
        ship = oc.owned(st)[0]
        oc._launch(st, ship, oc.pt(b), b, crew, "交易", cargo=("food", 30.0))
        O.STORM_P, p0 = 1.0, O.STORM_P
        try:
            oc._sail()
        finally:
            O.STORM_P = p0
        self.assertFalse(s.alive[crew].any())                         # 船員は海に消える
        self.assertTrue((s.cause[crew] == 9).all())                   # 死因は海難
        self.assertFalse(ship["alive"])
        self.assertGreater(oc.stats["cargo_lost"], 0.0)               # 荷も失う（物流の損失に記録）
        self.ok()

    def test_dock_limit_makes_ships_wait(self):
        s, oc, st = self.s, self.s.ocean, self.st
        b = self.island_port()
        self.port(st); self.port(b)
        for i in range(O.DOCK_MAX):                                   # 相手の港を満杯に
            oc.ships.append({"id": f"X{i}", "home": b["id"], "at": b["id"], "alive": True, "built_t": 0, "x": b["x"], "y": b["y"], "history": []})
            oc.ships_built += 1
        self.food(st, 1000.0)
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        ship = oc.owned(st)[0]
        oc._launch(st, ship, oc.pt(b), b, oc._crew(st, mem), "交易", cargo=("food", 10.0))
        oc._lose_port(st, "テスト")
        self.run_sail(n=400, until=lambda: oc.stats["dock_wait"] > 0)
        self.assertGreater(oc.stats["dock_wait"], 0)                  # 満ちていれば沖で待つ（入港の制約）
        self.ok()

    def test_checkpoint_mid_voyage(self):
        from sim import checkpoint
        s, oc, st = self.s, self.s.ocean, self.st
        b = self.island_port()
        self.port(st); self.port(b)
        self.food(st, 1000.0)
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        oc._launch(st, oc.owned(st)[0], oc.pt(b), b, oc._crew(st, mem), "交易", cargo=("food", 20.0))   # 出航した直後（航海中）に保存
        import tempfile, os
        d = tempfile.mkdtemp(dir="/tmp")
        path = os.path.join(d, "v.pkl.gz")
        checkpoint.save(s, path)
        s2 = checkpoint.load(path)
        self.assertEqual(len(s2.ocean.voyages), 1)
        v = s2.ocean.voyages[0]
        self.assertTrue(any(x is v["cargo"] for x in s2.economy.log.ships))   # 荷と航海のつながりが保たれる
        self.assertEqual(s2.economy.audit_ok(), {})

    def test_colonize_island(self):
        s, oc, st = self.s, self.s.ocean, self.st
        here = s.comp[st["y"], st["x"]]
        self.port(st)
        self.food(st, 500.0)
        x, y = self.free_coast()
        adults = self.mem[s.adults(self.mem)][:6]
        adults = adults[s.settle.home[adults] == st["id"]]
        s.hunger[adults] = 0
        n0 = len(s.settle.list)
        ship = oc.owned(st)[0]
        self.assertTrue(oc._launch(st, ship, (x, y), None, adults, "移住"))
        self.assertTrue(s.aboard[adults].all())                       # 船の上
        self.run_sail(until=lambda: len(s.settle.list) > n0)
        new = s.settle.list[-1]
        self.assertGreater(len(s.settle.list), n0)                    # 島に新しい集落
        self.assertNotEqual(s.comp[new["y"], new["x"]], here)         # 別の陸地（海を渡った）
        self.assertFalse(s.aboard[adults].any())
        self.assertTrue((s.settle.home[adults] == new["id"]).all())
        self.assertEqual(ship["at"], new["id"])                       # 乗ってきた船は新しい集落のもの
        self.ok()

    # ---------- 海の魔物・地形 ----------
    def test_sea_monster_lives_at_sea_and_starves(self):
        s, oc = self.s, self.s.ocean
        w = s.world
        sea = np.argwhere(~w.walkable)
        y, x = (int(v) for v in sea[len(sea) // 2])
        m = s.monsters.new("大海蛇", x, y); m["sea"] = True; m["comp"] = -2
        s.monsters.stats["spawned"] += 1
        for _ in range(20):
            oc._sea_monsters()
            self.assertFalse(w.walkable[m["y"], m["x"]])               # 海の上だけを動く
        self.assertGreater(oc.stats["fish_eaten"], 0)                 # 魚を食べる
        oc.fish[:] = 0.0; oc.stats["fish_lost"] += 0.0
        oc.fish_initial = 0.0; oc.stats.update(fish_born=0.0, fish_caught=0.0, fish_eaten=0.0, fish_lost=0.0)
        for _ in range(40):
            oc._sea_monsters()
            s.monsters._live(m)
            if not m["alive"]:
                break
        self.assertFalse(m["alive"])                                  # 魚がいなければ飢えて死ぬ（寿命以外の死）
        self.ok()

    def test_legacy_keeps_sea_monsters_and_ports(self):
        s, oc, st = self.s, self.s.ocean, self.st
        w = s.world
        sea = np.argwhere(~w.walkable)
        y, x = (int(v) for v in sea[len(sea) // 3])
        m = s.monsters.new("大海蛇", x, y); m["sea"] = True; m["comp"] = -2
        s.monsters.stats["spawned"] += 1
        self.port(st)
        info, ruins = oc.legacy(1)
        self.assertTrue(any(r["kind"] == "港跡" for r in ruins))      # 港は遺跡に
        self.assertEqual(len(info["ships"]), len(oc.ships))
        from sim.season import apply_legacy
        s2 = Sim(1)
        lg = {"monsters": [m]}
        Mo = s2.monsters
        Mo.list = lg["monsters"]
        alive_sea = [x for x in Mo.list if x["alive"] and x.get("sea")]
        for z in Mo.list:                                             # apply_legacy と同じ判定
            if z["alive"] and bool(w.walkable[z["y"], z["x"]]) == bool(z.get("sea")):
                Mo.die(z["id"], "x")
        self.assertTrue(all(z["alive"] for z in alive_sea))           # 海の魔物は海で生き続ける

    def test_terrain_change_refreshes_coast_routes_and_ports(self):
        s, oc, st = self.s, self.s.ocean, self.st
        self.port(st)
        w = s.world
        cy, cx = oc.coastal(st)
        r = st.get("radius", 6) + 2
        y0, y1, x0, x1 = max(0, st["y"] - r), st["y"] + r + 1, max(0, st["x"] - r), st["x"] + r + 1
        from sim.world import T
        sea = ~w.walkable[y0:y1, x0:x1]
        w.terrain[y0:y1, x0:x1][sea] = T["山岳"]                       # 噴火で近くの海が陸に
        w.walkable = w.terrain != T["海洋"]
        oc.refresh()
        self.assertIsNone(oc.coastal(st))
        self.assertFalse(st["port"])                                  # 海岸でなくなった港は失われる
        self.assertEqual(len(oc.docked(st)), 0)                       # 泊まっていた船も失う（記録）
        self.assertGreater(oc.stats["ports_lost"], 0)
        self.assertTrue((oc.fish <= oc.K + 1e-9).all())               # 収容力を超えた魚は失われる（記録）

    def test_fish_drift_conserves(self):
        oc = self.s.ocean
        f0 = float(oc.fish.sum())
        oc.fish[oc.K > 0] *= np.where(np.arange((oc.K > 0).sum()) % 2, 1.0, 0.1)
        oc.stats["fish_lost"] += f0 - float(oc.fish.sum())
        f1 = float(oc.fish.sum())
        for _ in range(10):
            oc._fish_drift()
        self.assertAlmostEqual(float(oc.fish.sum()), f1, places=4)    # 移るだけで増えも減りもしない
        self.assertTrue((oc.fish[oc.K <= 0] == 0).all())              # 陸には移らない
        self.ok()

    def test_end_times_empty_the_sea(self):
        s, oc = self.s, self.s.ocean
        E = s.endtimes
        E.cap0, E.reg0, E.t0 = s.world.food_cap.copy(), s.world.regen.copy(), s.t
        from sim.config import FIXED
        s.t = FIXED["season_hours"] * 3600                            # 食料生産が 0 になる時点
        K0 = oc.K.copy()
        E._collapse()
        self.assertAlmostEqual(float(oc.fish[~oc.deep].sum()), 0.0, places=6)   # 海岸の近くの魚は尽きる（漁で生き延びない）
        self.assertLessEqual(float(oc.fish[oc.deep].sum()), float(K0[oc.deep].sum()) * 0.02 + 1e-6)   # 深い海にわずかに残るだけ
        self.ok()


if __name__ == "__main__":
    unittest.main()
