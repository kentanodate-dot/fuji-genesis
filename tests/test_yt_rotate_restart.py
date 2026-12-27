import unittest
from unittest import mock

from tools import yt_rotate as R


def _run(rc_map):
    def f(cmd, **kw):
        key = " ".join(cmd[:3])
        for k, v in rc_map.items():
            if k in key:
                return mock.Mock(returncode=v[0], stdout=v[1], stderr="")
        return mock.Mock(returncode=0, stdout="", stderr="")
    return f


class RestartLive(unittest.TestCase):
    def test_returns_true_when_stream_comes_back(self):
        with mock.patch("tools.yt_rotate.subprocess.run", side_effect=_run({"restart": (0, ""), "is-active": (0, ""), "ss": (0, "h\nx\n")})), \
             mock.patch("tools.yt_rotate.time.sleep"), mock.patch("tools.yt_rotate.log"):
            self.assertTrue(R.restart_live(wait_s=60))

    def test_returns_false_when_systemctl_fails(self):
        with mock.patch("tools.yt_rotate.subprocess.run", side_effect=_run({"restart": (1, "")})), mock.patch("tools.yt_rotate.log"):
            self.assertFalse(R.restart_live())

    def test_returns_false_when_stream_never_returns(self):
        clock = iter(range(0, 10000, 30))
        with mock.patch("tools.yt_rotate.subprocess.run", side_effect=_run({"restart": (0, ""), "is-active": (0, ""), "ss": (0, "h\n")})), \
             mock.patch("tools.yt_rotate.time.sleep"), mock.patch("tools.yt_rotate.time.time", side_effect=lambda: next(clock)), mock.patch("tools.yt_rotate.log"):
            self.assertFalse(R.restart_live(wait_s=100))


if __name__ == "__main__":
    unittest.main()
