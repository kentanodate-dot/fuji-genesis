"""管理画面のテスト（GPT_TASK:013-3）: 認証・権限・CSRF・確認・監査・公開 API との分離・本体への操作（ファイル経由）。skip しない。"""
import json
import shutil
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from admin import auth as AA
from admin.serve import Admin, make_handler
from sim.live import Live
from sim.sim import Sim


class Client:
    def __init__(self, port):
        self.base = f"http://127.0.0.1:{port}"
        self.cookie = ""
        self.csrf = ""

    def call(self, path, body=None, headers=None, csrf=True):
        h = {"Cookie": self.cookie, **(headers or {})}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
            if csrf and self.csrf:
                h["X-CSRF"] = self.csrf
        try:
            r = urlopen(Request(self.base + path, data=data, headers=h))
        except HTTPError as e:
            with e:
                return e.code, json.loads(e.read() or b"{}")
        ck = r.headers.get("Set-Cookie")
        if ck:
            self.cookie = ck.split(";", 1)[0]
        return r.status, json.loads(r.read())

    def login(self, token):
        code, d = self.call("/api/login", {"token": token})
        if code == 200:
            self.csrf = d["csrf"]
        return code, d

    def do(self, action, args=None):
        code, d = self.call("/api/action", {"action": action, "args": args or {}})
        if code != 200:
            return code, d
        return self.call("/api/confirm", {"confirm": d["confirm"]})


class TestAdmin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sim = Sim(1)
        for _ in range(3):
            cls.sim.step()

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(dir="/tmp"))
        self.live_dir = self.d / "live" / "seed1"
        self.lv = Live(self.sim, self.live_dir)
        self.lv.checkpoint()
        self.state = self.d / "admin"
        self.tok = {r: AA.add_token(self.state, r, f"{r}-さん") for r in ("viewer", "operator", "producer")}
        self.adm = Admin(self.live_dir, self.state)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.adm))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.port = self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        shutil.rmtree(self.d, ignore_errors=True)

    def client(self, role=None):
        c = Client(self.port)
        if role:
            self.assertEqual(c.login(self.tok[role])[0], 200)
        return c

    def test_tokens_hashed_and_private(self):
        p = self.state / "admin_tokens.json"
        self.assertEqual(p.stat().st_mode & 0o777, 0o600)
        txt = p.read_text(encoding="utf-8")
        for t in self.tok.values():
            self.assertNotIn(t, txt)                                        # 平文の鍵はファイルに残らない

    def test_login_required_and_rate_limited(self):
        c = self.client()
        self.assertEqual(c.call("/api/status")[0], 401)
        for _ in range(AA.FAIL_MAX):
            self.assertEqual(c.login("ちがう鍵")[0], 401)
        self.assertEqual(c.login(self.tok["producer"])[0], 429)            # 総当たりは止める（正しい鍵でも待たせる）
        audit = (self.state / "admin_audit.jsonl").read_text(encoding="utf-8")
        self.assertIn("ログイン失敗", audit)
        for t in self.tok.values():
            self.assertNotIn(t, audit)                                      # 監査に鍵は書かない

    def test_csrf_origin_and_roles(self):
        op = self.client("operator")
        self.assertEqual(op.call("/api/action", {"action": "pause"}, csrf=False)[0], 403)            # CSRF の値がない
        self.assertEqual(op.call("/api/action", {"action": "pause"}, headers={"X-CSRF": "x" * 32}, csrf=False)[0], 403)
        self.assertEqual(op.call("/api/action", {"action": "pause"}, headers={"Origin": "http://evil.example"})[0], 403)
        vw = self.client("viewer")
        self.assertEqual(vw.call("/api/status")[0], 200)                    # 見るだけはできる
        self.assertEqual(vw.do("pause")[0], 403)                            # 操作はできない
        self.assertEqual(vw.call("/api/audit")[0], 403)
        self.assertEqual(op.do("rm -rf /")[0], 400)                         # 任意の操作・コマンドはない
        self.assertEqual(op.do("approve_next", {"id": "x"})[0], 403)       # 承認はプロデューサーだけ

    def test_confirm_is_single_use_and_bound_to_session(self):
        op, op2 = self.client("operator"), self.client("operator")
        code, d = op.call("/api/action", {"action": "pause"})
        self.assertEqual(code, 200)
        self.assertFalse((self.live_dir / "control.json").exists())         # 確認するまでは何も変わらない
        self.assertEqual(op2.call("/api/confirm", {"confirm": d["confirm"]})[0], 400)   # 別のセッションでは使えない
        self.assertEqual(op.call("/api/confirm", {"confirm": d["confirm"]})[0], 400)    # 一度失敗した ID も無効（使い捨て）
        code, d = op.call("/api/action", {"action": "pause"})
        self.assertEqual(op.call("/api/confirm", {"confirm": d["confirm"]})[0], 200)
        self.assertEqual(op.call("/api/confirm", {"confirm": d["confirm"]})[0], 400)    # 二度は使えない

    def test_pause_resume_save_backup_reach_live(self):
        op = self.client("operator")
        self.assertEqual(op.do("pause")[0], 200)
        self.assertTrue(self.lv.paused())                                   # 本体は止まる
        self.assertEqual(op.do("resume")[0], 200)
        self.assertFalse(self.lv.paused())
        op.do("save")
        op.do("backup")
        self.lv.paused()                                                    # 本体が依頼を読む
        done = json.loads((self.live_dir / "control_done.json").read_text(encoding="utf-8"))
        self.assertEqual((done["save"], done["backup"]), (1, 1))
        self.assertTrue((self.live_dir / "backups" / done["backup_file"]).exists())
        n = len(list((self.live_dir / "backups").glob("*.pkl.gz")))
        self.lv.paused()                                                    # 同じ依頼は繰り返さない
        self.assertEqual(len(list((self.live_dir / "backups").glob("*.pkl.gz"))), n)
        st = op.call("/api/status")[1]
        self.assertEqual(st["control"]["backup_done"], 1)
        self.assertIn("world", st)
        self.assertIn("disk_free_gb", st["system"])

    def test_restart_is_mock_and_audited(self):
        op = self.client("operator")
        code, d = op.do("restart_stream")
        self.assertEqual(d["result"]["mode"], "モック")
        rows = [json.loads(x) for x in (self.state / "restart_requests.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(rows[-1]["what"], "restart_stream")
        audit = [r["what"] for r in self.adm.auth.recent_audit()]
        self.assertIn("操作の依頼", audit)
        self.assertIn("操作の実行", audit)

    def test_next_season_approval_flow_and_rules_locked(self):
        op, pr = self.client("operator"), self.client("producer")
        self.assertEqual(op.do("propose_next", {"settings": {"birth_rate": 0.1}})[0], 400)   # 規則は変えられない
        self.assertEqual(op.do("propose_next", {"settings": {"title": "x" * 31}})[0], 400)
        code, d = op.do("propose_next", {"settings": {"title": "黎明の期"}})
        self.assertEqual(code, 200)
        pid = d["result"]["id"]
        self.lv.season_settings(2)
        self.assertFalse((self.live_dir / "season_settings_S2.json").exists())   # 承認前は使われない
        self.assertEqual(pr.do("approve_next", {"id": pid})[0], 200)
        self.lv.season_settings(2)                                           # 次の期の始まり
        st = json.loads((self.live_dir / "season_settings_S2.json").read_text(encoding="utf-8"))
        self.assertEqual(st["settings"], {"title": "黎明の期"})
        self.assertEqual(json.loads((self.live_dir / "next_season.json").read_text(encoding="utf-8"))["status"], "適用済")

    def test_public_servers_have_no_admin_api_and_loopback_only(self):
        from museum import serve as MS
        from viewer import serve as VS
        for h in (VS.make_handler(self.live_dir), MS.make_handler(self.d)):
            self.assertFalse(hasattr(h, "do_POST"))                        # 公開の画面は読むだけ（操作の口がない）
        import sys
        from admin import serve as AS
        argv = sys.argv
        sys.argv = ["admin.serve", "--host", "0.0.0.0", "--live", str(self.live_dir), "--state", str(self.state)]
        try:
            with self.assertRaises(SystemExit):
                AS.main()
        finally:
            sys.argv = argv


if __name__ == "__main__":
    unittest.main()
