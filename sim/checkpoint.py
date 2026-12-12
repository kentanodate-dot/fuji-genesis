"""保存と復元（チェックポイント）。世界の状態をまるごと 1 つのファイルに書き、読み戻して続きから動かす。

同じ乱数の状態も保存するので、復元して続けた結果は、止めずに続けた結果と一致する（テストで確かめる）。

注意（GPT_TASK:004-6）: 形式は pickle なので、読み込むと中のプログラムが動き得る。読み込むのは、
この VPS で自分が保存した信頼できるローカルのファイルだけ（リポジトリの中か ~/.local/state/fuji-genesis の下）。
公開 API・外部からのアップロード・URL からは絶対に読み込まない。破損時の復旧・バックアップ・ログの保持は運用課題（HANDOFF.md）。
"""
from __future__ import annotations

import gzip
import pickle
from pathlib import Path

VERSION = 1


def save(sim, path: str | Path):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(tmp, "wb") as f:
        pickle.dump({"version": VERSION, "sim": sim}, f, protocol=pickle.HIGHEST_PROTOCOL)
    tmp.replace(path)  # 書き終わってから置き換える（途中で止まっても古い保存が残る）


ALLOWED = (Path(__file__).resolve().parent.parent, Path.home() / ".local/state/fuji-genesis", Path("/tmp"))


def load(path: str | Path):
    p = Path(path).resolve()
    if "://" in str(path) or not any(str(p).startswith(str(r.resolve())) for r in ALLOWED):
        raise PermissionError("信頼できるローカルの保存場所以外からは読み込まない")
    with gzip.open(p, "rb") as f:
        d = pickle.load(f)
    if d.get("version") != VERSION:
        raise ValueError(f"保存の形式が違う（{d.get('version')}）")
    return d["sim"].upgrade()                              # 古い保存は足りない欄・モジュールを補う
