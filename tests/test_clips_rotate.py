import datetime as dt
import os
import tempfile
import unittest
from pathlib import Path

from tools.clips_rotate import JST, rotate


def touch(p: Path, day: dt.datetime):
    p.write_bytes(b"x")
    ts = day.timestamp()
    os.utime(p, (ts, ts))


class ClipsRotateTest(unittest.TestCase):
    def test_keeps_two_days_only(self):
        now = dt.datetime(2026, 12, 28, 12, 0, tzinfo=JST)
        with tempfile.TemporaryDirectory() as d:
            c = Path(d)
            touch(c / "old.mp4", dt.datetime(2026, 12, 26, 23, 59, tzinfo=JST))
            touch(c / "old.json", dt.datetime(2026, 12, 26, 1, 0, tzinfo=JST))
            touch(c / "yday.mp4", dt.datetime(2026, 12, 27, 0, 0, tzinfo=JST))
            touch(c / "today.json", now)
            touch(c / "note.txt", dt.datetime(2026, 12, 1, tzinfo=JST))
            self.assertEqual(rotate(c, now, dry_run=True)[0], 2)
            self.assertTrue((c / "old.mp4").exists())
            n, _ = rotate(c, now)
            self.assertEqual(n, 2)
            self.assertEqual(sorted(p.name for p in c.iterdir()), ["note.txt", "today.json", "yday.mp4"])

    def test_missing_dir(self):
        self.assertEqual(rotate(Path("/nonexistent/clips")), (0, 0))


if __name__ == "__main__":
    unittest.main()
