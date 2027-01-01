"""MUSE_TASK:049 準備中だった 8 職の実機能と、偉人・師弟・名家・注文・遺物・世界遺産（sim/crafts.py・sim/renown.py）。"""
import unittest

import numpy as np

from sim import growth as G
from sim.crafts import NEW_JOBS, book, ensure, pid
from sim.jobcmd import JOBS, job_choice
from sim.jobwish import request
from sim.renown import ensure as ensure_renown
from sim.sim import ADULT, Sim

ALL_TECH = (1 << 42) - 1


def world(n=30, known=ALL_TECH):
    s = Sim(3)
    for _ in range(5):
        s.step()
    sid = len(s.settle.list)
    s.settle.list.append({"id": sid, "name": "試験の集落", "x": 100, "y": 100, "alive": True, "nation": -1, "houses": 5, "wood": 500.0, "ore": 200.0,
                          "store": 500.0, "members": n, "raided_t": s.t, "known": known, "happy": 0.7, "research": 0.0, "peak": n, "tools": 0.0})
    ids = []
    for _ in range(n):
        i = s.new_person(100, 100, 0, float(ADULT[0]) + 5)
        s.settle.home[i] = sid
        s.mana[i] = s.mana_max[i] = 50.0
        ids.append(i)
    return s, s.settle.list[sid], ids


def hire(s, i, job):
    s.job[i] = job
    ensure(s).hire(i, job)


class JobsRegistered(unittest.TestCase):
    def test_all_eight_jobs_ready_and_commands(self):
        for n in ("錬金術師", "魔道具師", "医師", "歴史家", "建築家", "芸術家", "魔物使い", "教師"):
            self.assertTrue(JOBS[n]["impl"], n)
            self.assertEqual(job_choice("！" + JOBS[n]["short"]), n)
            self.assertEqual(job_choice("!参加 " + JOBS[n]["formal"]), n)

    def test_new_job_ids_keep_old_and_widen_job_exp(self):
        self.assertEqual((G.J_SMITH, G.J_ALCH, G.J_TEACHER), (12, 13, 20))
        s = Sim(3)
        s.job_exp = s.job_exp[:, :13].copy()
        s._grow(s.cap * 2)
        self.assertEqual(s.job_exp.shape[1], len(G.JOBS))


class Hiring(unittest.TestCase):
    def test_wait_for_tech_then_hire(self):
        s, st, ids = world(known=0)
        i = ids[0]
        self.assertEqual(request(s, i, "あ", "医師"), "就職待ち")          # 薬草学を知らない集落
        self.assertEqual(int(s.job[i]), G.J_NONE)
        st["known"] = ALL_TECH
        from sim.jobwish import step
        step(s)
        self.assertEqual(int(s.job[i]), G.J_DOCTOR)
        self.assertIn(pid(s, i), book(s)["pros"])

    def test_child_waits_and_cap(self):
        s, st, ids = world(n=6)
        kid = s.new_person(100, 100, 0, 1.0)
        s.settle.home[kid] = st["id"]
        self.assertEqual(request(s, kid, "こ", "教師"), "就職待ち")
        for i in ids[:5]:
            hire(s, i, G.J_TEACHER)
        self.assertEqual(request(s, ids[5], "あ", "教師"), "就職待ち")     # 定員（2 + 人口/15）

    def test_autonomous_hire_small_and_only_free_people(self):
        s, st, ids = world(n=40)
        for i in ids[:10]:
            s.job[i] = G.J_FARMER
        for i in ids[10:]:
            s.job[i] = G.J_GATHER                                     # 割り振りのあとの採集者だけが対象
        st["happy"], st["store"] = 0.8, 500.0
        got = {}
        for _ in range(20):
            got.update(ensure(s).allocate(st, np.array(ids)))
        self.assertTrue(got)
        self.assertLessEqual(len(got), 16)
        self.assertTrue(all(int(s.job[i]) == G.J_GATHER or int(s.job[i]) in NEW_JOBS for i in got))   # 農民は動かさない
        self.assertTrue(all(int(s.job[i]) == G.J_FARMER for i in ids[:10]))


class Activities(unittest.TestCase):
    def test_alchemist_consumes_and_records(self):
        s, st, ids = world()
        hire(s, ids[0], G.J_ALCH)
        w0, u0 = st["wood"], s.settle.stats["wood_used"]
        for _ in range(60):
            s.t += 600
            ensure(s).step()
        c = ensure(s)
        self.assertGreater(c.stats["potions"] + c.stats["potion_fail"], 5)
        self.assertLess(st["wood"], w0)
        self.assertAlmostEqual(w0 - st["wood"], s.settle.stats["wood_used"] - u0, places=6)   # 木材の検算に載っている
        self.assertGreater(book(s)["pros"][pid(s, ids[0])]["acts"], 5)

    def test_no_resources_no_potions(self):
        s, st, ids = world()
        st["wood"] = 0.0
        hire(s, ids[0], G.J_ALCH)
        ensure(s).step()
        self.assertEqual(ensure(s).stats["potions"], 0)
        self.assertGreaterEqual(ensure(s).stats["short"], 1)

    def test_doctor_cures_or_cannot(self):
        s, st, ids = world(n=20)
        hire(s, ids[0], G.J_DOCTOR)
        for i in ids[1:10]:
            s.sick[i] = 1
        for _ in range(30):
            s.t += 600
            ensure(s).step()
        self.assertGreater(ensure(s).stats["saved"], 0)
        self.assertLess(int((s.sick[ids] > 0).sum()), 9)
        st["wood"] = 0.0
        for i in ids[10:18]:
            s.sick[i] = 1
        before = ensure(s).stats["untreated"]
        ensure(s).step()
        self.assertGreater(ensure(s).stats["untreated"], before)         # 薬草（資材）がなければ治せない

    def test_doctor_lowers_epidemic_mortality_multiplier(self):
        s, st, ids = world(n=20)
        hire(s, ids[0], G.J_DOCTOR)
        for i in ids[1:8]:
            s.sick[i] = 1
        ensure(s).step()
        self.assertLess(st["doctor_mult"], 1.0)
        self.assertLess(s.tech.medicine(st), s.tech.medicine({**st, "doctor_mult": 1.0}))

    def test_historian_writes_only_real_events(self):
        s, st, ids = world()
        hire(s, ids[0], G.J_HIST)
        for k in range(30):
            s.t += 600
            s.event(f"試験の出来事 {k}", level=3)
        for _ in range(3):
            s.t += 20 * 600
            ensure(s).step()
        ch = [w for w in book(s)["works"] if w["cat"] == "chronicle"]
        self.assertTrue(ch)
        real = {e["id"]: e["text"] for e in s.events}
        for w in ch:
            for e in w["entries"]:
                self.assertEqual(real[e["eid"]], e["text"])                  # 架空の事件は書かない

    def test_architect_builds_wonder_with_materials(self):
        s, st, ids = world(n=110)
        st["peak"] = 110
        hire(s, ids[0], G.J_ARCH)
        w0 = st["wood"]
        for _ in range(400):
            s.t += 600
            ensure(s).step()
        done = [l for l in book(s)["landmarks"] if l["status"] == "現存"]
        self.assertTrue(done)
        self.assertTrue(any(l["wonder"] for l in done))                      # 人口 100 人以上の町の建物は世界遺産
        self.assertLess(st["wood"], w0)
        self.assertTrue(all(l["wood"] > 0 and l["builders"] >= 1 for l in done))

    def test_artist_capped_and_trade_moves_cash_only(self):
        s, st, ids = world()
        hire(s, ids[0], G.J_ARTIST)
        for i in ids[1:]:
            s.cash[i] = 1000.0
        total = float(s.cash[: s.n].sum())
        for _ in range(400):
            s.t += 600
            ensure(s).step()
        ws = [w for w in book(s)["works"] if w["cat"] == "art"]
        self.assertTrue(ws)
        self.assertLessEqual(len(ws), 12)                                    # 1 人 1 期 12 点まで
        self.assertAlmostEqual(float(s.cash[: s.n].sum()), total, places=4)

    def test_tamer_taming_feeding_release(self):
        s, st, ids = world()
        hire(s, ids[0], G.J_TAMER)
        s.exp[ids[0], G.F_COMBAT] = 4000.0
        s.ranks[ids[0], G.F_ADAPT] = 6
        m = s.monsters.new("スライム", 101, 100)
        for _ in range(60):
            s.t += 600
            ensure(s).step()
            if m.get("tamed"):
                break
        self.assertEqual(m.get("tamed"), pid(s, ids[0]))
        self.assertEqual(book(s)["tames"][-1]["status"], "従魔")
        store0 = st["store"]
        ensure(s).step()
        self.assertLess(st["store"], store0)                                 # 餌を食べる
        s.job[ids[0]] = G.J_NONE                                             # 持ち主が職を離れれば解放
        ensure(s).step()
        self.assertIsNone(m.get("tamed"))
        self.assertEqual(book(s)["tames"][-1]["status"], "解放")

    def test_tamed_monster_does_not_raid_and_guard_blocks(self):
        s, st, ids = world()
        st["guards"] = 2
        book(s)["tames"].append({"season": s.season, "status": "従魔", "settlement": st["name"], "kind": "魔狼", "tamer_pid": pid(s, ids[0]), "tamer": "x",
                                 "monster": 0, "events": [], "trust": 5})
        ensure(s).credit(ids[0], 0.0)
        hits = sum(ensure(s).guard_blocks(st, {"kind": "ゴブリン"}) for _ in range(200))
        self.assertTrue(40 < hits < 160)

    def test_teacher_teaches_children_without_free_skill(self):
        s, st, ids = world()
        hire(s, ids[0], G.J_TEACHER)
        kid = s.new_person(100, 100, 0, 3.0)
        s.settle.home[kid] = st["id"]
        e0 = float(s.exp[kid].sum())
        for _ in range(10):
            ensure(s).step()
        self.assertGreater(float(s.exp[kid].sum()), e0)
        self.assertIn(pid(s, kid), book(s)["pros"][pid(s, ids[0])]["students"])

    def test_artificer_device_breaks_and_is_recorded(self):
        s, st, ids = world()
        hire(s, ids[0], G.J_ARTIF)
        for _ in range(80):
            s.t += 600
            s.mana[ids[0]] = 50.0
            ensure(s).step()
        ds = [w for w in book(s)["works"] if w["cat"] == "device"]
        self.assertTrue(ds)
        self.assertTrue(all(w["owner"] for w in ds))
        ws = [w for w in ds if w["status"] == "破損"]
        for w in ws:
            self.assertLessEqual(w["dur"], 0)


class Renown(unittest.TestCase):
    def test_mentor_independence_school_and_no_cycle(self):
        s, st, ids = world(n=30)
        a, b_, c = ids[0], ids[1], ids[2]
        hire(s, a, G.J_ALCH)
        r = ensure(s).pro(a)
        r["score"], r["k"] = 30.0, 2
        ren = ensure_renown(s)
        for _ in range(30):
            s.t += 600
            for i in ids[1:]:
                s.ranks[i, G.F_RESEARCH] = 4
            ren._mentors()
        ms = book(s)["mentors"]
        self.assertTrue(any(m["status"] == "独立" for m in ms))
        ind = next(m for m in ms if m["status"] == "独立")
        self.assertEqual(int(s.job[ind["apprentice_person"]]), G.J_ALCH)
        self.assertEqual(book(s)["pros"][ind["apprentice_pid"]]["master"], ind["master_pid"])
        self.assertFalse(any(m["apprentice_pid"] == m["master_pid"] for m in ms))

    def test_dead_master_ends_training(self):
        s, st, ids = world()
        hire(s, ids[0], G.J_ALCH)
        r = ensure(s).pro(ids[0])
        r["score"], r["k"] = 30.0, 2
        ren = ensure_renown(s)
        for _ in range(40):
            ren._mentors()
            if ren._active():
                break
        self.assertTrue(ren._active())
        s.alive[ids[0]] = False
        ren._mentors()
        self.assertFalse(ren._active())
        self.assertIn("亡くなった", book(s)["mentors"][0]["outcome"])

    def test_greats_need_numbers_not_just_the_job(self):
        s, st, ids = world()
        hire(s, ids[0], G.J_DOCTOR)
        ren = ensure_renown(s)
        ren._greats()
        self.assertEqual(book(s)["greats"], [])                              # 職に就いただけでは偉人にならない
        ensure(s).pro(ids[0])["count"]["saved"] = 160
        ren._greats()
        ren._greats()                                                        # 二重に付かない
        g = book(s)["greats"]
        self.assertEqual([x["cat"] for x in g], ["聖人"])
        self.assertIn("160", g[0]["basis"])

    def test_family_needs_three_generations(self):
        s, st, ids = world()
        a = ids[0]
        b_ = s.new_person(100, 100, 0, float(ADULT[0]) + 2, mother=a)
        c = s.new_person(100, 100, 0, float(ADULT[0]) + 1, mother=b_)
        for i in (a, b_, c):
            s.settle.home[i] = st["id"]
            hire(s, i, G.J_ALCH)
            ensure(s).pro(i)["k"] = 1
        ren = ensure_renown(s)
        ren._families()
        fams = list(book(s)["families"].values())
        self.assertEqual(len(fams), 1)
        self.assertEqual(fams[0]["generations"], 3)
        self.assertEqual(fams[0]["founder"], s.nm(a))
        other = s.new_person(100, 100, 0, float(ADULT[0]) + 2)
        hire(s, other, G.J_ALCH)
        ensure(s).pro(other)["k"] = 1
        ren._families()
        self.assertEqual(len(book(s)["families"]), 1)                        # 単なる他人・同名では名家にならない

    def test_arms_order_delivery_and_ledger(self):
        s, st, ids = world()
        sm, cl = ids[0], ids[1]
        hire(s, sm, G.J_SMITH)
        s.job[cl] = G.J_ADVENTURER
        s.cash[cl], cash_sm = 100.0, float(s.cash[sm])
        total = float(s.cash[: s.n].sum())
        ren = ensure_renown(s)
        for _ in range(40):
            s.t += 600
            ren._orders()
            if s.weapon[cl] >= 0:
                break
        o = book(s)["orders"][0]
        self.assertEqual(o["status"], "納品")
        self.assertGreaterEqual(int(s.weapon[cl]), 0)
        self.assertEqual(s.equipment.items[int(s.weapon[cl])]["where"], ("p", cl))
        self.assertGreater(float(s.cash[sm]), cash_sm)
        self.assertAlmostEqual(float(s.cash[: s.n].sum()), total, places=4)
        self.assertEqual(book(s)["ledger"][-1]["ref"], o["pid"])

    def test_order_cancelled_when_client_dies(self):
        s, st, ids = world()
        hire(s, ids[0], G.J_SMITH)
        s.job[ids[1]] = G.J_ADVENTURER
        s.cash[ids[1]] = 100.0
        st["wood"] = 0.0                                                     # 作れない間に
        ren = ensure_renown(s)
        ren._orders()
        ren._orders()
        self.assertEqual(book(s)["orders"][0]["status"], "製作中" if book(s)["orders"][0]["wait"] else "受注")
        s.alive[ids[1]] = False
        ren._orders()
        self.assertEqual(book(s)["orders"][0]["status"], "取消")
        self.assertEqual(float(s.cash[ids[1]]), 100.0)                       # 支払いは動いていない

    def test_season_end_and_relic_rediscovery_once(self):
        s, st, ids = world()
        c = ensure(s)
        hire(s, ids[0], G.J_ARTIST)
        w = c._work("art", "絵画", ids[0], st, 9.0, "試験の絵", "試験")
        ensure_renown(s).season_end()
        c.season_end()
        self.assertIn(w["status"], ("遺跡に眠る", "失われた"))
        w["status"], w["ruin"] = "遺跡に眠る", "S3-R9"
        ruin = {"id": "S3-R9", "x": 100, "y": 100}
        c.on_relic_found(ruin, st)
        self.assertEqual(w["status"], "再発見")
        owner = dict(w["owner"])
        c.on_relic_found(ruin, st)                                           # 二度は発見しない・所有は変わらない
        self.assertEqual(w["owner"], owner)

    def test_old_pickle_without_book_is_upgraded(self):
        s = Sim(3)
        s.__dict__.pop("book", None)
        s.__dict__.pop("crafts", None)
        s.__dict__.pop("renown", None)
        ensure(s).step()
        ensure_renown(s).step()
        self.assertIn("pros", book(s))
        self.assertTrue(set(ensure_renown(s).public()) >= {"pros", "greats", "mentors", "families", "works", "landmarks"})


class SeasonCarry(unittest.TestCase):
    def test_book_goes_through_the_season_boundary(self):
        import copy
        from tests.test_season import Short, season1
        from sim.season import make_legacy
        s1 = season1()
        c = ensure(s1)
        st = next(x for x in s1.settle.list if x["alive"] or True)
        i = int(np.nonzero(s1.alive[: s1.n] | True)[0][0])
        w = c._work("art", "彫刻", i, st, 12.0, "境界の像", "試験")
        book(s1)["landmarks"].append({"pid": "S1-L0", "kind": "神殿", "name": "境界の大神殿", "settlement": st["id"], "settlement_name": st["name"], "nation": None,
                                       "season": 1, "x": st["x"], "y": st["y"], "status": "現存", "progress": 20.0, "labor": 20.0, "wood": 30.0, "ore": 0.0,
                                       "start_t": 0, "architect_pid": "S1-P1", "architect": "x", "builders": 2, "stall": 0, "wonder": True, "events": []})
        book(s1)["mentors"].append({"pid": "S1-M0", "season": 1, "status": "修行中", "master_pid": "S1-P1", "master": "x", "apprentice_person": 1, "apprentice_pid": "S1-P2",
                                    "apprentice": "y", "job": "医師", "subject": "x", "start_t": 0, "start_year": 0, "steps": 0, "wait": 0, "outcome": None})
        lg = make_legacy(copy.deepcopy(s1))
        self.assertIn("book", lg)
        self.assertEqual(lg["book"]["landmarks"][0]["status"], "遺跡に眠る")       # 建物は遺跡になる
        self.assertEqual(lg["book"]["mentors"][0]["status"], "中断")              # 死者の師弟を次の期へ続けない
        with Short():
            from sim.sim import Sim
            s2 = Sim(1, legacy=copy.deepcopy(lg))
            self.assertEqual(s2.season, 2)
            self.assertEqual(len(book(s2)["landmarks"]), 1)
            for _ in range(300):
                s2.step()
        self.assertEqual(s2.__dict__.get("crafts_errors", 0), 0)
        ww = next(x for x in book(s2)["works"] if x["pid"] == w["pid"])
        self.assertIn(ww["status"], ("遺跡に眠る", "失われた"))                  # 現物は遺跡のルール。二重に現存しない


if __name__ == "__main__":
    unittest.main()
