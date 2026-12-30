"""MUSE_TASK:046 年越しの挨拶（ひまり）と画面の帯の時刻の定数。"""
import tempfile
import unittest
from pathlib import Path

from himari.commentator import Himari, mock_llm, mock_voice
from tools import himari_loop as L

JST_2027 = 1798729200.0


class TestNewYear(unittest.TestCase):
    def test_greeting_only_around_midnight(self):
        self.assertIsNone(L.newyear_greeting(JST_2027 - 3600))
        self.assertIsNone(L.newyear_greeting(JST_2027 - 21))
        self.assertIsNotNone(L.newyear_greeting(JST_2027 - 19))
        self.assertIsNotNone(L.newyear_greeting(JST_2027 + 100))
        self.assertIsNone(L.newyear_greeting(JST_2027 + 181))

    def test_announce_once_and_before_reply(self):
        h = Himari(Path(tempfile.mkdtemp()), llm=mock_llm, voice=mock_voice)
        h.queue.append({"eseq": 1, "text": "コメント", "type": "コメント", "level": 3, "_flash": False, "_birth": False})
        for _ in range(3):
            h.announce(*L.newyear_greeting(JST_2027))
        self.assertEqual(sum(1 for e in h.queue if e.get("type") == "配信"), 1)
        self.assertEqual(h.queue[0]["type"], "配信")      # 先頭に入るが、コメントの返事も待ち行列に残る
        self.assertEqual(len(h.queue), 2)

    def test_jst_constant(self):
        import datetime as d
        self.assertEqual(d.datetime(2027, 1, 1, tzinfo=d.timezone(d.timedelta(hours=9))).timestamp(), L.NEWYEAR_AT)


if __name__ == "__main__":
    unittest.main()
