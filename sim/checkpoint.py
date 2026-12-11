"""保存と復元（チェックポイント）。世界の状態をまるごと 1 つのファイルに書き、読み戻して続きから動かす。

同じ乱数の状態も保存するので、復元して続けた結果は、止めずに続けた結果と一致する（テストで確かめる）。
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


def load(path: str | Path):
    with gzip.open(path, "rb") as f:
        d = pickle.load(f)
    if d.get("version") != VERSION:
        raise ValueError(f"保存の形式が違う（{d.get('version')}）")
    return d["sim"]
