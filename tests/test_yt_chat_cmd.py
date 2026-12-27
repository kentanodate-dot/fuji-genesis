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
