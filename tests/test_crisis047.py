import pickle
import unittest
from unittest import mock

import numpy as np

from sim import crisis as C
from sim.config import FIXED
from sim.sim import Sim

L = FIXED["season_hours"] * 3600


def world(seed=3, season=4):
    s = Sim(seed)
    for _ in range(20):
        s.step()
    s.season = season
    fx, fy = s.world.fuji
    walk = np.argwhere(s.world.walkable & (s.comp == s.fuji_comp))
    y, x = (int(v) for v in walk[np.argmin(np.abs(walk[:, 0] - fy - 12) + np.abs(walk[:, 1] - fx - 6))])
    sid = max([q["id"] for q in s.settle.list], default=-1) + 1
    s.settle.list.append({"id": sid, "name": "試験の集落", "x": x, "y": y, "alive": True, "nation": 0, "houses": 40, "store": 100.0, "pop": 5})
    s.settle.home[np.nonzero(s.alive[: s.n])[0][:6]] = sid
    return s


def run(s, until_frac=0.9, dt=600):
    while s.t < until_frac * L:
        s.t += dt
        C.step(s)


class CrisisTest(unittest.TestCase):
    def setUp(self):
        self.p = mock.patch.object(C, "OFF_FLAG", C.Path("/nonexistent/crisis.off"))
        self.p.start()

    def tearDown(self):
        self.p.stop()

    def test_season3_never_fires(self):
        s = world(season=3)
        run(s)
        self.assertIsNone(C.record(s))

    def test_exactly_one_per_season_and_before_omen(self):
        for seed in (1, 2, 3, 5):
            s = world(seed)
            run(s, 0.8)
            rec = C.record(s)
            self.assertEqual(rec["state"], "終了", seed)
            self.assertTrue(0.4 * L <= rec["t_start"] <= 0.75 * L, (seed, rec["t_start"] / L))
            self.assertEqual(len(C.state(s)["history"]), 1)
            first = dict(rec)
            run(s, 0.95)                                     # 再抽選・再発生しない
            self.assertEqual(C.record(s)["t_start"], first["t_start"])
            self.assertEqual(len(C.state(s)["history"]), 1)

    def test_rng_isolated(self):
        s = world()
        before = s.rng.bit_generator.state
        run(s, 0.9)
        self.assertEqual(s.rng.bit_generator.state, before)

    def test_meteor_real_effects(self):
        s = world()
        with mock.patch.object(C, "IMPLEMENTED", ["隕石落下"]):
            run(s, 0.9)
        rec = C.record(s)
        self.assertEqual(rec["kind"], "隕石落下")
        self.assertGreater(rec["effects"]["crater_tiles"], 0)
        self.assertEqual(C.state(s)["map_revision"], 1)
        log = C.state(s)["terrain_log"]
        self.assertTrue(all(e["id"] == rec["id"] and e["from"] != e["to"] for e in log))
        self.assertAlmostEqual(s.magic.audit()["ore_ground"], 0.0, places=3)     # 鉱石の台帳が釣り合う
        self.assertTrue(s.world.walkable[rec["y"], rec["x"]])                     # 立ち往生の窪地にしない

    def test_tsunami_flood_is_temporary_sink_is_permanent(self):
        s = world()
        with mock.patch.object(C, "IMPLEMENTED", ["大津波"]):
            run(s, 0.9)
        rec = C.record(s)
        self.assertEqual(rec["kind"], "大津波")
        self.assertEqual(rec["wave"]["flooded"], [])                              # 水が引いた
        self.assertEqual(int((~s.world.walkable).sum() - (s.world.terrain == 0).sum()), 0)
        self.assertLessEqual(rec["effects"]["sunk_tiles"], C.SINK_MAX)
        self.assertEqual(len(C.state(s)["terrain_log"]), rec["effects"]["sunk_tiles"])

    def test_pickle_midway_no_double(self):
        s = world()
        with mock.patch.object(C, "IMPLEMENTED", ["隕石落下"]):
            while C.record(s) is None or C.record(s)["state"] != "進行中":
                s.t += 600
                C.step(s)
            s2 = pickle.loads(pickle.dumps(s))
            run(s2, 0.9)
        self.assertEqual(len(C.state(s2)["history"]), 1)
        self.assertEqual(C.state(s2)["map_revision"], 1)
        self.assertEqual(C.state(s2)["ledger"]["ore_in"], C.METEOR_ORE)

    def test_avoid_same_kind_as_previous(self):
        s = world()
        C.state(s)["history"].append({"kind": "隕石落下", "season": 3})
        self.assertEqual(C.choose(s)["kind"], "大津波")

    def test_no_site_is_reported_not_faked(self):
        s = world()
        with mock.patch.dict(C.PLANNERS, {"隕石落下": lambda *_: None, "大津波": lambda *_: None}):
            run(s, 0.8)
        rec = C.record(s)
        self.assertEqual((rec["state"], rec["kind"]), ("終了", None))
        self.assertEqual(C.state(s)["history"], [])

    def test_fuji_reach_kept(self):
        s = world()
        r0 = int((s.comp == s.fuji_comp).sum())
        run(s, 0.9)
        self.assertGreaterEqual(int((s.comp == s.fuji_comp).sum()), r0 * 0.9)


if __name__ == "__main__":
    unittest.main()


class CrisisOmenPublicTest(unittest.TestCase):
    """1/2 プロデューサー指示: 予約の時点から画面に予兆（種類と発生の予定時刻だけ。場所は予告から）。"""

    def test_reserved_is_public_without_place(self):
        from types import SimpleNamespace
        from sim import crisis as C
        s = SimpleNamespace(season=4, crisis=None)
        C.state(s)["records"]["4"] = {"id": "W-S4", "state": "予約", "kind": "隕石落下", "at": 200000, "x": 10, "y": 20}
        cur = C.public(s)["current"]
        self.assertEqual((cur["state"], cur["kind"], cur["at"]), ("予約", "隕石落下", 200000))
        self.assertNotIn("x", cur)
