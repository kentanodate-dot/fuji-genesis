"""情報伝達のテスト（GPT_TASK:010-2、SPEC 情報伝達 A〜I）。固定 fixture（seed 1・30h）。skip しない。"""
import copy
import unittest

import numpy as np

import sim.info as I
from sim.sim import Sim
from sim.tech import BIT


def run_hours(seed, h):
    s = Sim(seed)
    while s.t < h * 3600:
        s.step()
    return s


class TestInfo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = run_hours(1, 30)

    def setUp(self):
        self.s = copy.deepcopy(self.base)
        self.sts = [st for st in self.s.settle.list if st["alive"]]
        self.assertGreaterEqual(len(self.sts), 3)

    def know(self, st, *ks):
        for k in ks:
            st["known"] = int(st.get("known", 0)) | int(BIT[k])

    def fresh_event(self, st, level=2):
        e = self.s.event(f"テストの大事件（{self.s.t}）", level=level, settlement=st["id"])
        self.s.info._new_items()
        return self.s.info.items[-1]

    def test_only_witness_knows_at_first(self):
        a = self.sts[0]
        it = self.fresh_event(a)
        self.assertEqual(it["truth"], True)
        holders = [st for st in self.sts if it["id"] in self.s.info.kb(st)]
        self.assertEqual(holders, [a])                                  # 届いていない集落は知らない
        self.assertEqual(self.s.info.kb(a)[it["id"]]["acc"], 1.0)

    def test_word_of_mouth_spreads_and_degrades_into_rumor(self):
        s, inf = self.s, self.s.info
        a = self.sts[0]
        it = self.fresh_event(a)
        for _ in range(200):
            inf._word(self.sts)
        holders = [st for st in self.sts if it["id"] in inf.kb(st)]
        self.assertGreater(len(holders), 1)                             # 旅人が伝える
        accs = [inf.kb(st)[it["id"]]["acc"] for st in holders if st is not a]
        self.assertTrue(all(x < 1.0 for x in accs))                     # 伝わるたびに正確さが下がる
        inf.kb(holders[-1])[it["id"]]["acc"] = 0.55
        b = next(st for st in self.sts if st is not holders[-1])
        inf.kb(b).pop(it["id"], None)
        r0 = inf.stats["rumors"]
        inf._pass(holders[-1], b, I.WORD_ACC, "口伝", "word")
        self.assertLess(inf.kb(b)[it["id"]]["acc"], I.RUMOR_ACC)
        self.assertGreater(inf.stats["rumors"], r0)                     # 噂に変わった（事実と区別）

    def test_trade_brings_news_and_discovery(self):
        inf = self.s.info
        a, b = self.sts[0], self.sts[-1]
        it = self.fresh_event(a)
        b.setdefault("known_st", set()).discard(a["id"])
        inf.on_trade(a, b)
        self.assertIn(it["id"], inf.kb(b))
        self.assertTrue(inf.knows_st(b, a["id"]))                       # 荷を送ってきた集落を発見

    def test_press_radio_and_network(self):
        s, inf = self.s, self.s.info
        n = next((n for n in s.nations.list if n["alive"] and len(n["settlements"]) >= 2), None)
        self.assertIsNotNone(n)
        group = [s.settle.list[i] for i in n["settlements"]]
        a, b = group[0], group[1]
        it = self.fresh_event(a)
        inf.kb(b).pop(it["id"], None)
        self.know(b, I.T_PRINT)
        inf._nation_channels(self.sts)
        self.assertEqual(inf.kb(b)[it["id"]]["via"], "新聞")            # 新聞のある集落に届く
        far = next(st for st in self.sts if st.get("nation", -1) != n["id"])
        inf.kb(far).pop(it["id"], None)
        self.know(a, I.T_COMPUTER); self.know(far, I.T_COMPUTER)
        n["gov"] = {**n.get("gov", {}), "power": 0.1, "voice": 0.9}
        inf._global_channels(self.sts)
        self.assertEqual(inf.kb(far)[it["id"]]["acc"], 1.0)             # 通信網は正確なまま世界中に

    def test_censorship_of_bad_news(self):
        s, inf = self.s, self.s.info
        n = next(n for n in s.nations.list if n["alive"])
        a = s.settle.list[n["settlements"][0]]
        far = next(st for st in self.sts if st.get("nation", -1) != n["id"])
        n["gov"] = {**n.get("gov", {}), "power": 0.9, "voice": 0.1}    # 力の強い政治
        it = self.fresh_event(a)
        it["type"], it["nation"] = "戦闘", n["id"]
        blocked = sum(inf._censored(it, a, far) for _ in range(200))
        self.assertGreater(blocked, 100)                                # 自国の悪い知らせは外へ出にくい
        it["type"] = "技術"
        self.assertFalse(any(inf._censored(it, a, far) for _ in range(50)))

    def test_fakes_are_marked_false(self):
        s, inf = self.s, self.s.info
        I.FAKE_P, p0 = 1.0, I.FAKE_P
        try:
            for st in self.sts:                                         # 他国を知っている状態にする
                for n in s.nations.list:
                    if n["alive"]:
                        st.setdefault("known_st", set()).update(n["settlements"])
            inf._fakes(self.sts)
        finally:
            I.FAKE_P = p0
        fakes = [it for it in inf.items if not it["truth"]]
        self.assertTrue(fakes)
        self.assertTrue(all(it["event"] is None for it in fakes))       # 事件（事実）には結びつかない

    def test_unknown_nations_do_not_meet(self):
        s, inf = self.s, self.s.info
        alive = [n for n in s.nations.list if n["alive"]]
        if len(alive) < 2:
            self.skipTest("国が 2 つない")
        a, b = alive[0], alive[1]
        for x, y in ((a, b), (b, a)):
            x["known_nations"] = set()
            for sid in x["settlements"]:
                s.settle.list[sid]["known_st"] = set()
        self.assertFalse(inf.nation_knows(a, b))
        s.settle.list[a["settlements"][0]]["known_st"].add(b["settlements"][0])
        self.assertTrue(inf.nation_knows(a, b))                         # 1 つの集落が知れば国も知る


if __name__ == "__main__":
    unittest.main()
