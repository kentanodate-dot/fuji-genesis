"""管理画面の認証・権限・確認・監査（GPT_TASK:013-3）。

- 鍵（トークン）は SHA-256 の値だけを admin_tokens.json（権限 600）に置く。平文は発行した時に 1 回だけ表示する
- 権限: viewer（見るだけ）< operator（保存・控え・一時停止・再開・再起動のモック・次期設定の提案）< producer（次期設定の承認・却下）
- ログインの失敗は 5 分に 5 回まで（超えたら 429）。セッションは HttpOnly・SameSite=Strict の cookie と CSRF の値
- 変更する操作は「依頼 → 確認」の 2 段階（確認の ID はセッションに結びつき 120 秒・1 回だけ）
- 監査記録 admin_audit.jsonl は追記だけ・fsync（鍵の平文や cookie は書かない）
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

ROLES = {"viewer": 1, "operator": 2, "producer": 3}
SESSION_S = 12 * 3600
CONFIRM_S = 120
FAIL_WINDOW_S = 300
FAIL_MAX = 5


def _h(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def add_token(state: Path, role: str, name: str) -> str:
    """新しい鍵を発行する（平文は戻り値だけ。ファイルには SHA-256 だけ）。"""
    if role not in ROLES:
        raise ValueError(f"権限は {sorted(ROLES)} のどれか")
    state.mkdir(parents=True, exist_ok=True)
    p = state / "admin_tokens.json"
    rows = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    tok = secrets.token_urlsafe(32)
    rows.append({"id": name, "role": role, "sha256": _h(tok)})
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    os.replace(tmp, p)
    os.chmod(p, 0o600)
    return tok


class Auth:
    def __init__(self, state: Path, clock=time.time):
        self.state = state
        self.clock = clock
        self.sessions: dict[str, dict] = {}
        self.fails: dict[str, list[float]] = {}
        self.confirms: dict[str, dict] = {}
        self.lock = threading.Lock()

    # ---------- 監査 ----------
    def audit(self, who: str, what: str, **kw):
        row = {"t": round(self.clock(), 1), "who": who, "what": what, **kw}
        with self.lock, open(self.state / "admin_audit.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def recent_audit(self, n: int = 50) -> list[dict]:
        p = self.state / "admin_audit.jsonl"
        if not p.exists():
            return []
        rows = []
        for ln in p.read_text(encoding="utf-8").splitlines()[-n:]:
            try:
                rows.append(json.loads(ln))
            except json.JSONDecodeError:
                continue
        return rows[::-1]

    # ---------- ログイン ----------
    def _tokens(self) -> list[dict]:
        p = self.state / "admin_tokens.json"
        try:
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
        except (json.JSONDecodeError, OSError):
            return []

    def limited(self, ip: str) -> bool:
        now = self.clock()
        with self.lock:
            xs = [t for t in self.fails.get(ip, []) if now - t < FAIL_WINDOW_S]
            self.fails[ip] = xs
            return len(xs) >= FAIL_MAX

    def login(self, token: str, ip: str) -> dict | None:
        """正しい鍵ならセッションを作る。間違いは数える（総当たりを止める）。比較は一定時間。"""
        if self.limited(ip):
            self.audit("?", "ログイン拒否（回数制限）", ip=ip)
            return None
        h = _h(token or "")
        hit = next((r for r in self._tokens() if hmac.compare_digest(r["sha256"], h)), None)
        if not hit:
            with self.lock:
                self.fails.setdefault(ip, []).append(self.clock())
            self.audit("?", "ログイン失敗", ip=ip)
            return None
        sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        s = {"sid": sid, "csrf": csrf, "who": hit["id"], "role": hit["role"], "exp": self.clock() + SESSION_S}
        with self.lock:
            self.sessions[sid] = s
        self.audit(hit["id"], "ログイン", ip=ip, role=hit["role"])
        return s

    def session(self, sid: str | None) -> dict | None:
        if not sid:
            return None
        with self.lock:
            s = self.sessions.get(sid)
            if s and s["exp"] < self.clock():
                self.sessions.pop(sid, None)
                return None
            return s

    def logout(self, sid: str):
        with self.lock:
            s = self.sessions.pop(sid, None)
        if s:
            self.audit(s["who"], "ログアウト")

    @staticmethod
    def allowed(s: dict, need: str) -> bool:
        return ROLES.get(s["role"], 0) >= ROLES[need]

    @staticmethod
    def csrf_ok(s: dict, given: str | None) -> bool:
        return bool(given) and hmac.compare_digest(s["csrf"], given)

    # ---------- 2 段階の確認 ----------
    def ask(self, s: dict, action: str, args: dict, summary: str) -> str:
        cid = secrets.token_urlsafe(16)
        with self.lock:
            self.confirms[cid] = {"sid": s["sid"], "action": action, "args": args, "exp": self.clock() + CONFIRM_S}
        self.audit(s["who"], "操作の依頼", action=action, args=args, summary=summary)
        return cid

    def take(self, s: dict, cid: str) -> dict | None:
        """確認の ID を 1 回だけ使う（別のセッション・期限切れは無効）。"""
        with self.lock:
            c = self.confirms.pop(cid or "", None)
        if not c or c["sid"] != s["sid"] or c["exp"] < self.clock():
            self.audit(s["who"], "確認の拒否（無効・期限切れ・別のセッション）")
            return None
        return c
