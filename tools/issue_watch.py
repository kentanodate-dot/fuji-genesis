"""Issue #16 の新しい MUSE_TASK / GPT_TASK を見つけて、Claude Code を起動して処理させる（MUSE_TASK:028）。

  .venv/bin/python -m tools.issue_watch          # fuji-issue-watch.timer（5 分ごと・再起動しても残る）から

- 見つけ方: GitHub の API（gh api）でコメントを読むだけ。Claude の上限枠・課金は使わない。新しいタスクが無い間は Claude Code を起動しない
- 対象: リポジトリの持ち主のコメントで、本文の先頭（見出しの # を除く）が MUSE_TASK / GPT_TASK で始まるもの。CLAUDE_ で始まるものは除く
- 二重に動かさない: 処理したコメントの ID を data/issue_watch/state.json に記録（初回は今あるコメントを全部「処理済み」にする）。
  Claude Code が動いている間（fuji-claude-task-* の単位）は次を起動せず、次の回に回す
- 起動の時: Issue に CLAUDE_STATUS（受領・自動で着手）を書き、systemd-run で優先度を下げて起動（Nice 15・CPUQuota 100%（4 コアの 1 つ分）・
  メモリ 3GB・最長 3 時間）。モデルは sonnet、権限は auto（いつもの設定と同じ確認の仕組み）
- 承認が要ること（仕様変更・課金・公開・配信の切替・停止や再起動）は実行せず、Issue で確認待ちにするよう指示文に書く
- 止め方（キルスイッチ）: ~/.config/fuji-genesis/issue_watch.off を作る（見つけるのも起動もやめる）。
  動いている Claude を止める: systemctl --user stop 'fuji-claude-task-*'。仕組みごと止める: systemctl --user disable --now fuji-issue-watch.timer
"""
from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO, ISSUE, OWNER = "kentanodate-dot/fuji-genesis", 16, "kentanodate-dot"
DIR = ROOT / "data/issue_watch"
STATE = DIR / "state.json"
OFF = Path.home() / ".config/fuji-genesis/issue_watch.off"
CLAUDE = Path.home() / ".local/bin/claude"
TASK_RX = re.compile(r"^\s*(?:#+\s*)?(MUSE_TASK|GPT_TASK)\b[:：\s\-]*([^\s]*)")
PROMPT = """GitHub の {repo} Issue #{issue} に、新しい開発指示が来た（コメント {url}）。この指示を処理して。
- まず ~/services/fuji-genesis の CLAUDE.md・STATUS.md・HANDOFF.md・docs/SECURITY.md を読む。返事・報告はすべて日本語
- 確認なしで進めてよい範囲は docs/SECURITY.md の通り。承認が要ること（仕様変更・追加課金・公開・配信の切替・配信の停止や再起動・秘密の扱い・
  他のサービスの変更・取り返しのつかない削除）は実行しないで、Issue #{issue} に「CLAUDE_STATUS: 確認待ち」として何を承認してほしいかを書いて止める
- プロデューサーが「確認してから反映」と書いた見た目の変更は、試験用サーバー（8838）で作ってスクリーンショットを報告し、本番には出さない
- 区切りごとにコミットと push。終わったら Issue #{issue} に CLAUDE_STATUS（やったこと・テスト結果・残り）を書く
- ひまりの処理だけを入れ替える時は tools/himari_swap.sh を使う（配信は止めない・確認なしでよい）
- 秘密（鍵・トークン）は出力・コミット・Issue に書かない

指示の本文:
{body}
"""


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60, check=True).stdout


def comments() -> list[dict]:
    out = gh("api", f"repos/{REPO}/issues/{ISSUE}/comments?per_page=100", "--paginate")
    rows = []
    for chunk in re.split(r"(?<=\])\s*(?=\[)", out.strip()):     # --paginate はページごとの配列をつなげて返す
        if chunk:
            rows += json.loads(chunk)
    return rows


def task_of(c: dict) -> str | None:
    body = c.get("body") or ""
    if (c.get("user") or {}).get("login") != OWNER or body.lstrip().startswith("CLAUDE_"):
        return None
    m = TASK_RX.match(body)
    return f"{m.group(1)}:{m.group(2)}".rstrip(":") if m else None


def running() -> bool:
    out = subprocess.run(["systemctl", "--user", "list-units", "--plain", "--no-legend", "fuji-claude-task-*"], capture_output=True, text=True).stdout
    return any(" active " in ln or "activating" in ln for ln in out.splitlines())


def launch(c: dict, name: str) -> bool:
    DIR.mkdir(parents=True, exist_ok=True)
    unit = f"fuji-claude-task-{c['id']}"
    prompt = PROMPT.format(repo=REPO, issue=ISSUE, url=c.get("html_url", ""), body=(c.get("body") or "")[:12000])
    (DIR / f"{c['id']}.prompt.txt").write_text(prompt, encoding="utf-8")
    log = DIR / f"{c['id']}.log"
    r = subprocess.run(["systemd-run", "--user", "-q", f"--unit={unit}", f"--working-directory={ROOT}",
                        "-p", "Nice=15", "-p", "CPUQuota=100%", "-p", "MemoryMax=3G", "-p", "RuntimeMaxSec=3h",
                        "-p", f"StandardInput=file:{DIR / f'{c['id']}.prompt.txt'}", "-p", f"StandardOutput=append:{log}", "-p", f"StandardError=append:{log}",
                        str(CLAUDE), "-p", "--permission-mode", "auto", "--model", "sonnet", "--output-format", "text"],
                       capture_output=True, text=True)
    return r.returncode == 0


def main() -> str:
    if OFF.exists():
        return "止めてある（issue_watch.off）"
    DIR.mkdir(parents=True, exist_ok=True)
    st = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else None
    rows = comments()
    if st is None:                                              # 初回: 今あるコメントは処理済み（手で処理した分を二重にしない）
        st = {"done": [c["id"] for c in rows], "since": dt.datetime.now().isoformat(timespec="seconds")}
        STATE.write_text(json.dumps(st), encoding="utf-8")
        return f"初回: {len(rows)} 件を処理済みとして記録"
    done = set(st["done"])
    new = [(c, task_of(c)) for c in rows if c["id"] not in done]
    for c, name in new:
        if not name:
            done.add(c["id"])                                   # タスクでないコメントは見たことだけ記録
    todo = [(c, n) for c, n in new if n]
    msg = "新しいタスクなし"
    if todo:
        if running():
            msg = f"待ち: {len(todo)} 件（Claude Code が動いている）"
        else:
            c, name = todo[0]                                   # 1 回に 1 件ずつ（古い順）
            gh("issue", "comment", str(ISSUE), "--repo", REPO, "--body",
               f"CLAUDE_STATUS: 自動取り込み — {name} を受領し、自動で着手します（tools/issue_watch.py・{dt.datetime.now():%m/%d %H:%M}）。"
               "承認が要ることは実行せず、ここで確認待ちにします")
            ok = launch(c, name)
            done.add(c["id"])
            msg = f"起動: {name}（{'成功' if ok else '失敗'}）"
    st["done"] = sorted(done)
    STATE.write_text(json.dumps(st), encoding="utf-8")
    with open(DIR / "watch.log", "a", encoding="utf-8") as f:
        f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    return msg


if __name__ == "__main__":
    print(main())
