"""喋りパターン動画（MUSE_TASK:020）の白背景を透明にした WebM（VP9 アルファつき）を作る。

  python tools/talk_alpha.py <入力.mp4> <出力.webm> [高さ]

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


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 360)
