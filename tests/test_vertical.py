"""縦型（MUSE_TASK:003）: 縦用のキーが無ければ縦の系統は起動しない・キーは env の STREAM_KEY_VERTICAL だけから読む。"""
import os
import tempfile
import unittest
from pathlib import Path

import tools.golive as G


class TestVertical(unittest.TestCase):
    def setUp(self):
        self.saved = G.KEY_FILE
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        G.KEY_FILE = self.saved

    def test_no_vertical_key_means_no_vertical(self):
        G.KEY_FILE = Path(self.d) / "youtube.env"
        G.KEY_FILE.write_text("STREAM_KEY=abc\n")
        self.assertIsNone(G.rtmp_url_vertical())

    def test_vertical_key_builds_second_url(self):
        G.KEY_FILE = Path(self.d) / "youtube.env"
        G.KEY_FILE.write_text("STREAM_KEY=abc\nSTREAM_KEY_VERTICAL=xyz\n")
        u = G.rtmp_url_vertical()
        self.assertTrue(u.endswith("/xyz"))
        self.assertNotIn("abc", u)


if __name__ == "__main__":
    unittest.main()
