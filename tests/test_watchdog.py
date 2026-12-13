"""録画の監視と自動復旧のテスト（GPT_REVIEW:014-LONGRUN P0）。時計と操作は模擬。skip しない。
ページの落下・描画の停止・通信の停止・正常な静止・復旧の失敗・ディスク不足・録画の停止を区別し、検知 30 秒以内・操作の順番と上限を確かめる。"""
import unittest

from tools import watchdog as WD


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Acts:
    def __init__(self):
        self.done, self.alerts = [], []

    def reload(self):
        self.done.append("reload"); return True

    def restart_chrome(self):
        self.done.append("restart_chrome"); return True

    def restart_ffmpeg(self):
        self.done.append("restart_ffmpeg"); return True

    def stop_recording(self):
        self.done.append("stop_recording"); return True

    def alert(self, msg):
        self.alerts.append(msg)


class TestWatchdog(unittest.TestCase):
    def setUp(self):
        self.c, self.a = Clock(), Acts()
        self.j = WD.Judge(clock=self.c)
        self.r = WD.Recovery(self.a, clock=self.c)
        self.drawn, self.page_seq, self.live_seq = 0, 0, 0

    def tick(self, s=5, hb=True, draw=True, page_follows=True, world_moves=True, chrome=True, ffmpeg=True, free=50.0):
        self.c.t += s
        if world_moves:
            self.live_seq += 1
        if draw:
            self.drawn += 30 * s
        if page_follows:
            self.page_seq = self.live_seq
        h = {"drawn": self.drawn, "seq": self.page_seq, "heap_mb": 2.0, "nodes": 500, "page_t": self.c.t} if hb else None
        v = self.j.observe(h, self.live_seq, chrome_alive=chrome, ffmpeg_alive=ffmpeg, free_gb=free)
        self.r.step(v)
        return v

    def run_for(self, secs, **kw):
        v = None
        for _ in range(int(secs / 5)):
            v = self.tick(**kw)
        return v

    def detect_time(self, **kw):
        t0 = self.c.t
        for _ in range(20):
            v = self.tick(**kw)
            if not v["page_ok"]:
                return self.c.t - t0, v
        return None, v

    def test_normal_moving_and_normal_static_take_no_action(self):
        self.assertEqual(self.run_for(60)["state"], "正常")
        v = self.run_for(90, world_moves=False)                      # 世界が止まっている（一時停止）が、ページは描き続けている
        self.assertEqual(v["state"], "正常な静止")
        self.assertEqual(self.a.done, [])
        self.assertEqual(self.a.alerts, [])

    def test_page_crash_detected_within_30s_then_reload_then_chrome_restart(self):
        self.run_for(30)
        dt, v = self.detect_time(hb=False)                           # ページが落ちた（心拍が来ない・エラーの画面）
        self.assertLessEqual(dt, 30)
        self.assertEqual(v["state"], "ページなし")
        self.assertEqual(self.a.done, ["reload"])                    # まず読み直し
        self.run_for(30, hb=False)
        self.assertIn("restart_chrome", self.a.done)                 # 読み直しで戻らなければ Chromium を起こし直す
        self.run_for(10)
        self.assertTrue(any(e["kind"] == "復帰" for e in self.r.events))

    def test_render_stall_and_comm_stall_are_distinguished(self):
        self.run_for(30)
        dt, v = self.detect_time(draw=False)                         # 心拍は来るが描いていない
        self.assertLessEqual(dt, 30)
        self.assertEqual(v["state"], "描画の停止")
        j2, r2, a2 = WD.Judge(clock=self.c), None, Acts()
        self.j, self.r, self.a = j2, WD.Recovery(a2, clock=self.c), a2
        self.run_for(30)
        dt, v = self.detect_time(page_follows=False)                 # 世界は進むのに、ページの seq が変わらない
        self.assertLessEqual(dt, 40)
        self.assertEqual(v["state"], "通信の停止")
        self.assertEqual(a2.done[0], "reload")

    def test_recovery_failure_is_limited_backed_off_and_notified(self):
        self.run_for(30)
        self.run_for(3600, chrome=False)                            # 起こし直しても Chromium が動かない
        n = sum(1 for x in self.a.done if x == "restart_chrome")
        self.assertLessEqual(n, WD.MAX_PER_HOUR)                     # 上限
        self.assertTrue(self.r.gave_up)
        self.assertTrue(any("自動の復旧に失敗" in m for m in self.a.alerts))   # 人に知らせる
        gaps = [b["t"] - a["t"] for a, b in zip([e for e in self.r.events if e["kind"] == "操作"][:-1],
                                                 [e for e in self.r.events if e["kind"] == "操作"][1:])]
        self.assertTrue(all(y >= x for x, y in zip(gaps, gaps[1:])))  # 待ち時間は倍々（短くならない）
        self.run_for(WD.HEALTHY_RESET_S + 10)                       # 正常が続けば自動の復旧に戻る
        self.assertFalse(self.r.gave_up)

    def test_disk_low_warns_and_critical_stops_recording(self):
        self.tick(free=4.0)
        self.assertTrue(any("5GB" in m for m in self.a.alerts))
        self.assertNotIn("stop_recording", self.a.done)
        self.tick(free=0.5)
        self.assertIn("stop_recording", self.a.done)
        self.assertEqual(sum("5GB" in m for m in self.a.alerts), 1)  # 同じ通知を繰り返さない

    def test_recorder_death_restarts_ffmpeg_only(self):
        self.run_for(20)
        self.tick(ffmpeg=False)
        self.assertEqual(self.a.done, ["restart_ffmpeg"])

    def test_parse_title(self):
        self.assertEqual(WD.parse_title("hb|120|33|2.5|640|1700000000000")["seq"], 33)
        self.assertIsNone(WD.parse_title("富士創世記"))
        self.assertIsNone(WD.parse_title("Aw, Snap!"))


if __name__ == "__main__":
    unittest.main()
