"""法律・犯罪のテスト（GPT_TASK:010-2、SPEC 採用方針。値は暫定）。固定 fixture（seed 2・60h）。skip しない。"""
import copy
import unittest

import numpy as np

import sim.law as LW
from sim import growth as G
from sim.sim import Sim


class TestLaw(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = Sim(2)
        while s.t < 60 * 3600:
            s.step()
        cls.base = s

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        self.n = next(n for n in self.s.nations.list if n["alive"] and n.get("cur") is not None)
        self.st = self.s.nations.capital(self.n)
        self.mem = np.nonzero((self.s.settle.home[: self.s.n] == self.st["id"]) & self.s.alive[: self.s.n])[0]
        self.ad = self.mem[self.s.adults(self.mem)]

    def ok(self):
        self.assertEqual(self.s.economy.audit_ok(), {})

    def balance(self):
        s = self.s
        r = s.snapshot()
        d = sum(r[k] for k in ("deaths_age", "deaths_starve", "deaths_disease", "deaths_war", "deaths_magic", "deaths_monster",
                               "deaths_disaster", "deaths_mana", "deaths_sea", "deaths_cave", "deaths_murder", "deaths_executed"))
        self.assertEqual(r["fuji_births"] + r["natural_births"] - d, r["pop"])

    def test_law_depends_on_government(self):
        lw, n = self.s.law, self.n
        n["gov"] = {**n["gov"], "power": 0.9, "voice": 0.1}
        self.assertTrue(LW.DEATH_PENALTY_ENABLED)                       # 死刑はプロデューサー承認済み
        hard = dict(lw.law(n))
        n["gov"] = {**n["gov"], "power": 0.2, "voice": 0.9}
        soft = dict(lw.law(n))
        self.assertGreater(hard["theft"], soft["theft"])               # 善悪は固定しない（国の法で重さが違う）
        self.assertTrue(hard["death_penalty"]) ; self.assertFalse(soft["death_penalty"])
        self.assertGreater(lw.stats["law_changes"], 0)                  # 体制が変われば法を改める

    def guards(self, k):
        self.s.job[self.ad[:k]] = G.J_HUNTER

    def test_theft_trial_fine_and_jail(self):
        s, lw = self.s, self.s.law
        thief, victim = int(self.ad[-1]), int(self.ad[-2])
        cur = self.n["cur"]
        for i in (thief, victim):
            if s.cur[i] != cur and s.cash[i] > 1e-9:
                s.economy.burn(int(s.cur[i]), ("p", i), float(s.cash[i]))
        s.economy.mint(cur, ("p", victim), 100.0)
        self.guards(len(self.ad) // 2)
        self.n["gov"] = {**self.n["gov"], "power": 0.9, "voice": 0.1}
        lw.rng = np.random.default_rng(0)
        s.x[victim], s.y[victim] = s.x[thief], s.y[thief]
        lw._victim = lambda i: victim
        for _ in range(50):
            lw._crime(thief)
            if s.jailed[thief] > s.t:
                break
        self.assertGreater(lw.stats["theft"] + lw.stats["robbery"], 0)
        self.assertGreater(lw.stats["caught"], 0)                       # 衛兵に捕まり
        self.assertGreater(s.jailed[thief], s.t)                        # 牢屋へ
        lw._release()
        self.assertEqual(s.job[thief], G.J_NONE)                        # 牢屋では働かない
        s.t = int(s.jailed[thief]) + 1
        g0 = float(s.desire[thief, 0])
        lw._release()
        self.assertEqual(s.jailed[thief], 0)
        self.assertLess(float(s.desire[thief, 0]), g0 + 1e-9)           # 更生
        self.ok()

    def test_murder_and_death_penalty_are_counted(self):
        s, lw = self.s, self.s.law
        a, b = int(self.ad[0]), int(self.ad[1])
        s.jealousy[a] = 1.0
        s.rival[a] = b
        self.guards(len(self.ad))
        self.n["law_key"] = None
        self.n["gov"] = {**self.n["gov"], "power": 0.9, "voice": 0.1}  # 死刑のある国
        s.x[b], s.y[b] = s.x[a], s.y[a]                                  # 相手が近くにいる
        for _ in range(500):
            lw._crime(a)
            if not s.alive[b]:
                break
        self.assertFalse(s.alive[b])
        self.assertEqual(int(s.cause[b]), 11)                           # 死因「殺人」
        if not s.alive[a]:
            self.assertEqual(int(s.cause[a]), 12)                       # 捕まれば死刑（死因「刑死」）
            ev = [e["text"] for e in s.events if e.get("person") == a]
            k1 = next(k for k, x in enumerate(ev) if "を殺した" in x)
            k2 = next(k for k, x in enumerate(ev) if "裁かれた" in x)
            k3 = next(k for k, x in enumerate(ev) if "死刑" in x)
            self.assertTrue(k1 < k2 < k3)                               # 罪 → 裁判 → 判決と執行（因果の順）
            self.assertEqual(sum("死刑" in x for x in ev), 1)           # 二重に執行しない
        self.balance()
        self.ok()

    def test_exiles_become_bandits_raid_and_bounty(self):
        s, lw = self.s, self.s.law
        crooks = self.ad[:4]
        s.x[crooks], s.y[crooks] = s.x[crooks[0]], s.y[crooks[0]]        # 近くにいる追放者
        for i in crooks:
            lw._exile(int(i), self.st)
        lw._bandits()
        gang = next(o for o in s.orgs.alive("盗賊団"))
        self.assertGreaterEqual(len(gang["members"]), LW.BANDIT_MIN)    # 盗賊団になる
        other = next(x for x in s.settle.list if x["alive"] and x is not self.st)
        s.settle.stats["stored"] += 50.0; self.st["store"] += 50.0
        sh = s.economy.log.ship("food", 20.0, s.settle.list[gang["base"]], other, {"kind": "barter"})
        self.assertIsNotNone(sh)
        lw.rng = np.random.default_rng(1)
        for _ in range(400):
            lw._raid(gang, np.array(gang["members"]))
            if lw.stats["bandit_raids"]:
                break
        self.assertGreater(lw.stats["bandit_raids"], 0)                 # 荷を襲う（押収として記録）
        self.ok()
        base = s.settle.list[gang["base"]]
        if base.get("nation", -1) >= 0:
            s.job[np.nonzero((s.settle.home[: s.n] == base["id"]) & s.alive[: s.n])[0][:5]] = G.J_ADVENTURER
            head = int(gang["leaders"][-1][1])
            for _ in range(400):
                lw._bounty(gang, np.array(gang["members"]))
                if not s.alive[head]:
                    break
            self.assertFalse(s.alive[head])                             # 賞金首が討たれた
        self.balance()
        self.ok()

    def test_corruption_raises_unrest(self):
        s, lw, n = self.s, self.s.law, self.n
        lead = int(n["leader"])
        s.desire[lead, 0] = 1.0
        if s.cur[lead] != n["cur"] and s.cash[lead] > 1e-9:
            s.economy.burn(int(s.cur[lead]), ("p", lead), float(s.cash[lead]))
        n["gov"] = {**n["gov"], "power": 0.5, "voice": 0.0}            # 汚職に甘い
        s.economy.mint(n["cur"], ("t", n), 500.0)
        u0 = n["unrest"]
        for _ in range(300):
            lw._corruption()
        self.assertGreater(lw.stats["corruption"], 0)
        self.assertGreater(n["unrest"], u0)                             # 腐敗は不満を高める
        self.ok()


if __name__ == "__main__":
    unittest.main()
