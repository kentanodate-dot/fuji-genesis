"""喋りパターン動画（MUSE_TASK:020）の白背景を透明にした WebM（VP9 アルファつき）を作る。

  python tools/talk_alpha.py <入力.mp4> <出力.webm> [高さ]
  python tools/talk_alpha.py --v2 <入力.mp4> <出力.webm>     （030: 髪のまわりの白いふちを減らす版・半分の大きさ）

- 白をすべて抜くと白い服や肌も抜けるので、「画面の縁とつながっている、ほぼ白の画素」だけを背景とみなす（縁からの塗りつぶし）
- 境界は 1px ぼかして、地図の上でギザギザにならないようにする
- 再生を軽くするため、指定の高さ（既定 360）に縮める
"""
from __future__ import annotations

import subprocess
import sys

import numpy as np

TH = 236            # これ以上（R・G・B すべて）を「ほぼ白」とみなす


def neutral_white_blobs(rgb: np.ndarray) -> np.ndarray:
    """赤みのない真っ白（背景の色）が 5x5 の中に 18 画素以上まとまっている所。服・肌・白目は少し赤みがあるので入らない。"""
    f = rgb.astype(np.int16)
    nw = ((f >= 240).all(axis=2) & ((f.max(axis=2) - f.min(axis=2)) <= 8)).astype(np.int16)
    cnt = np.zeros_like(nw)
    p = np.pad(nw, 2)
    for dy in range(5):
        for dx in range(5):
            cnt += p[dy:dy + nw.shape[0], dx:dx + nw.shape[1]]
    return (nw > 0) & (cnt >= 18)


def bg_mask(rgb: np.ndarray) -> np.ndarray:
    white = (rgb >= TH).all(axis=2)
    m = np.zeros_like(white)
    m[0, :], m[-1, :], m[:, 0], m[:, -1] = white[0, :], white[-1, :], white[:, 0], white[:, -1]
    while True:                                         # 縁から、白の中だけを広げる（4 近傍）
        g = m.copy()
        g[1:, :] |= m[:-1, :]; g[:-1, :] |= m[1:, :]; g[:, 1:] |= m[:, :-1]; g[:, :-1] |= m[:, 1:]
        g &= white
        if (g == m).all():
            return m | neutral_white_blobs(rgb)               # 髪と首の間などに閉じこめられた背景も
        m = g


def main(src: str, dst: str, h: int = 360):
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate", "-of", "csv=p=0", src],
                           capture_output=True, text=True).stdout.strip().split(",")
    W0, H0, fps = int(probe[0]), int(probe[1]), probe[2]
    w = int(round(W0 * h / H0 / 2) * 2)
    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-i", src, "-vf", f"scale={w}:{h}:flags=lanczos", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}", "-r", fps, "-i", "-",
                            "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "34", "-deadline", "good", "-row-mt", "1", "-auto-alt-ref", "0", dst],
                           stdin=subprocess.PIPE)
    n = 0
    while True:
        buf = dec.stdout.read(w * h * 3)
        if len(buf) < w * h * 3:
            break
        rgb = np.frombuffer(buf, np.uint8).reshape(h, w, 3)
        bg = bg_mask(rgb)
        band = bg.copy()                                       # 背景から 2px 以内のふち
        for _ in range(2):
            g = band.copy(); g[1:, :] |= band[:-1, :]; g[:-1, :] |= band[1:, :]; g[:, 1:] |= band[:, :-1]; g[:, :-1] |= band[:, 1:]; band = g
        edge = band & ~bg
        f = rgb.astype(np.float32)
        wmin = f.min(axis=2)
        al = np.ones(wmin.shape, np.float32)
        al[edge] = np.clip((255.0 - wmin[edge]) / (255.0 - 170.0), 0.0, 1.0)   # ふちの白っぽい画素は半透明に（白の背景が混ざった分）
        al[bg] = 0.0
        safe = np.maximum(al, 1e-3)[..., None]
        col = np.where(edge[..., None], np.clip((f - (1.0 - al[..., None]) * 255.0) / safe, 0, 255), f)   # 白の混ざりを取り除いた色
        out = np.dstack([col.astype(np.uint8), (al * 255).astype(np.uint8)])
        enc.stdin.write(out.tobytes())
        n += 1
    enc.stdin.close()
    enc.wait(); dec.wait()
    print(dst, n, "フレーム", f"{w}x{h}")


# ---- 030（12/28）: 髪のまわりの白いふちを減らす版。--v2 で使う（元の版はそのまま残す）
def _shift_max(m: np.ndarray, r: int) -> np.ndarray:
    out = m.copy()
    p = np.pad(m, r, constant_values=False)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out |= p[r + dy:r + dy + m.shape[0], r + dx:r + dx + m.shape[1]]
    return out


def _shift_min(v: np.ndarray, r: int) -> np.ndarray:
    out = v.copy()
    p = np.pad(v, r, constant_values=255)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out = np.minimum(out, p[r + dy:r + dy + v.shape[0], r + dx:r + dx + v.shape[1]])
    return out


def alpha_v2(rgb: np.ndarray) -> np.ndarray:
    """RGBA を返す。① 縁からの白＋② 髪にかこまれたすき間の白（髪の色の 5px 以内・画面の上 7 割だけ。レースと歯は残す）を背景に。
    ふち（背景から 3px）は、近くの体の色（7x7 のいちばん濃い所）との混ざり具合から透明度を求め、白の混ざりを取り除く。"""
    f = rgb.astype(np.int16)
    mn, mx = f.min(axis=2), f.max(axis=2)
    bg = bg_mask(rgb)
    hair = ((mx - mn) >= 35) & (mn < 140) & (f[..., 0] > f[..., 1]) & (f[..., 1] > f[..., 2])
    skin = (f[..., 0] > f[..., 1]) & (f[..., 1] > f[..., 2]) & (mn >= 150) & ((mx - mn) >= 18) & ((mx - mn) <= 90)
    yellow = (f[..., 0] > 190) & (f[..., 1] > 150) & (f[..., 2] < 130)
    keep = _shift_max(skin, 8) | _shift_max(yellow, 10)            # 歯・目の光（肌の近く）と白い花（黄色の近く）は残す
    gap = (mn >= 228) & ((mx - mn) <= 16) & _shift_max(hair, 5) & ~keep
    gap[int(gap.shape[0] * 0.7):, :] = False
    bg |= gap
    band = _shift_max(bg, 3) & ~bg
    inner = np.where(bg | band, 255, mn).astype(np.int16)
    fgm = _shift_min(inner, 3).astype(np.float32)               # 近くの体の色（いちばん濃い所の明るさ）
    al = np.ones(mn.shape, np.float32)
    al[band] = np.clip((255.0 - mn[band]) / np.maximum(255.0 - fgm[band], 30.0), 0.0, 1.0) ** 1.25
    al[bg] = 0.0
    ff = f.astype(np.float32)
    safe = np.maximum(al, 1e-3)[..., None]
    col = np.where(band[..., None], np.clip((ff - (1.0 - al[..., None]) * 255.0) / safe, 0, 255), ff)
    return np.dstack([col, al * 255.0])


def half(rgba: np.ndarray) -> np.ndarray:
    """ちょうど半分へ（2x2 の平均・透明度で重みをつけて、ふちに白や黒がにじまないように）。"""
    h, w = rgba.shape[0] // 2 * 2, rgba.shape[1] // 2 * 2
    a = rgba[:h, :w, 3:4] / 255.0
    pm = rgba[:h, :w, :3] * a
    s4 = lambda x: (x[0::2, 0::2] + x[1::2, 0::2] + x[0::2, 1::2] + x[1::2, 1::2]) / 4
    A = s4(a)
    C = s4(pm) / np.maximum(A, 1e-3)
    return np.dstack([np.clip(C, 0, 255), A * 255.0]).astype(np.uint8)


def main_v2(src: str, dst: str):
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate", "-of", "csv=p=0", src],
                           capture_output=True, text=True).stdout.strip().split(",")
    W0, H0, fps = int(probe[0]), int(probe[1]), probe[2]
    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-i", src, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    w, h = W0 // 2, H0 // 2
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}", "-r", fps, "-i", "-",
                            "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "30", "-deadline", "good", "-row-mt", "1", "-auto-alt-ref", "0", dst],
                           stdin=subprocess.PIPE)
    n = 0
    while True:
        buf = dec.stdout.read(W0 * H0 * 3)
        if len(buf) < W0 * H0 * 3:
            break
        enc.stdin.write(half(alpha_v2(np.frombuffer(buf, np.uint8).reshape(H0, W0, 3))).tobytes())
        n += 1
    enc.stdin.close()
    enc.wait(); dec.wait()
    print(dst, n, "フレーム", f"{w}x{h}")


if __name__ == "__main__":
    if "--v2" in sys.argv:
        a_ = [x for x in sys.argv[1:] if x != "--v2"]
        main_v2(a_[0], a_[1])
    else:
        main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 360)
