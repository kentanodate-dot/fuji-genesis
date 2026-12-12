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
