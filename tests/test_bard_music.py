"""1/2 プロデューサー指示: 吟遊詩人と音楽家。"""
import unittest

from sim import growth as G
from sim.crafts import book, ensure
from sim.jobcmd import JOBS, job_choice
from tests.test_crafts049 import hire, world


class BardMusicTest(unittest.TestCase):
    def test_commands_and_ids(self):
        self.assertEqual((G.J_BARD, G.J_MUSIC), (21, 22))
        self.assertEqual(G.JOBS[G.J_BARD], "吟遊詩人")
        for t, n in (("！吟遊", "吟遊詩人"), ("!吟遊詩人", "吟遊詩人"), ("！　詩人", "吟遊詩人"), ("！音楽", "音楽家"), ("! 演奏家", "音楽家")):
            self.assertEqual(job_choice(t), n, t)
        self.assertTrue(JOBS["吟遊詩人"]["impl"] and JOBS["音楽家"]["impl"])

    def test_bard_sings_real_things_in_other_towns(self):
        s, st, ids = world()
        other = dict(st, id=len(s.settle.list), name="隣の集落", x=110, y=100, happy=0.5)
        s.settle.list.append(other)
        s.event("オガバ国が建国された", level=3, settlement=st["id"])
        hire(s, ids[0], G.J_BARD)
        for _ in range(300):
            s.t += 600
            ensure(s).step()
        songs = [w for w in book(s)["works"] if w["cat"] == "music" and w["kind"] == "歌"]
        self.assertTrue(songs)
        self.assertLessEqual(len(songs), 12)                           # 1 人 1 期 12 曲まで
        self.assertTrue(all("隣の集落" in w["lore"] for w in songs))    # ほかの集落で歌う
        self.assertGreater(other["happy"], 0.5)

    def test_musician_concerts_raise_happiness_and_use_wood(self):
        s, st, ids = world()
        st["happy"], w0 = 0.5, st["wood"]
        hire(s, ids[0], G.J_MUSIC)
        hire(s, ids[1], G.J_MUSIC)
        for _ in range(300):
            s.t += 600
            ensure(s).step()
        pieces = [w for w in book(s)["works"] if w["cat"] == "music" and w["kind"] == "楽曲"]
        self.assertTrue(pieces)
        self.assertLessEqual(len(pieces), 24)
        self.assertLess(st["wood"], w0)                                  # 楽器に木材を使う
        self.assertTrue(any("合奏" in w["lore"] for w in pieces))


if __name__ == "__main__":
    unittest.main()
