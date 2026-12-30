"""MUSE_TASK:035 BGM 20 曲ループ: 場面の選び方・順番・ループ・クロスフェード（合成の音で確かめる）。"""
import unittest
from pathlib import Path

import numpy as np

from tools import bgm20

SR = bgm20.OUT_SR


def fake_loader(path):
    n = 10 * SR                                   # 10 秒の曲。値は曲ごとに一定（番号 × 1000）
    v = int(Path(path).stem) * 1000
    return np.full((n, 2), v, np.int16)


def tracks():
    mk = lambda no, scene: {"no": no, "title": f"T{no}", "file": f"{no}", "scene": scene}
    return {"平和": [mk(1, "平和"), mk(2, "汎用")], "夜": [mk(3, "夜")], "予兆": [mk(4, "予兆")], "崩壊": [mk(5, "崩壊")]}


class PickScene(unittest.TestCase):
    def test_phase_and_night(self):
        self.assertEqual(bgm20.pick_scene("平時", 12), "平和")
        self.assertEqual(bgm20.pick_scene("平時", 23), "夜")
        self.assertEqual(bgm20.pick_scene("平時", 3), "夜")
        self.assertEqual(bgm20.pick_scene("予兆", 23), "予兆")
        for ph in ("崩壊", "終焉期間", "全滅"):
            self.assertEqual(bgm20.pick_scene(ph, 12), "崩壊")
        self.assertEqual(bgm20.pick_scene(None, 12), "平和")


class Player(unittest.TestCase):
    def make(self):
        p = bgm20.Bgm20(tracks(), Path("."), loader=fake_loader)
        p.started = []
        p.on_start = lambda title, t: p.started.append(t["no"])
        return p

    def run_s(self, p, s):
        return np.concatenate([p.render(SR // 2) for _ in range(int(s * 2))])

    def test_loop_in_order_and_wraps(self):
        p = self.make(); p.set_scene("平和")
        self.run_s(p, 40)
        self.assertEqual(p.started[:5], [1, 2, 1, 2, 1])

    def test_scene_change_crossfades_without_jump(self):
        p = self.make(); p.set_scene("平和"); self.run_s(p, 3)
        p.set_scene("崩壊")
        x = self.run_s(p, 4)[:, 0]
        self.assertEqual(p.started[-1], 5)
        self.assertAlmostEqual(float(x[0]) * 32768, 1000, delta=2)          # 切替直後は前の曲
        self.assertAlmostEqual(float(x[-1]) * 32768, 5000, delta=2)         # 2.5 秒後は新しい曲
        self.assertLess(float(np.abs(np.diff(x)).max()) * 32768, 5)         # 段差なし（なめらか）

    def test_each_scene_remembers_next_track(self):
        p = self.make(); p.set_scene("平和"); p.set_scene("夜"); p.set_scene("平和")
        self.assertEqual(p.started, [1, 3, 2])

    def test_unknown_scene_ignored(self):
        p = self.make(); p.set_scene("平和"); p.set_scene("なし")
        self.assertEqual(p.started, [1])


class RealMaterial(unittest.TestCase):
    @unittest.skipUnless(bgm20.available(), "素材なし")
    def test_scene_mapping_matches_tracks_json(self):
        t = bgm20.load_tracks()
        self.assertEqual([x["no"] for x in t["平和"]], list(range(1, 11)) + [21, 22, 23, 26, 28, 29, 30])   # 21〜30 はドパる BGM（MUSE_TASK:047）
        self.assertEqual([x["no"] for x in t["夜"]], [11, 12, 13, 14, 24, 27])
        self.assertEqual([x["no"] for x in t["予兆"]], [15, 16, 17, 25])
        self.assertEqual([x["no"] for x in t["崩壊"]], [18, 19, 20])


if __name__ == "__main__":
    unittest.main()
