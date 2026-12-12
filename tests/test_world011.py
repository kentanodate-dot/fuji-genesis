"""GPT_TASK:011 の新しい仕組みのテスト（値は暫定）。固定 fixture（seed 2・60h）。skip しない。"""
import copy
import unittest

import numpy as np

import sim.climate as C
import sim.fantasy as FA
import sim.lineage as LI
import sim.transport as TR
from sim import growth as G
from sim.sim import Sim
from sim.tech import BIT


class TestWorld011(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = Sim(2)
        while s.t < 60 * 3600:
            s.step()
        cls.base = s

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        self.sts = [st for st in self.s.settle.list if st["alive"]]
        self.st = max(self.sts, key=lambda x: x.get("members", 0))
        self.mem = np.nonzero((self.s.settle.home[: self.s.n] == self.st["id"]) & self.s.alive[: self.s.n])[0]

    def ok(self):
        self.assertEqual(self.s.economy.audit_ok(), {})

    # ---------- 四季・気候 ----------
    def test_seasons_average_to_one_and_winter_disease(self):
        avg = sum(C.REGEN.values()) / 4
        self.assertAlmostEqual(avg, 1.0, places=6)                        # 温和な所の年平均は今までと同じ
        self.assertAlmostEqual((C.DISEASE_WINTER + 3 * C.DISEASE_OTHER) / 4, 1.0, places=6)
        cl = self.s.climate
        names = {cl.season(t) for t in range(0, 360, 10)}
        self.assertEqual(names, set(C.SEASONS))
        self.s.t = (self.s.t // 360) * 360 + 300                          # 冬
        cl.season_now = None
        cl.step()
        cold = cl.factor[cl.zone == 0]
        if cold.size:
            self.assertTrue((cold <= C.COLD_WINTER * 1.5 + 1e-6).all())  # 寒い所の冬は厳しい
        self.assertEqual(cl.disease_mult(), C.DISEASE_WINTER)

    # ---------- 家畜・沿岸航路 ----------
    def test_pack_animals_need_feed_and_capacity(self):
        s, tr = self.s, self.s.transport
        a, b = self.sts[0], self.sts[1]
        from sim.ecology import DEER
        a["livestock"] = a.get("livestock", 0.0) + 10.0
        s.ecology.flow["born"][DEER] += 10.0                              # （置いた家畜を動物の台帳に入れる）
        s.settle.stats["stored"] += 100.0; a["store"] += 100.0
        tr.used = {}
        self.assertEqual(tr.plan("wood", 20.0, a, b)["mode"], "家畜")
        self.assertGreater(tr.stats["pack_feed"], 0.0)                    # 飼い葉を使う
        tr.used = {}
        tr.plan("wood", TR.PACK_CAP * 10, a, b)
        self.assertNotEqual(tr.plan("wood", 1.0, a, b)["mode"], "家畜")    # 容量いっぱい
        self.ok()

    # ---------- 種族の環境派生 ----------
    def test_environmental_variant_and_inheritance(self):
        s, lin = self.s, self.s.lineage
        st = self.st
        s.climate.zone[st["y"], st["x"]] = 0                              # 寒い土地（試験の準備）
        sp = int(np.bincount(s.species[self.mem]).argmax())
        grp = self.mem[s.species[self.mem] == sp][: max(LI.MIN_NATIVES, 30)]
        if grp.size < LI.MIN_NATIVES:
            grp = self.mem[: LI.MIN_NATIVES]
            s.species[grp] = sp
        s.native[grp] = st["id"]
        s.gen_local[grp] = LI.MIN_GEN
        lin.step()
        self.assertIn(sp, st.get("variant", {}))                          # 土地に適応した系統
        v = lin.variants[st["variant"][sp]]
        self.assertTrue(v["name"].startswith("雪国の"))
        self.assertTrue((s.variant[grp] == v["id"]).all())
        s.climate.zone[s.y[grp[:5]].astype(int), s.x[grp[:5]].astype(int)] = 0   # その人たちが今いる所も寒い土地（準備）
        m = lin.hunger_mult(grp[:5])
        self.assertTrue((m == LI.ADAPT).all())                            # 生まれた気候帯でお腹が減りにくい
        mother = int(grp[0])
        kid = s.new_person(st["x"], st["y"], sp, 0.0, mother=mother)
        self.assertEqual(int(s.variant[kid]), v["id"])                    # 受け継ぐ
        self.assertTrue(any(x["kind"] == "環境の系統" for x in lin.tree()))

    # ---------- 魔王軍・勇者の挑戦 ----------
    def test_demon_army_and_brave_challenge(self):
        s, fan = self.s, self.s.fantasy
        st = self.st
        lord = s.monsters.new("オーク", st["x"] + 3, st["y"]); s.monsters.stats["spawned"] += 1
        lord["comp"] = int(s.comp[st["y"], st["x"]])
        if not s.world.walkable[lord["y"], lord["x"]]:
            lord["x"], lord["y"] = st["x"], st["y"]
        grunt = s.monsters.new("ゴブリン", lord["x"], lord["y"]); s.monsters.stats["spawned"] += 1
        grunt["comp"] = lord["comp"]
        s.legends.slots["魔王"] = lord["id"]
        fan._army()
        self.assertEqual(grunt.get("army"), lord["id"])                   # 魔王軍に加わる
        self.assertEqual(fan.aggr_mult(grunt), FA.ARMY_AGGR)
        b = int(self.mem[s.adults(self.mem)][0])
        s.legends.slots["勇者"] = b
        s.exp[b, G.F_COMBAT] = 1e6
        s.bravery[b] = 1.0
        st["army_raided"] = s.t
        for _ in range(100):
            fan._duel()
            if fan.stats["duels"]:
                break
        self.assertGreater(fan.stats["duels"], 0)                         # 勇者が自分で挑んだ（個体戦闘）
        self.assertTrue(any("魔王" in e["text"] and "挑んだ" in e["text"] for e in s.events[-20:]))

    # ---------- ドラゴン・魔物の里 ----------
    def test_dragon_lair_sleep_and_raid(self):
        s, fan = self.s, self.s.fantasy
        st = self.st
        d = s.monsters.new("ドラゴン", st["x"], st["y"]); s.monsters.stats["spawned"] += 1
        d["hungry"] = False
        fan._dragons()
        self.assertIn("lair", d)                                          # 巣を持つ
        d["hungry"] = True
        s.settle.stats["stored"] += 100.0; st["store"] += 100.0
        FA.DRAGON_RAID_P, p0 = 1.0, FA.DRAGON_RAID_P
        try:
            fan._dragons()
        finally:
            FA.DRAGON_RAID_P = p0
        self.assertGreater(fan.stats["dragon_raids"], 0)                  # 倉を襲う（財宝をため込む）
        self.assertGreater(d["hoard"], 0.0)
        self.ok()

    def test_monster_town(self):
        s, fan = self.s, self.s.fantasy
        st = self.st
        for _ in range(5):
            m = s.monsters.new("ホブゴブリン", st["x"], st["y"]); s.monsters.stats["spawned"] += 1
            m["intelligent"] = True
        fan._monster_towns()
        self.assertEqual(fan.stats["monster_towns"], 1)                   # 知性を得た魔物が里を作る
        self.assertTrue(any(r["kind"] == "monster_town" for r in fan.records()))

    # ---------- 称号・付与・神器 ----------
    def test_titles_enchanter_and_sacred(self):
        s, fan = self.s, self.s.fantasy
        i = int(self.mem[0])
        s.kills[i] = 30
        fan._titles()
        self.assertTrue(any(t["title"] == "剣聖" and t["person"] == i for t in fan.titles))
        n0 = len(fan.titles)
        fan._titles()
        self.assertEqual(len(fan.titles), n0)                             # 一度だけ
        for _ in range(3):
            fan.on_enchant(int(self.mem[1]))
        self.assertTrue(any(t["title"] == "付与師" for t in fan.titles))
        it = {"id": 999, "kind": "剣", "mat": "鉄", "q": 4, "name": "試験の剣", "alive": True, "history": [(0, f"{i} が手にした")]}
        s.equipment.items.append(it)
        s.religion.gods.append({"id": len(s.religion.gods), "name": "試験の神", "hero": i, "faith": 0.0, "state": "活動", "history": []})
        fan._sacred()
        self.assertTrue(it.get("sacred"))                                 # 神格化された英雄の伝説の装備は神器

    # ---------- 地下の魔物・闇市場・復讐・裏切り・冒険者ギルド ----------
    def test_depth_monsters_and_dungeon_link(self):
        s, ug = self.s, self.s.underground
        st = self.st
        r = ug.region(st)
        ug.sites[r] = {"st": st["id"], "city": False, "decay": 0.0, "entrances": 1, "since": 0, "lang": None}
        before = float(ug.dug.sum())
        ug.dug[r][-1] = max(ug.dug[r][-1], 30.0)
        ug.dug_initial += float(ug.dug.sum()) - before
        s.magic.mana[max(0, st["y"] - 6):st["y"] + 7, max(0, st["x"] - 6):st["x"] + 7] += 0.0
        ug.rng_backup = s.rng
        spawned0 = s.monsters.stats["spawned"]
        for _ in range(400):
            ug._depths()
            if s.monsters.stats["spawned"] > spawned0:
                break
        self.ok()                                                         # 魔物が出てきても魔力・魔物の台帳は合う

    def test_black_market_and_revenge(self):
        s, lw = self.s, self.s.law
        n = next((x for x in s.nations.list if x["alive"] and x.get("cur") is not None), None)
        self.assertIsNotNone(n)
        buyer = s.nations.capital(n)
        buyer["econ"] = max(2, buyer.get("econ", 0))
        s.economy.mint(n["cur"], ("m", buyer), 100.0)
        gang = s.orgs._new("盗賊団", "試験の盗賊団", int(self.mem[0]), buyer, self.mem[:3].tolist(), -1)
        st0 = {x["id"]: x["store"] for x in s.settle.list}
        stored0 = s.settle.stats["stored"]
        lw._black_market(gang, 10.0)                                      # 買い手は近くのお金のある市場から選ばれる
        got = [x for x in s.settle.list if x["store"] > st0[x["id"]] + 1e-9]
        self.assertEqual(len(got), 1)                                     # 盗んだ食料がどこか 1 つの倉へ
        self.assertAlmostEqual(got[0]["store"] - st0[got[0]["id"]], 10.0, places=6)
        self.assertAlmostEqual(s.settle.stats["stored"] - stored0, 10.0, places=6)   # 記録つき
        self.assertGreater(sum(gang["wallet"].values()), 0.0)             # 代金は盗賊団の財布へ
        a, v, k = (int(x) for x in self.mem[s.adults(self.mem)][:3])
        s.spouse[v] = k; s.bravery[k] = 1.0
        s.x[v], s.y[v] = s.x[a], s.y[a]
        s.jealousy[a] = 1.0; s.rival[a] = v
        for _ in range(500):
            lw._crime(a)
            if not s.alive[v]:
                break
        self.assertFalse(s.alive[v])
        self.assertEqual(int(s.revenge[k]), a)                            # 残された伴侶は復讐を誓う
        self.ok()

    def test_adventurer_guild_is_an_org(self):
        s = self.s
        self.st["guild"] = True
        s.job[self.mem[:3]] = G.J_ADVENTURER
        s.orgs._adventurer_guilds()
        g = next(o for o in s.orgs.alive("冒険者ギルド") if o["base"] == self.st["id"])
        self.assertGreaterEqual(len(g["members"]), 3)


if __name__ == "__main__":
    unittest.main()
