"""世界歴史博物館のテスト（GPT_TASK:012-3）: 作成・差分の同期・API・リンク切れ・空データ・大量データ・検索・家系・魂。skip しない。"""
import json
import shutil
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

import numpy as np

from museum import build as MB
from museum import serve as MS
from sim.seasons import write_history, write_roster
from sim.sim import Sim
from sim import maps


class TestMuseum(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = Sim(1)
        while s.t < 8 * 3600:
            s.step()
        a = np.nonzero(s.alive[: s.n])[0][:3]
        s.survivors._judge(a, "試験")
        s.survivors.set_name(s.survivors.roster[0]["soul"], "ハナ", "運営")
        src = Path(tempfile.mkdtemp(dir="/tmp"))
        write_history(src, s)
        write_roster(src, s)
        maps.write(src, s, "start")
        maps.write(src, s, "end")
        h2 = (src / "history_S1.jsonl").read_text(encoding="utf-8").replace('"S1-', '"S2-')   # 2 期目（大量データの代わりに同じ規模）
        (src / "history_S2.jsonl").write_text(h2, encoding="utf-8")
        cls.src, cls.out = src, Path(tempfile.mkdtemp(dir="/tmp"))
        cls.idx = MB.build(src, cls.out)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), MS.make_handler(cls.out))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        cls.srv, cls.port = srv, srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        shutil.rmtree(cls.src, ignore_errors=True)                         # テストの一時ファイルは残さない
        shutil.rmtree(cls.out, ignore_errors=True)

    def get(self, path):
        return json.loads(urlopen(f"http://127.0.0.1:{self.port}{path}").read())

    def test_index_and_pages(self):
        idx = self.get("/api/index")
        self.assertEqual([m["season"] for m in idx["seasons"]], [1, 2])     # 過去の期も残る
        m = idx["seasons"][0]
        total = 0
        for k in range(m["pages"]["people"]):                                # ページ分け
            d = self.get(f"/api/s/1/people/{k}")
            self.assertLessEqual(len(d["rows"]), MB.PAGE)
            total += len(d["rows"])
        self.assertEqual(total, m["people"])

    def test_no_broken_links(self):
        rows = self.get("/api/s/1/people/0")["rows"]
        for p in rows[:20]:                                                  # 一覧の人物は全部ひらける
            d = self.get(f"/api/person/{p['id']}")
            self.assertEqual(d["id"], p["id"])
            for kid in d["children"]:
                self.assertEqual(self.get(f"/api/person/{kid}")["id"], kid)  # 家系のリンクも切れていない
        for n in self.get("/api/s/1/nations"):
            for l in n["leaders"]:
                self.assertEqual(self.get(f"/api/person/{l['id']}")["id"], l["id"])
        fam = self.get(f"/api/family/{rows[0]['id']}")
        self.assertEqual(fam["me"]["id"], rows[0]["id"])

    def test_roster_soul_links_and_search(self):
        roster = self.get("/api/s/1/roster")
        self.assertEqual(len(roster), 3)
        self.assertEqual(roster[0]["name"], "ハナ")
        soul = self.get(f"/api/soul/{roster[0]['soul']}")
        self.assertTrue(soul["lives"])                                      # 前世のリンク
        hits = self.get("/api/search?q=" + __import__("urllib.parse").parse.quote(roster[1]["default_name"][:3]))
        self.assertIsInstance(hits["hits"], list)
        name = self.get("/api/s/1/people/0")["rows"][0]["name"]
        hits = self.get("/api/search?q=" + __import__("urllib.parse").parse.quote(name))
        self.assertTrue(any(h["k"] == name for h in hits["hits"]))

    def test_truth_and_rumor_are_separate(self):
        info = self.get("/api/s/1/info")
        self.assertTrue(all(i["truth"] for i in info["facts"]))
        self.assertTrue(all(not i["truth"] for i in info["rumors"]))

    def test_incremental_rebuild_and_empty_and_bad_paths(self):
        gen0 = json.loads((self.out / "current.json").read_text(encoding="utf-8"))["gen"]
        MB.build(self.src, self.out)                                        # 変わっていなければ同じ世代（作り直さない）
        self.assertEqual(json.loads((self.out / "current.json").read_text(encoding="utf-8"))["gen"], gen0)
        empty = Path(tempfile.mkdtemp(dir="/tmp")); eo = Path(tempfile.mkdtemp(dir="/tmp"))
        self.assertEqual(MB.build(empty, eo)["seasons"], [])               # 空のデータでも止まらない
        shutil.rmtree(empty); shutil.rmtree(eo)
        for bad in ("/api/person/../../etc/passwd", "/api/s/1/../../../etc", "/api/s/9/nations", "/api/person/S1-P99999999"):
            with self.assertRaises(HTTPError):
                urlopen(f"http://127.0.0.1:{self.port}{bad}")
        self.assertEqual(urlopen(f"http://127.0.0.1:{self.port}/img/1/map_start.png").headers["Content-Type"], "image/png")



class TestMuseumGenerations(unittest.TestCase):
    def setUp(self):
        s = Sim(2)
        while s.t < 6 * 3600:
            s.step()
        a = np.nonzero(s.alive[: s.n])[0][:2]
        s.survivors._judge(a, "試験")
        self.src = Path(tempfile.mkdtemp(dir="/tmp")); self.out = Path(tempfile.mkdtemp(dir="/tmp"))
        write_history(self.src, s); write_roster(self.src, s); maps.write(self.src, s, "start")
        self.s = s

    def tearDown(self):
        shutil.rmtree(self.src, ignore_errors=True); shutil.rmtree(self.out, ignore_errors=True)

    def cur(self):
        return json.loads((self.out / "current.json").read_text(encoding="utf-8"))["gen"]

    def test_roster_change_makes_new_generation_atomically(self):
        MB.build(self.src, self.out)
        g0 = self.cur()
        rp = self.src / "end_roster_S1.json"
        r = json.loads(rp.read_text(encoding="utf-8"))
        r["roster"][0]["later_name"] = "アサヒ"                              # 後から付いた名前（歴史ファイルは変えない）
        rp.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        MB.build(self.src, self.out)
        g1 = self.cur()
        self.assertNotEqual(g0, g1)                                         # 名簿だけが変わっても新しい世代
        roster = json.loads((self.out / g1 / "S1" / "roster.json").read_text(encoding="utf-8"))
        self.assertEqual(roster[0]["later_name"], "アサヒ")
        self.assertTrue((self.out / g0).exists())                           # 古い世代は残る（2 つまで）

    def test_interrupted_build_keeps_current_and_other_world_refused(self):
        MB.build(self.src, self.out)
        g0 = self.cur()
        orig = MB.build_season
        def boom(*a, **k):
            raise RuntimeError("途中で止まった")
        MB.build_season = boom
        (self.src / "map_S1_end.json").write_text("{}", encoding="utf-8")   # 入力を変える
        try:
            with self.assertRaises(RuntimeError):
                MB.build(self.src, self.out)
        finally:
            MB.build_season = orig
        self.assertEqual(self.cur(), g0)                                    # 公開しているのは古い世代のまま
        other = Path(tempfile.mkdtemp(dir="/tmp"))
        (other / "world.json").write_text(json.dumps({"world": "別の世界"}), encoding="utf-8")
        shutil.copy(self.src / "history_S1.jsonl", other / "history_S1.jsonl")
        with self.assertRaises(MB.MuseumError):
            MB.build(other, self.out)                                       # 別の世界の出力には書かない
        shutil.rmtree(other)

    def test_souls_dedup_ordered_and_links_valid(self):
        idx = MB.build(self.src, self.out)
        self.assertEqual(idx["broken_soul_links"], [])                      # 全部のリンク先が実在
        souls = json.loads((self.out / self.cur() / "souls.json").read_text(encoding="utf-8"))
        for lives in souls.values():
            keys = [(x["season"], x["id"]) for x in lives]
            self.assertEqual(keys, sorted(set(keys)))                       # 重複なし・期の順
        nl = json.loads((self.out / self.cur() / "S1" / "nations.json").read_text(encoding="utf-8"))
        for x in nl:
            self.assertGreaterEqual(x["years"], 0)                          # 実際の存続期間


if __name__ == "__main__":
    unittest.main()
