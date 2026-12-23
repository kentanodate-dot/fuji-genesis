"""PNG の書き出し（標準ライブラリの zlib だけ。観戦画面の地図用）。"""
from __future__ import annotations

import struct
import zlib

import numpy as np


def encode(rgb: np.ndarray) -> bytes:
    """(h, w, 3) か (h, w, 4) の uint8 を PNG のバイト列にする。"""
    a = np.ascontiguousarray(rgb, dtype=np.uint8)
    h, w, c = a.shape
    color = {3: 2, 4: 6}[c]
    raw = b"".join(b"\x00" + a[y].tobytes() for y in range(h))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, color, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


# 地形の色（海洋・平原・森林・山岳・河川・砂漠・雪原・沼地）
TERRAIN_RGB = np.array([[28, 74, 120], [128, 168, 92], [52, 110, 60], [130, 118, 104], [70, 130, 180],
                        [214, 196, 138], [236, 240, 244], [92, 110, 76]], np.uint8)


def terrain_png(terrain: np.ndarray, fuji) -> bytes:
    img = TERRAIN_RGB[np.clip(terrain, 0, len(TERRAIN_RGB) - 1)].copy()
    fx, fy = fuji
    img[max(0, fy - 2):fy + 3, max(0, fx - 2):fx + 3] = (250, 250, 255)    # 富士山
    return encode(img)


def owner_png(owner_nation: np.ndarray) -> bytes:
    """国の領土（国ごとの色・半透明。持ち主なしは透明）。"""
    h, w = owner_nation.shape
    img = np.zeros((h, w, 4), np.uint8)
    m = owner_nation >= 0
    k = owner_nation[m].astype(np.int64)
    img[m, 0] = (k * 97 + 60) % 200 + 40
    img[m, 1] = (k * 57 + 120) % 200 + 40
    img[m, 2] = (k * 31 + 200) % 200 + 40
    img[m, 3] = 110
    return encode(img)


def _hue_rgb(k: np.ndarray, sat: float, val: float) -> np.ndarray:
    """番号ごとにはっきり違う色（黄金角で色相を回す）。観戦画面の集落の印と同じ式（hue = id × 137.508）。"""
    h = (k.astype(np.float64) * 137.508) % 360 / 60.0
    c = val * sat
    x = c * (1 - np.abs(h % 2 - 1))
    m = val - c
    z = np.zeros_like(h)
    sect = np.floor(h).astype(int) % 6
    r = np.select([sect == 0, sect == 1, sect == 2, sect == 3, sect == 4, sect == 5], [c, x, z, z, x, c])
    g = np.select([sect == 0, sect == 1, sect == 2, sect == 3, sect == 4, sect == 5], [x, c, c, x, z, z])
    b = np.select([sect == 0, sect == 1, sect == 2, sect == 3, sect == 4, sect == 5], [z, z, x, c, c, x])
    return (np.stack([r + m, g + m, b + m], -1) * 255).astype(np.uint8)


def influence_map(land: np.ndarray, settlements: list[dict], owner_settlement: np.ndarray) -> np.ndarray:
    """勢力の範囲（集落の番号。なしは -1）: 生きている集落から、人口に応じた半径（R0 + R1×√人口）の中の陸地を、
    いちばん近い集落のものにする。集落が実際に持つ土地（owner）はその集落のまま。"""
    h, w = land.shape
    best = np.full((h, w), np.inf)
    key = np.full((h, w), -1, np.int64)
    for st in settlements:
        r = INF_R0 + INF_R1 * np.sqrt(max(1, st["pop"]))
        x0, x1 = max(0, int(st["x"] - r)), min(w, int(st["x"] + r) + 1)
        y0, y1 = max(0, int(st["y"] - r)), min(h, int(st["y"] + r) + 1)
        yy, xx = np.mgrid[y0:y1, x0:x1]
        d = np.hypot(xx - st["x"], yy - st["y"]) / r              # 半径で割る（大きい集落ほど遠くまで）
        sub = best[y0:y1, x0:x1]
        win = (d <= 1.0) & (d < sub) & land[y0:y1, x0:x1]
        sub[win] = d[win]
        key[y0:y1, x0:x1][win] = st["id"]
    own = owner_settlement.astype(np.int64)
    ids = {st["id"] for st in settlements}
    held = (own >= 0) & np.isin(own, list(ids))
    key[held] = own[held]
    return key


INF_R0, INF_R1 = 12.0, 3.5         # 勢力の半径（マス）: 人口 16 で 26 マス・100 で 47 マス


def influence_png(key: np.ndarray, nation_of: dict) -> bytes:
    """勢力分布（集落ごとの色・国に入った集落は国の色）。境界は濃く。勢力なしは透明。"""
    h, w = key.shape
    ok = key >= 0
    nat = np.vectorize(lambda k: nation_of.get(int(k), -1), otypes=[np.int64])(key) if nation_of else np.full(key.shape, -1, np.int64)
    key = np.where(ok & (nat >= 0), 100000 + nat, key)          # 国に入った集落は国の色でまとめる
    img = np.zeros((h, w, 4), np.uint8)
    nat = ok & (key >= 100000)
    img[ok, :3] = _hue_rgb(np.where(key[ok] >= 100000, key[ok] - 100000 + 7, key[ok]), 0.75, 0.95)
    img[ok, 3] = np.where(nat[ok], 165, 135)
    edge = np.zeros((h, w), bool)
    edge[:, :-1] |= key[:, :-1] != key[:, 1:]
    edge[:-1, :] |= key[:-1, :] != key[1:, :]
    edge[:, 1:] |= key[:, 1:] != key[:, :-1]
    edge[1:, :] |= key[1:, :] != key[:-1, :]
    e = edge & ok
    img[e, :3] = (img[e, :3] * 0.55).astype(np.uint8)
    img[e, 3] = 235
    return encode(img)
