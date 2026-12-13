"""運営者専用の管理画面（GPT_TASK:013-3。SPEC「運営者専用管理画面」）。127.0.0.1 だけ・公開 Web とは別のポートと別のプロセス。

  .venv/bin/python -m admin.serve --live data/live/seed1 --himari data/himari --state data/admin --port 8850
  .venv/bin/python -m admin.serve --state data/admin --add-token producer --name のだて   … 鍵の発行（平文は 1 回だけ表示）

できること（どれもファイル経由。任意のコマンドは実行しない・歴史は変えない・実際の VPS 操作はしない）:
- 見る（viewer 以上）: CPU・メモリ・ディスク・新しさ・費用・エラー・期の進み・世界の統計・一時停止の状態・次期設定
- 操作（operator 以上・2 段階の確認・監査）: 手動保存・手動バックアップ・一時停止・再開（control.json）、
  実況・配信の再起動（モック: 依頼を記録するだけ）、次期設定の提案
- 承認（producer）: 次期設定の承認・却下（表示用の title・note だけ。出生率などの規則は変えられない）
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import secrets
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from admin import status as ST
from admin.auth import Auth, add_token

HERE = Path(__file__).resolve().parent
MAX_BODY = 4096
NEXT_KEYS = {"title": 30, "note": 200}
ACTIONS = {  # 名前 → (必要な権限, 説明)
    "save": ("operator", "今の世界を手動で保存する"),
    "backup": ("operator", "今の保存を backups/ に手動で控える"),
    "pause": ("operator", "本体を一時停止する（ゲームの時間も止まる。止める前に保存）"),
    "resume": ("operator", "本体を再開する"),
    "restart_commentary": ("operator", "実況の再起動（モック: 依頼を記録するだけ。実際には何も止めない）"),
    "restart_stream": ("operator", "配信の再起動（モック: 依頼を記録するだけ。配信の切替はしない）"),
    "propose_next": ("operator", "次期設定を提案する（承認されるまで使われない）"),
    "approve_next": ("producer", "次期設定を承認する（次の期の始まりに記録される）"),
    "reject_next": ("producer", "次期設定を却下する"),
}


class AdminError(ValueError):
    pass


def _atomic_json(p: Path, obj):
    tmp = p.with_suffix(p.suffix + f".{secrets.token_hex(4)}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def _read(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, json.JSONDecodeError):
        return {}


class Admin:
    def __init__(self, live: Path, state: Path, himari: Path | None = None, logs: list[Path] | None = None, tests: Path | None = None, clock=time.time,
                 alerts: Path | None = None):
        self.live, self.state, self.himari, self.alerts = live, state, himari, alerts
        self.logs, self.tests = logs or [], tests
        state.mkdir(parents=True, exist_ok=True)
        self.auth = Auth(state, clock)
        self.lock = threading.Lock()
        self.clock = clock

    # ---------- 検査 ----------
    @staticmethod
    def check_next(settings) -> dict:
        if not isinstance(settings, dict) or not settings:
            raise AdminError("設定がない")
        bad = sorted(set(settings) - set(NEXT_KEYS))
        if bad:
            raise AdminError(f"管理画面では変えられない項目: {bad}（規則の変更はプロデューサーの仕様判断が必要）")
        for k, v in settings.items():
            if not isinstance(v, str) or not v.strip() or len(v) > NEXT_KEYS[k]:
                raise AdminError(f"{k} は 1〜{NEXT_KEYS[k]} 文字の文字列")
        return {k: v.strip() for k, v in settings.items()}

    def validate(self, s: dict, action: str, args: dict) -> tuple[dict, str]:
        if action not in ACTIONS:
            raise AdminError("その操作はない")
        need, desc = ACTIONS[action]
        if not self.auth.allowed(s, need):
            raise PermissionError(f"権限が足りない（{need} 以上）")
        if action == "propose_next":
            st = self.check_next(args.get("settings"))
            return {"settings": st}, f"{desc}: {st}"
        if action in ("approve_next", "reject_next"):
            cur = _read(self.live / "next_season.json")
            if cur.get("status") != "提案中" or cur.get("id") != args.get("id"):
                raise AdminError("承認待ちの提案がない（または ID が違う）")
            return {"id": cur["id"]}, f"{desc}: {cur['settings']}"
        return {}, desc

    # ---------- 実行（確認の後） ----------
    def _control(self, **kw) -> dict:
        p = self.live / "control.json"
        with self.lock:
            c = _read(p)
            for k, v in kw.items():
                c[k] = (c.get(k, 0) + 1) if v == "+1" else v
            _atomic_json(p, c)
        return c

    def execute(self, s: dict, action: str, args: dict) -> dict:
        if action == "save":
            return {"save": self._control(save="+1")["save"], "note": "本体が次の確認で保存する（結果は状態の control に出る）"}
        if action == "backup":
            return {"backup": self._control(backup="+1")["backup"], "note": "本体が保存して backups/ に控える"}
        if action == "pause":
            self._control(pause=True)
            return {"paused": True}
        if action == "resume":
            self._control(pause=False)
            return {"paused": False}
        if action in ("restart_commentary", "restart_stream"):
            with open(self.state / "restart_requests.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"t": round(self.clock(), 1), "who": s["who"], "what": action, "mode": "モック"}, ensure_ascii=False) + "\n")
            return {"mode": "モック", "note": "依頼を記録した（実際の再起動・配信の切替はしない）"}
        p = self.live / "next_season.json"
        with self.lock:
            cur = _read(p)
            if action == "propose_next":
                if cur.get("status") == "提案中":
                    raise AdminError("承認待ちの提案がすでにある")
                new = {"id": f"N{int(self.clock())}-{secrets.token_hex(3)}", "status": "提案中", "settings": args["settings"],
                       "by": s["who"], "t": round(self.clock(), 1)}
            else:
                if cur.get("status") != "提案中" or cur.get("id") != args["id"]:
                    raise AdminError("承認待ちの提案がない")
                new = {**cur, "status": "承認済" if action == "approve_next" else "却下", "decided_by": s["who"], "decided_t": round(self.clock(), 1)}
            _atomic_json(p, new)
        return new

    def status(self) -> dict:
        d = ST.collect(self.live, self.himari, self.logs, self.tests, self.alerts)
        d["next_season"] = _read(self.live / "next_season.json") or None
        return d


def make_handler(adm: Admin):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            return

        def _send(self, code, obj=None, body=None, ctype="application/json; charset=utf-8", cookie=None):
            b = body if body is not None else json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def _sess(self):
            c = SimpleCookie(self.headers.get("Cookie", ""))
            return adm.auth.session(c["fg_admin"].value if "fg_admin" in c else None)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                return self._send(200, body=(HERE / "index.html").read_bytes(), ctype="text/html; charset=utf-8")
            if path == "/admin.js":
                return self._send(200, body=(HERE / "admin.js").read_bytes(), ctype="text/javascript; charset=utf-8")
            s = self._sess()
            if not s:
                return self._send(401, {"error": "ログインが必要"})
            if path == "/api/me":
                return self._send(200, {"who": s["who"], "role": s["role"], "csrf": s["csrf"]})
            if path == "/api/status":
                return self._send(200, adm.status())
            if path == "/api/audit":
                if not adm.auth.allowed(s, "operator"):
                    return self._send(403, {"error": "権限が足りない"})
                return self._send(200, adm.auth.recent_audit())
            return self._send(404, {"error": "見つからない"})

        def _body(self) -> dict:
            if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                raise AdminError("JSON で送る")
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise AdminError("大きすぎる")
            d = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(d, dict):
                raise AdminError("形が違う")
            return d

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            origin = self.headers.get("Origin")
            if origin and origin != f"http://{self.headers.get('Host')}":
                return self._send(403, {"error": "別のサイトからの送信は受け付けない"})
            try:
                d = self._body()
            except (AdminError, ValueError) as e:
                return self._send(400, {"error": str(e)})
            ip = self.client_address[0]
            if path == "/api/login":
                if adm.auth.limited(ip):
                    adm.auth.audit("?", "ログイン拒否（回数制限）", ip=ip)
                    return self._send(429, {"error": "失敗が多すぎる。しばらく待つ"})
                s = adm.auth.login(str(d.get("token", "")), ip)
                if not s:
                    return self._send(401, {"error": "鍵が違う"})
                ck = f"fg_admin={s['sid']}; HttpOnly; SameSite=Strict; Path=/; Max-Age={12 * 3600}"
                return self._send(200, {"who": s["who"], "role": s["role"], "csrf": s["csrf"]}, cookie=ck)
            s = self._sess()
            if not s:
                return self._send(401, {"error": "ログインが必要"})
            if not adm.auth.csrf_ok(s, self.headers.get("X-CSRF")):
                adm.auth.audit(s["who"], "CSRF の拒否", path=path)
                return self._send(403, {"error": "CSRF の値が違う"})
            if path == "/api/logout":
                adm.auth.logout(s["sid"])
                return self._send(200, {"ok": True}, cookie="fg_admin=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0")
            try:
                if path == "/api/action":
                    act = str(d.get("action", ""))
                    args, summary = adm.validate(s, act, d.get("args") or {})
                    cid = adm.auth.ask(s, act, args, summary)
                    return self._send(200, {"confirm": cid, "summary": summary, "expires_s": 120})
                if path == "/api/confirm":
                    c = adm.auth.take(s, str(d.get("confirm", "")))
                    if not c:
                        return self._send(400, {"error": "確認が無効（期限切れ・使用済み・別のセッション）"})
                    adm.validate(s, c["action"], c["args"])            # 確認までの間に状態が変わっていないか
                    res = adm.execute(s, c["action"], c["args"])
                    adm.auth.audit(s["who"], "操作の実行", action=c["action"], args=c["args"], result=res)
                    return self._send(200, {"ok": True, "action": c["action"], "result": res})
            except PermissionError as e:
                adm.auth.audit(s["who"], "権限の拒否", path=path, error=str(e))
                return self._send(403, {"error": str(e)})
            except AdminError as e:
                return self._send(400, {"error": str(e)})
            return self._send(404, {"error": "見つからない"})

    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", default="data/live/seed1")
    ap.add_argument("--himari", default=None)
    ap.add_argument("--state", default="data/admin")
    ap.add_argument("--log", action="append", default=[])
    ap.add_argument("--tests", default=None)
    ap.add_argument("--alerts", default=None, help="録画の監視の通知（alerts.jsonl）")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8850)
    ap.add_argument("--add-token", choices=["viewer", "operator", "producer"])
    ap.add_argument("--name", default="admin")
    a = ap.parse_args()
    if a.add_token:
        print(add_token(Path(a.state), a.add_token, a.name))
        return
    if not ipaddress.ip_address(a.host).is_loopback:
        raise SystemExit("管理画面は 127.0.0.1 だけで動かす（外から見るときは SSH のトンネルなどで）")
    adm = Admin(Path(a.live).resolve(), Path(a.state).resolve(), Path(a.himari).resolve() if a.himari else None,
                [Path(x) for x in a.log], Path(a.tests) if a.tests else None, alerts=Path(a.alerts) if a.alerts else None)
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(adm))
    print(f"http://{a.host}:{a.port}/")
    srv.serve_forever()


if __name__ == "__main__":
    main()
