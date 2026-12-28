import unittest

from tools.yt_chat import camera_target, dungeon_role, vote_choice


class FullWidthCommandTest(unittest.TestCase):
    """031: 全角の「！」・全角スペースでもコマンドが通る。"""

    def test_dungeon_role_all_forms(self):
        for t in ("！　剣", "! 剣", "！剣", "!剣", "！ダンジョン　剣", "!ダンジョン 剣", "！　ダンジョン　剣", "！参戦　剣"):
            self.assertEqual(dungeon_role(t), "剣士", t)
        self.assertEqual(dungeon_role("！ダンジョン"), "?")

    def test_not_a_command(self):
        for t in ("!なにか", "こんにちは", "剣"):
            self.assertIsNone(dungeon_role(t), t)

    def test_vote_and_camera(self):
        self.assertEqual(vote_choice("！投票　２"), "#2")
        self.assertEqual(vote_choice("! 投票 ダンジョン"), "ダンジョン")
        self.assertEqual(camera_target("！カメラ　富士山"), "富士山")
        self.assertEqual(camera_target("!　カメラ 英雄"), "英雄")


if __name__ == "__main__":
    unittest.main()


class JobChoiceTest(unittest.TestCase):
    def test_ruins_job_forms(self):
        from tools.yt_chat import job_choice
        for t in ["!遺跡調査員", "！遺跡調査員", "！　遺跡", "!調査員", "！調査", "！職業　遺跡調査員", "! 職業 遺跡"]:
            self.assertEqual(job_choice(t), "遺跡調査員", t)
        for t in ["遺跡調査員", "！剣", "！遺跡を見たい", "！カメラ　遺跡", "こんにちは"]:
            self.assertIsNone(job_choice(t), t)


class PollIntervalTest(unittest.TestCase):
    """042: コメントが来てから 5 分は短い間隔。1 日の上限を超えたら元に戻す。"""

    def test_interval(self):
        import tempfile
        import time
        from pathlib import Path
        from tools import yt_chat as Y
        d = Path(tempfile.mkdtemp()); (d / "himari").mkdir()
        c = Y.Chat(d, d)
        self.assertEqual(c.interval(), Y.POLL_S)
        c.last_msg = time.time()
        self.assertEqual(c.interval(), Y.POLL_ACTIVE_S)
        c.polls = Y.POLL_DAY_MAX
        self.assertEqual(c.interval(), Y.POLL_S)
