"""MUSE_TASK:048 「！初詣」「！あけおめ」の検知・挨拶・頻度制限。"""
import unittest

from tools.himari_loop import GreetGate, greeting_line, is_greeting


class TestGreeting(unittest.TestCase):
    def test_検知(self):
        for t in ("！初詣", "!初詣", "！　初詣", "! あけおめ", "！あけおめ！", "！明けましておめでとう"):
            self.assertTrue(is_greeting(t), t)
        for t in ("初詣", "初詣に行く！", "！剣", "", "あけおめ"):
            self.assertFalse(is_greeting(t), t)

    def test_生きているキャラは実データで言及(self):
        s = greeting_line("tenten0324", [{"name": "tenten0324", "age": 152.9, "sp": "ドワーフ", "job": "狩人"}])
        self.assertTrue("152歳" in s and "狩人" in s and "長生き" in s)

    def test_いなければ通常の誕生(self):
        self.assertIn("新しい命", greeting_line("ぬし", [{"name": "別人", "age": 3}]))

    def test_頻度制限(self):
        g = GreetGate()
        self.assertTrue(g.allow("a", 1000))
        self.assertFalse(g.allow("a", 1100))
        self.assertTrue(g.allow("b", 1100))
        self.assertFalse(g.allow("b", 1105))
        self.assertTrue(g.allow("a", 1700))


if __name__ == "__main__":
    unittest.main()
