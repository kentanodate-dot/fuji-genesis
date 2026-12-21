"""効果音（MUSE_TASK:009）: 実際の事件の文・種類からだけ鳴らす種類を決める・同時なら優先の 1 つ。"""
import json
import unittest

from tools import sfx as S


def L(**e):
    return json.dumps(e, ensure_ascii=False)


class TestSfx(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(S.match(L(type="国家", text="タトダ国がハハミ国に宣戦した")), "war")
        self.assertEqual(S.match(L(type="国家", text="タトダ国が建国された（建国者 809）")), "found")
        self.assertEqual(S.match(L(type="ダンジョン", text="集落33の地下迷宮が集落33の冒険者に完全に攻略された")), "clear")
        self.assertEqual(S.match(L(type="訃報", text="「a」さんが寿命で亡くなった")), "death")
        self.assertEqual(S.match(L(type="結婚", text="ラムドとティフィが結婚した")), "marry")
        self.assertEqual(S.match(L(type="出生", name_source="コメント", text="「a」さんが生まれた")), "birth")
        self.assertIsNone(S.match(L(type="出生", name_source="自動", text="「b」が富士山から生まれた")))
        self.assertIsNone(S.match("壊れた行"))

    def test_one_at_a_time_by_priority(self):
        self.assertEqual(S.pick([L(type="結婚", text="x"), L(type="国家", text="A国が建国された")]), "found")

    def test_sounds_are_short_and_normalized(self):
        b = S.build()
        for k, v in b.items():
            self.assertLessEqual(len(v) / S.SR, 2.6, k)
            self.assertAlmostEqual(float(abs(v).max()), 1.0, places=3)


if __name__ == "__main__":
    unittest.main()
