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
        lookup = self.api.chat_list
        self.api.chat_list = lambda *a: None                               # 一覧で確かめられない（不明）
        self.run_for(10)
        self.assertEqual(self.api.d["chat"], [])                            # 確かめられない時は書かない
        self.assertTrue(self.r.cur()["ann"]["desc"])                        # 概要欄は別に済む
        self.api.chat_list = lookup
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
        self.run_for(95)
        self.faults["transition"] = [None] + ["auth"] * 100000              # 次の枠は始まるが、前の枠を終えられない
        self.run_for(25)                                                    # 前の枠は終了期限（115 秒）を過ぎた
        old = self.r.st["slots"][0]
        self.assertEqual(old["state"], "終了（確認待ち）")
        self.assertNotIn("end_wall", old)                                   # 試した時刻を終了の時刻にしない
        self.r = self.make()                                                # 再起動をはさむ
        self.r.step()
        self.assertEqual(sum("Part01" in a and "終了期限" in a for a in self.alerts), 1)   # 期限の警告は 1 回だけ
        self.c.t = self.r.st["slots"][0]["start_wall"] + 43201              # 12 時間を過ぎてから API が戻る
        self.faults["transition"] = []
        self.r.step()
        old = self.r.st["slots"][0]
        self.assertEqual(old["duration_status"], "over")                    # 実際の超過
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
        self.api.bind(dead, "s")
        self.api.transition(dead, "live")
        self.api.transition(dead, "complete")                              # Part01 の枠はもう終わっている
        self.r.step()
        self.r.step()
        self.assertEqual(self.r.cur()["part"], 2)                           # 使わずに Part02 へ
        self.assertNotIn(dead, [s["bid"] for s in self.r.st["slots"]])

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

    # ---------- GPT_REVIEW:014-ROTATION-HIMARI ----------
    def test_first_slot_bind_failure_is_retried(self):
        self.faults["bind"] = ["timeout"]
        self.r.step()
        self.assertEqual(self.r.st["next"]["state"], "作成済み")
        self.run_for(30)                                                    # 待ち時間の後に結び付けをやり直して始まる
        self.assertEqual(self.r.cur()["part"], 1)
        self.assertEqual(len(self.api.d["broadcasts"]), 1)

    def test_live_response_lost_is_treated_as_success(self):
        self.r.step()
        self.run_for(95)
        self.faults["transition"] = ["lost"]                               # 次の枠は YouTube で始まったが応答が届かない
        self.run_for(10)
        self.assertEqual(self.r.cur()["part"], 2)
        p2 = self.r.cur()
        self.assertEqual(p2["start_wall"], self.api.d["broadcasts"][p2["bid"]]["start"])   # 実際の開始の時刻
        self.assertEqual(self.r.st["slots"][0]["state"], "終了")

    def test_crash_right_after_live_then_restart(self):
        self.r.step()
        self.run_for(90)
        nxt = self.r.st["next"]
        self.api.transition(nxt["bid"], "live")                             # 次の枠を始めた直後に止まった（保存の前）
        self.c.t += 3
        r2 = self.make()                                                    # 再起動: YouTube と照合
        self.assertEqual(r2.cur()["part"], 2)
        self.assertEqual(r2.cur()["start_wall"], self.api.d["broadcasts"][nxt["bid"]]["start"])
        self.assertEqual(r2.st["slots"][0]["state"], "終了（確認待ち）")
        self.r = r2
        self.run_for(10)
        self.assertEqual(self.r.st["slots"][0]["state"], "終了")            # 前の枠を終えた（重複の枠なし）
        self.assertEqual(len(self.api.d["broadcasts"]), 2)

    def test_old_slot_end_failure_then_restart(self):
        self.r.step()
        self.run_for(95)
        self.faults["transition"] = [None, "auth", "auth", "auth"]         # 次の枠は始まるが、前の枠を終えられない
        self.run_for(10)
        old = self.r.st["slots"][0]
        self.assertEqual(old["state"], "終了（確認待ち）")
        self.assertFalse(any("終えた" in a and "Part01" in a for a in self.alerts))   # 終わったとは言わない
        self.faults["transition"] = []
        r2 = self.make()                                                    # 再起動をはさんでも
        self.r = r2
        self.run_for(10)
        old = self.r.st["slots"][0]
        self.assertEqual(old["state"], "終了")
        self.assertEqual(old["end_wall"], self.api.d["broadcasts"][old["bid"]]["end"])   # 実際の終了の時刻
        self.assertTrue(old["final"])

    def test_hard_limit_with_auth_failure_does_not_claim_success(self):
        self.r.step()
        self.faults["insert"] = ["auth"] * 200                              # 次の枠を作れない
        self.faults["transition"] = ["auth"] * 200                          # 終わらせることもできない
        self.faults["find"] = []
        self.run_for(120)
        self.assertFalse(any("12 時間の手前で終えた" in a for a in self.alerts))
        self.assertTrue(any("12 時間を超えるおそれ" in a for a in self.alerts))
        self.faults["transition"] = []                                      # 認証が戻った
        self.run_for(5)
        p1 = self.r.st["slots"][0]
        self.assertEqual(p1["state"], "終了")
        self.assertTrue(any("終了を確かめた" in a or "12 時間の手前で終えた" in a for a in self.alerts))

    def test_final_title_and_announcements_retried_without_duplicates(self):
        self.r.step()
        self.run_for(80)                                                    # t=80（準備は 70 から・案内は 85 から）
        self.faults["chat"] = ["lost"]                                      # チャットは書けたが応答が届かない
        self.faults["update"] = ["timeout"]                                 # 概要欄の更新が失敗
        self.run_for(15)                                                    # t=95
        p1 = self.r.cur()
        self.assertTrue(any(x["kind"] == "失敗" and x["what"].startswith("desc") for x in self.r.log))   # 一度失敗して、やり直した
        self.assertTrue(p1["ann"]["chat"] and p1["ann"]["desc"])
        self.assertEqual(sum(1 for m in self.api.d["chat"] if m["bid"] == p1["bid"]), 1)   # チャットは 1 回だけ
        self.assertEqual(len(self.said), 1)                                 # ひまりの案内も 1 回
        self.faults["update"] = ["timeout"] * 3                             # 切替の時のタイトルの確定が失敗
        self.run_for(5)                                                     # t=100 で切替
        p1 = self.r.st["slots"][0]
        self.assertEqual(p1["state"], "終了")
        self.assertFalse(p1["final"])
        self.run_for(40)
        self.assertTrue(p1["final"])                                        # やり直して確定
        self.assertEqual(self.api.d["broadcasts"][p1["bid"]]["title"], p1["title"])

    def test_announce_failed_at_switch_after_end_desc_retried_chat_impossible(self):
        self.r.step()
        self.run_for(80)
        self.faults["chat_list"] = ["timeout"] * 100                       # 切替まで一覧が見られずチャットを書けない
        self.faults["update"] = ["timeout"] * 2                             # 概要欄の更新も失敗
        self.run_for(25)                                                    # t=105: 切替は済んだ
        old = self.r.st["slots"][0]
        self.assertEqual(old["state"], "終了")
        self.run_for(30)
        self.assertEqual(old["ann"]["chat"], "不能")                        # 終わった枠には書けない（不能と明示）
        self.assertTrue(old["ann"]["desc"])                                 # 概要欄は終わった後もやり直して直す
        self.assertIn(self.r.st["slots"][1]["url"], self.api.d["broadcasts"][old["bid"]]["description"])
        self.assertTrue(any("チャットの案内は、枠が終わったので書けなかった" in a for a in self.alerts))
        self.assertEqual([m for m in self.api.d["chat"] if m["bid"] == old["bid"]], [])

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
