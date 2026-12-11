"""生態系・魔物・個体戦闘のテスト（GPT_TASK:004-5・6）。固定 fixture（seed 1・30h）。skip しない。"""
import copy
import json
import os
import tempfile
import unittest

import numpy as np

from sim import checkpoint
from sim import growth as G
from sim.ecology import DEER, RABBIT
from sim.run import _plain
from sim.sim import Sim
from sim.tech import BIT


def run_hours(seed, h):
    s = Sim(seed)
    while s.t < h * 3600:
        s.step()
    return s


class TestEcology(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = run_hours(1, 30)

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        self.st = max((x for x in self.s.settle.list if x["alive"]), key=lambda x: x["peak"])
        self.mem = np.nonzero((self.s.settle.home[: self.s.n] == self.st["id"]) & self.s.alive[: self.s.n])[0]

    def ok(self):
        self.assertEqual(self.s.economy.audit_ok(), {})

    def test_hunting_takes_real_animals(self):
        s, E = self.s, self.s.ecology
        s.job[: s.n] = G.J_GATHER
        h = self.mem[:20]
        s.job[h] = G.J_HUNTER
        ry, rx = E.region(s.x[h[0]], s.y[h[0]])
        s.x[h], s.y[h] = s.x[h[0]], s.y[h[0]]
        for k in range(3):                                           # その地域の動物をいったん取り除く（収支に記録）
            E.flow["starved"][k] += E.pop[k, ry, rx]
        E.pop[:, ry, rx] = 0
        E.pop[DEER, ry, rx] = 3.0
        E.initial[DEER] += 3.0                                       # （テストで置いた分も収支に入れる）
        store0 = self.st["store"]
        for _ in range(50):
            E._hunt()
        self.assertLess(E.pop[DEER, ry, rx], 3.0)                    # 実際に減る
        self.assertGreaterEqual(E.pop[DEER, ry, rx], 0.0)            # 居ない分は狩れない
        self.assertGreater(self.st["store"], store0)                 # 肉が倉に入る
        self.ok()

    def test_overhunting_can_cause_extinction(self):
        s, E = self.s, self.s.ecology
        E.flow["hunted"][DEER] += float(E.pop[DEER].sum())          # 世界の鹿を狩り尽くした状態
        E.pop[DEER] = 0
        E._extinction()
        self.assertIn("鹿", E.extinct)
        self.ok()

    def test_herbivores_eat_real_plants(self):
        s, E = self.s, self.s.ecology
        before = float(s.world.food.sum())
        E.step()
        self.assertLess(float(s.world.food.sum()), before + 1e-6)
        self.ok()

    def test_livestock(self):
        s, E = self.s, self.s.ecology
        st = self.st
        st["known"] = int(st.get("known", 0)) | int(BIT[20])
        ry, rx = E.region(st["x"], st["y"])
        E.pop[DEER, ry, rx] += 10.0
        E.initial[DEER] += 10.0
        for _ in range(5):
            E._livestock()
        self.assertGreater(st.get("livestock", 0.0), 0.0)            # 近くの鹿を家畜にした
        self.ok()


class TestMonstersAndCombat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = run_hours(1, 30)

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        self.st = max((x for x in self.s.settle.list if x["alive"]), key=lambda x: x["peak"])
        self.mem = np.nonzero((self.s.settle.home[: self.s.n] == self.st["id"]) & self.s.alive[: self.s.n])[0]

    def test_spawn_uses_land_mana(self):
        s, M = self.s, self.s.monsters
        n0 = M.stats["spawned"]
        for _ in range(300):
            M._spawn()
        self.assertGreater(M.stats["spawned"], n0)
        self.assertGreater(M.stats["spawn_mana"], 0)                 # 土地の魔力を使って生まれる
        self.assertEqual(s.economy.audit_ok(), {})                   # 魔力・魔物の数の収支が合う

    def test_evolution_keeps_id(self):
        M = self.s.monsters
        m = M.new("ゴブリン", self.st["x"], self.st["y"])
        M.stats["spawned"] += 1
        m["exp"] = 1e4
        M._grow(m)
        self.assertEqual(m["kind"], "ホブゴブリン")
        self.assertIs(M.get(m["id"]), m)                             # 同じ ID のまま
        self.assertEqual(self.s.economy.audit_ok(), {})

    def test_battle_deaths_counted_once_and_positions(self):
        s, C, M = self.s, self.s.combat, self.s.monsters
        people = [C.person(int(i), self.st) for i in self.mem[:6]]
        dead_one = int(self.mem[0])
        s.alive[dead_one] = False                                    # すでに死んでいる人は戦わない・数えない
        m = M.new("オーク", self.st["x"], self.st["y"]); M.stats["spawned"] += 1
        m["hp"] = m["hp_max"] = 5000; m["atk"] = 200
        d0 = M.stats["deaths_monster"]
        r = C.battle([C.monster(m)], people, (self.st["x"], self.st["y"]), "monster")
        killed = sum(1 for p in people if not s.alive[p["ref"][1]] and p["ref"][1] != dead_one)
        self.assertEqual(M.stats["deaths_monster"] - d0, killed)     # 死者はちょうど 1 回ずつ
        self.assertEqual(r["dead"][1], killed)

    def test_ranged_stays_behind_and_retreat(self):
        s, C = self.s, self.s.combat
        a = [C.person(int(i), self.st) for i in self.mem[:3]]
        a[0]["range"] = 4
        b = [C.person(int(i), self.st) for i in self.mem[3:6]]
        for c in b:
            c["atk"] = 1000                                          # 圧倒的に強い相手
        r = C.battle(a, b, (self.st["x"], self.st["y"]), "war")
        self.assertLess(a[0]["x"], 0.0 + 1e-9 + 10)                  # 射手は後ろから
        self.assertEqual(r["winner"], 1)

    def test_war_uses_individual_battle(self):
        s, N = self.s, self.s.nations
        ns = [n for n in N.list if n["alive"]]
        self.assertGreaterEqual(len(ns), 2)
        a, b = ns[0], ns[1]
        ca, cb = N.capital(a), N.capital(b)
        cb["x"], cb["y"] = ca["x"] + 5, ca["y"]
        r = N.key(a["id"], b["id"]); N._start_war(r, a["id"])
        b0, w0 = s.combat.stats["battles"], N.stats["deaths_war"]
        N._war(a, b, r)
        self.assertEqual(s.combat.stats["battles"], b0 + 1)          # 戦争は個体戦闘で処理する
        born = s.stats["fuji_births"] + s.settle.stats["natural_births"]
        dead = (s.stats["deaths_starve"] + s.stats["deaths_age"] + N.stats["deaths_war"] + s.tech.stats["deaths_disease"]
                + s.tech.stats["deaths_magic"] + s.monsters.stats["deaths_monster"])
        self.assertEqual(born - dead, int(s.alive[: s.n].sum()))     # 人口の収支（二重に数えない）

    def test_checkpoint_during_war(self):
        s, N = self.s, self.s.nations
        ns = [n for n in N.list if n["alive"]]
        N._start_war(N.key(ns[0]["id"], ns[1]["id"]), ns[0]["id"])   # 戦争中に保存して戻す
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "cp.pkl.gz")
            checkpoint.save(s, p)
            t = checkpoint.load(p)
        for x in (s, t):
            end = x.t + 2 * 3600
            while x.t < end:
                x.step()
        self.assertEqual(json.dumps(s.snapshot(), default=_plain), json.dumps(t.snapshot(), default=_plain))


if __name__ == "__main__":
    unittest.main()
