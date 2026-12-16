"""YouTube の配信枠の自動分割のテスト（GPT_DECISION:014-YOUTUBE-ROTATION・TITLE）。時計は模擬・YouTube はモック。skip しない。
短い時間（1 枠 100 秒）で 2 回の切替・タイトルの形式と確定・期をまたぐ表示・再起動の照合（重複の枠なし）・API の障害と待ち時間・12 時間を超えない。"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from broadcast import rotation as RT
from broadcast.youtube import MockYouTube, RealYouTube


class World:
    def __init__(self, clock):
        self.clock, self.season, self.t0 = clock, 1, clock.t

    def __call__(self):
        return {"season": self.season, "year": (self.clock.t - self.t0) / RT.YEAR_S}


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


class TestRotation(unittest.TestCase):
    SLOT = dict(slot_s=100.0, hard_s=115.0, prepare_s=30.0, announce_s=15.0, backoff0=5.0, backoff_max=40.0)   # 本番の 1/430 ほどの時間

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(dir="/tmp"))
        self.c = Clock()
        self.w = World(self.c)
        self.faults = {}
        self.api = MockYouTube(self.d / "yt.json", clock=self.c, faults=self.faults)
        self.alerts, self.said = [], []
        self.r = self.make()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def make(self):
        return RT.Rotation(self.api, self.d / "rotation.json", self.w, clock=self.c, notify=self.alerts.append, announce=self.said.append,
                           run_id="test", **self.SLOT)

    def run_for(self, secs, step=5.0):
        for _ in range(int(secs / step)):
            self.c.t += step
            self.r.step()

    def test_insert_lost_restart(self):
        from broadcast.youtube import YouTubeError
        insert = self.api.insert
        def lost(*args):
            insert(*args)
            raise YouTubeError("timeout")
        self.api.insert = lost
        self.r.step()
        self.api = MockYouTube(self.d / "yt.json", clock=self.c)
        self.r = self.make()
        self.run_for(10)
        self.assertEqual(len(self.api.d["broadcasts"]), 1)
        self.assertEqual(self.r.cur()["part"], 1)

    def test_unknown_chat_lookup_does_not_post(self):
        self.r.step()
        self.run_for(80)
        lookup = self.api.has_chat
        self.api.has_chat = lambda *a: None
        self.run_for(10)
        self.assertEqual(self.api.d["chat"], [])
        self.assertTrue(self.r.cur()["desc_done"])
        self.api.has_chat = lookup
        self.run_for(5)
        self.assertEqual(len(self.api.d["chat"]), 1)

    def test_response_lost_after_write(self):
        from broadcast.youtube import YouTubeError
        self.r.step()
        self.run_for(80)
        calls = []
        def lose(name, send):
            def wrapper(*args, **kw):
                send(*args, **kw)
                if name != "update" or "description" in kw:
                    calls.append(name)
                    raise YouTubeError("timeout")
            return wrapper
        for name in ("chat", "update", "transition"):
            setattr(self.api, name, lose(name, getattr(self.api, name)))
        self.run_for(10)
        self.r = self.make()
        self.run_for(25)
        self.assertEqual(calls.count("chat"), 1)
        self.assertEqual(calls.count("update"), 1)
        self.assertEqual(calls.count("transition"), 2)
        self.assertEqual(self.r.st["slots"][0]["duration_status"], "within")

    def test_bad_duration_and_final_retry(self):
        self.r.step()
        b = self.api.get(self.r.cur()["bid"])
        b.update(status="complete", end=b["start"]-1)
        self.faults["update"] = ["timeout"]
        self.r = self.make()
        old = self.r.st["slots"][0]
        self.assertFalse(old["final"])
        self.assertEqual(old["duration_status"], "unknown")
        self.run_for(10)
        self.assertTrue(old["final"])

    def test_pending_deadline_restart_and_actual_overrun(self):
        self.r.step()
        self.faults["transition"] = [None, "timeout", "timeout"]
        self.run_for(100)
        self.assertNotIn("end_wall", self.r.st["slots"][0])
        self.c.t += 15
        self.r.step()
        self.r = self.make()
        self.r.step()
        self.assertEqual(sum("終了期限" in a for a in self.alerts), 1)
        self.c.t += 43201 - 115
        self.r.step()
        old = self.r.st["slots"][0]
        self.assertEqual(old["duration_status"], "over")
        self.assertEqual(old["end_wall"] - old["start_wall"], 43201)
        self.assertTrue(any("実測 43201" in a for a in self.alerts))

    def test_complete_unknown_end_after_late_restart(self):
        self.r.step()
        b = self.api.get(self.r.cur()["bid"])
        b["status"] = "complete"
        self.c.t += 45000
        old = self.make().st["slots"][0]
        self.assertNotIn("end_wall", old)
        self.assertEqual(old["duration_status"], "unknown")
        self.assertTrue(any("終了時刻不明" in a for a in self.alerts))
        self.assertFalse(any("12 時間以上" in a for a in self.alerts))

    def test_late_check_uses_api_end(self):
        self.r.step()
        self.c.t += 43000
        self.api.transition(self.r.cur()["bid"], "complete")
        self.c.t += 500
        old = self.make().st["slots"][0]
        self.assertEqual(old["duration_status"], "within")
        self.assertEqual(old["end_wall"] - old["start_wall"], 43000)

    def test_force_failure_is_not_success(self):
        self.r.step()
        self.faults.update(insert=["auth"] * 5, transition=["timeout"])
        self.run_for(115)
        self.assertTrue(any("終了期限" in a for a in self.alerts))
        self.assertFalse(any("手前で終えた" in a for a in self.alerts))
        self.assertNotIn("end_wall", self.r.st["slots"][0])

    def test_independent_announcement_retries_across_restart(self):
        self.r.step()
        self.run_for(80)
        self.faults.update(chat=["timeout"], update=["timeout", "timeout"])
        self.run_for(10)
        self.r = self.make()
        self.run_for(10)
        self.assertEqual(len(self.said), 1)
        self.assertEqual(len(self.api.d["chat"]), 1)
        old, new = self.r.st["slots"]
        self.assertIn(new["url"], self.api.get(old["bid"])["description"])

    def test_completed_next_never_replaces_live(self):
        self.r.step()
        self.run_for(70)
        dead = self.r.st["next"]["bid"]
        self.run_for(20)
        self.api.transition(dead, "complete")
        self.run_for(10)
        self.assertEqual(self.r.cur()["part"], 1)
        self.run_for(5)
        self.assertEqual(self.r.cur()["part"], 3)
        self.assertNotIn(dead, [s["bid"] for s in self.r.st["slots"]])

    def test_complete_tag_is_skipped(self):
        dead = self.api.insert("", "", self.r.tag(1))
        self.api.transition(dead, "complete")
        self.r.step()
        self.assertIsNone(self.r.cur())
        self.r.step()
        self.assertEqual(self.r.cur()["part"], 2)

    def test_title_format(self):
        self.assertEqual(RT.title(1, [{"season": 1, "y0": 0, "y1": 119}]), "【AI】自作世界ゲーム富士創世記 Part01｜創世0〜119年【シーズン１】")
        self.assertEqual(RT.title(12, [{"season": 1, "y0": 1190, "y1": 1205}, {"season": 2, "y0": 0, "y1": 95}]),
                         "【AI】自作世界ゲーム富士創世記 Part12｜創世1190〜1205年【シーズン１】→創世0〜95年【シーズン２】")
        self.assertEqual(RT.title(123, [{"season": 10, "y0": 5, "y1": 6}])[-8:], "【シーズン１０】")
        with self.assertRaises(RuntimeError):
            RealYouTube()                                                   # 実際の YouTube は承認まで使わない

    def test_two_switches_announce_and_final_titles(self):
        self.r.step()
        self.run_for(215)                                                   # 2 回の切替（100 秒・200 秒）
        slots = self.r.st["slots"]
        self.assertEqual([s["part"] for s in slots], [1, 2, 3])
        self.assertEqual([s["state"] for s in slots], ["終了", "終了", "配信中"])
        for s in slots[:2]:
            self.assertLess(s["end_wall"] - s["start_wall"], 12 * 3600)
            self.assertTrue(s["final"])
            b = self.api.d["broadcasts"][s["bid"]]
            self.assertEqual(b["title"], s["title"])                        # 終わった後に実際の年で確定
            self.assertIn("Part0", b["title"])
        self.assertEqual(len(self.said), 2)                                 # 振り返りの案内（ひまり）
        chats = [m["text"] for m in self.api.d["chat"]]
        self.assertTrue(all("続きはこちら" in m for m in chats) and len(chats) == 2)
        self.assertIn(slots[1]["url"], self.api.d["broadcasts"][slots[0]["bid"]]["description"])   # 概要欄に次の枠
        gaps = [b["start_wall"] - a["end_wall"] for a, b in zip(slots, slots[1:])]
        self.assertTrue(all(abs(g) < 1 for g in gaps))                     # 切れ目なく次の枠へ
        self.assertEqual(len(self.api.d["broadcasts"]), 3)                  # 余分な枠を作らない

    def test_season_boundary_in_title(self):
        self.r.step()
        self.run_for(50)
        self.w.season, self.w.t0 = 2, self.c.t                              # 枠の途中で期が替わった
        self.run_for(60)
        first = self.r.st["slots"][0]
        self.assertEqual([x["season"] for x in first["spans"]], [1, 2])
        self.assertIn("【シーズン１】→創世0〜", first["title"])
        self.assertTrue(first["title"].endswith("【シーズン２】"))

    def test_restart_reconciles_without_duplicate_slots(self):
        self.r.step()
        self.run_for(80)                                                   # 次の枠を準備した後
        self.assertIsNotNone(self.r.st["next"])
        prepared = self.r.st["next"]["bid"]
        (self.d / "rotation.json").unlink()                                # 保存を失った状態で再起動しても
        self.api = MockYouTube(self.d / "yt.json", clock=self.c, faults=self.faults)
        self.r = self.make()
        self.r.step()                                                       # 印で探して既存の枠を使う
        self.assertEqual(self.r.st["next"]["bid"] if self.r.st["next"] else self.r.cur()["bid"], self.api.find("test-P01")[0]["id"])
        self.assertEqual(len([b for b in self.api.d["broadcasts"].values() if b["tag"] == "test-P02"]), 1)
        self.assertIn(prepared, self.api.d["broadcasts"])

    def test_crash_after_switch_is_reconciled(self):
        self.r.step()
        self.run_for(105)
        self.assertEqual(self.r.cur()["part"], 2)
        r2 = self.make()                                                    # 普通の再起動: 状態どおり
        self.assertEqual(r2.cur()["part"], 2)
        r2.step()
        self.assertEqual(len(self.api.d["broadcasts"]), 2)

    def test_api_faults_backoff_notify_and_never_exceed_12h(self):
        self.r.step()
        self.faults["insert"] = ["timeout", "timeout"]                     # 次の枠の作成が 2 回時間切れ
        self.run_for(100)
        self.assertTrue(any("時間切れ" in a for a in self.alerts))
        self.assertEqual(self.r.cur()["part"], 2)                           # やり直して切り替わった
        self.faults["insert"] = ["auth"] * 50                               # 認証が切れて次の枠を作れない
        self.faults["find"] = []
        self.run_for(120)
        self.assertTrue(any("認証が切れた" in a for a in self.alerts))
        p2 = self.r.st["slots"][1]
        self.assertEqual(p2["state"], "終了")
        self.assertLess(p2["end_wall"] - p2["start_wall"], self.SLOT["hard_s"] + 5.01)   # 12 時間（模擬の 115 秒）を超えない
        self.assertTrue(any("12 時間の手前で終えた" in a for a in self.alerts))
        self.assertEqual(sum(1 for a in self.alerts if "認証が切れた" in a), 1)        # 同じ通知を繰り返さない
        waits = [x["retry_s"] for x in self.r.log if x.get("kind") == "失敗" and x.get("error") == "auth"]
        self.assertTrue(all(b >= a for a, b in zip(waits, waits[1:])))   # 待ち時間は倍々（短くならない）
        self.faults["insert"] = []
        self.run_for(700)                                                   # 認証が戻れば次の枠をやり直して始め、その後も切り替わる
        self.assertGreaterEqual(self.r.cur()["part"], 3)
        for s in self.r.st["slots"]:
            if s.get("end_wall"):
                self.assertLess(s["end_wall"] - s["start_wall"], self.SLOT["hard_s"] + 5.01)
        tags = [b["tag"] for b in self.api.d["broadcasts"].values()]
        self.assertEqual(len(tags), len(set(tags)))                         # 同じ Part の枠を二重に作らない

    def test_quota_exhausted_is_reported(self):
        self.api.quota = 120                                                # 割当量がほとんどない
        self.r.step()
        self.run_for(120)
        self.assertTrue(any("割当量" in a for a in self.alerts))
        for s in self.r.st["slots"]:
            if s.get("end_wall"):
                self.assertLess(s["end_wall"] - s["start_wall"], self.SLOT["hard_s"] + 5.01)


if __name__ == "__main__":
    unittest.main()
