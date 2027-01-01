"""GPT_TASK:046-ADD 職業コマンド: 9 職のコマンド認識・衝突なし・既存生存者・死亡後の転生・条件待ちと解除・実就職・重複・互換。"""
import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np

from sim import growth as G
from sim import jobwish
from sim.jobcmd import JOBS, guide_lines, job_choice
from sim.live import Live
from sim.sim import Sim
from tools import yt_chat

NINE = {"!鍛冶": "鍛冶師", "!鍛冶師": "鍛冶師", "!錬金": "錬金術師", "!錬金術師": "錬金術師", "!魔道具": "魔道具師", "!魔道具師": "魔道具師",
        "!医師": "医師", "!医者": "医師", "!歴史": "歴史家", "!歴史家": "歴史家", "!建築": "建築家", "!建築家": "建築家",
        "!芸術": "芸術家", "!芸術家": "芸術家", "!魔物": "魔物使い", "!魔物使い": "魔物使い", "!教師": "教師", "!先生": "教師"}


class CommandTest(unittest.TestCase):
    def test_all_nine_short_and_formal(self):
        for cmd, job in NINE.items():
            for form in (cmd, "！" + cmd[1:], "  " + cmd + "  ", "！　" + cmd[1:], "! " + cmd[1:], "!参加 " + cmd[1:], "！職業　" + cmd[1:]):
                self.assertEqual(job_choice(form), job, form)
                self.assertEqual(yt_chat.job_choice(form), job, form)

    def test_existing_job_commands_kept(self):
        for t in ("！遺跡調査員", "！遺跡", "！調査員", "！職業　遺跡調査員"):
            self.assertEqual(job_choice(t), "遺跡調査員", t)
        for t in ("！鍛冶職人", "!鍛治", "!かじ"):
            self.assertEqual(job_choice(t), "鍛冶師", t)

    def test_strict_no_partial_match(self):
        for t in ("!鍛冶師になりたい", "鍛冶", "!医", "!魔", "!魔物使いたい", "!歴史の話", "!職業", "!参加", "! ", "こんにちは!鍛冶"):
            self.assertIsNone(job_choice(t), t)

    def test_no_collision_with_other_commands(self):
        for w in list(yt_chat.ROLES) + list(yt_chat.VOTE_WORDS) + list(yt_chat.CAM_WORDS):
            self.assertNotIn(w, __import__("sim.jobcmd", fromlist=["WORDS"]).WORDS, w)          # ダンジョンの職・投票・カメラの言葉と重ならない
        for cmd in NINE:                                       # 「!魔物」などがダンジョンの職と誤認されない
            self.assertIsNone(yt_chat.dungeon_role(cmd), cmd)
            self.assertIsNone(yt_chat.vote_choice(cmd))
            self.assertIsNone(yt_chat.camera_target(cmd))
        self.assertEqual(yt_chat.dungeon_role("!魔"), "魔法使い")   # 既存は変わらない
        self.assertIsNone(job_choice("!魔"))

    def test_guide_marks_unready(self):
        g = guide_lines()
        shown = [(n, j) for n, j in JOBS.items() if j.get("announce", True)]
        self.assertEqual(len(g), len(shown))                                  # 049: 配信で効果を確かめるまで案内に出さない職がある
        self.assertTrue(all("準備中" in x for x, (n, j) in zip(g, shown) if not j["impl"]))
        self.assertFalse(any("準備中" in x for x, (n, j) in zip(g, shown) if j["impl"]))


class GuideTest(unittest.TestCase):
    def test_screens_show_all_nine_commands(self):
        from broadcast.yt_meta import commands
        from himari.commentator import Himari
        c = commands()
        for cmd, job in NINE.items():
            if JOBS[job].get("announce", True):
                self.assertIn("「！" + cmd[1:] + "」", c, cmd)
            else:
                self.assertNotIn("「！" + cmd[1:] + "」", c, cmd)
        self.assertEqual(c.count("準備中"), sum(1 for j in JOBS.values() if not j["impl"]))
        line = Himari._job_wish_line({"name": "A", "job": "医師", "status": "準備中"})
        self.assertIn("準備中", line)


class LiveJobTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = Sim(1)
        while s.t < 6 * 3600:
            s.step()
        cls.base = s

    def make(self):
        d = Path(tempfile.mkdtemp(dir="/tmp"))
        self.addCleanup(shutil.rmtree, d, True)
        lv = Live(copy.deepcopy(self.base), d, speed=1e6)
        return lv, d

    def say(self, lv, d, key, name, text):
        job = job_choice(text)
        with open(d / "viewer_requests.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"author": key, "name": name, **({"job": job} if job else {})}, ensure_ascii=False) + "\n")
        lv.viewer_comments()

    def jobs_events(self, lv):
        return [e for e in lv.sim.events if e.get("type") == "職業希望"]

    def settle_home(self, s, i):
        sid = max([x["id"] for x in s.settle.list], default=-1) + 1
        s.settle.list.append({"id": sid, "name": "試験の集落", "x": 100, "y": 100, "alive": True, "nation": -1, "houses": 5, "wood": 50.0,
                              "ore": 50.0, "store": 50.0, "members": 40, "raided_t": s.t, "known": 0})
        s.settle.home[i] = sid

    def test_new_viewer_gets_job_and_no_double_birth(self):
        lv, d = self.make()
        s = lv.sim
        self.settle_home(s, 0)
        n0 = s.stats.get("viewer_births", 0)
        self.say(lv, d, "a", "アオイ", "!鍛冶")                 # 初めての人: 生まれて、同じコメントで希望
        i = s.viewer_of["a"]
        self.settle_home(s, i)
        jobwish.step(s)
        self.assertEqual(s.stats["viewer_births"], n0 + 1)
        self.say(lv, d, "a", "アオイ", "!鍛冶師")               # 生存中の再コメント: 二重出生しない・重複の通知も出ない
        self.assertEqual(s.stats["viewer_births"], n0 + 1)
        self.assertEqual(int(s.job[i]), G.J_SMITH)
        st = [e["status"] for e in self.jobs_events(lv) if e["person"] == i]
        self.assertEqual(st.count("就職完了"), 1)

    def test_alive_existing_switches_via_wish(self):
        lv, d = self.make()
        s = lv.sim
        self.say(lv, d, "b", "ミドリ", "こんにちは")
        i = s.viewer_of["b"]
        self.settle_home(s, i)
        self.say(lv, d, "b", "ミドリ", "!遺跡")
        self.assertEqual(int(s.job[i]), G.J_RUINS)
        self.say(lv, d, "b", "ミドリ", "!参加 鍛冶師")          # 転職希望: 同じ人物に紐付く
        self.assertEqual(int(s.job[i]), G.J_SMITH)
        self.assertEqual(s.viewer_of["b"], i)

    def test_wait_for_adult_and_workplace_then_hired(self):
        lv, d = self.make()
        s = lv.sim
        self.say(lv, d, "c", "ハル", "こんにちは")
        i = s.viewer_of["c"]
        before = int(s.job[i])
        s.age[i] = 1.0                                          # 子ども
        s.settle.home[i] = -1
        self.say(lv, d, "c", "ハル", "!鍛冶")
        self.assertEqual(int(s.job[i]), before)                 # 強制成人・無条件の転職はしない
        ev = [e for e in self.jobs_events(lv) if e["person"] == i][-1]
        self.assertEqual((ev["status"], ev["reason"]), ("就職待ち", "大人になるまで待つ"))
        self.say(lv, d, "c", "ハル", "!鍛冶")                    # 連投: 事件が増えない
        self.assertEqual(len([e for e in self.jobs_events(lv) if e["person"] == i]), 1)
        from sim.sim import ADULT, YEAR
        s.age[i] = float(ADULT[s.species[i]]) * YEAR + 1
        jobwish.step(s)
        self.assertEqual(int(s.job[i]), before)                 # まだ働き先がない
        self.assertEqual([e for e in self.jobs_events(lv) if e["person"] == i][-1]["reason"], "働き先の集落に住むまで待つ")
        self.settle_home(s, i)
        jobwish.step(s)
        self.assertEqual(int(s.job[i]), G.J_SMITH)
        self.assertEqual([e for e in self.jobs_events(lv) if e["person"] == i][-1]["status"], "就職完了")
        self.assertNotIn(i, s.__dict__["job_wish"])

    def test_dead_viewer_reborn_with_wish(self):
        lv, d = self.make()
        s = lv.sim
        self.say(lv, d, "e", "ユウ", "こんにちは")
        i = s.viewer_of["e"]
        s.alive[i] = False
        s.mark_dead(np.array([i]), 1)
        self.say(lv, d, "e", "ユウ", "!遺跡調査員")
        j = s.viewer_of["e"]
        self.assertNotEqual(i, j)
        self.assertEqual(int(s.job[j]), G.J_RUINS)

    def test_unimplemented_jobs_are_not_accepted(self):
        lv, d = self.make()
        s = lv.sim
        for n, (cmd, job) in enumerate((k, v) for k, v in NINE.items() if not JOBS[v]["impl"]):
            self.say(lv, d, f"u{n}", f"人{n}", cmd)
            i = s.viewer_of[f"u{n}"]
            self.assertNotIn(int(s.job[i]), (G.J_SMITH, G.J_RUINS))
            self.assertNotIn(i, s.__dict__.get("job_wish", {}))
            ev = [e for e in self.jobs_events(lv) if e["person"] == i][-1]
            self.assertEqual((ev["status"], ev["job"]), ("準備中", job))

    def test_hero_cannot_become_smith(self):
        lv, d = self.make()
        s = lv.sim
        self.say(lv, d, "h", "ヒロ", "こんにちは")
        i = s.viewer_of["h"]
        self.settle_home(s, i)
        s.legends.heroes[i] = {}
        self.say(lv, d, "h", "ヒロ", "!鍛冶")
        self.assertNotEqual(int(s.job[i]), G.J_SMITH)
        self.assertEqual([e for e in self.jobs_events(lv) if e["person"] == i][-1]["status"], "変更不可")

    def test_already_that_job_is_denied_once(self):
        lv, d = self.make()
        s = lv.sim
        self.say(lv, d, "k", "ケン", "こんにちは")
        i = s.viewer_of["k"]
        self.settle_home(s, i)
        self.say(lv, d, "k", "ケン", "!鍛冶")
        self.say(lv, d, "k", "ケン", "!鍛冶")
        self.say(lv, d, "k", "ケン", "!鍛冶")
        st = [e["status"] for e in self.jobs_events(lv) if e["person"] == i]
        self.assertEqual(st, ["就職完了", "変更不可"])


if __name__ == "__main__":
    unittest.main()
