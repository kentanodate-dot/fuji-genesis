"""配信画面の確かめ（verify・Rule 4）: 本番と同じデータで試験用の配信用サーバー（8838）を立て、ヘッドレスの Chromium で
?hb=1 を開いて、わざと速報の帯と大きなカードも出し、崩れやすい所を自動で確かめる。本番の配信には触らない。

  ~/services/td-stream/.venv/bin/python -I tools/verify_viewer.py [クエリ（既定 ?hb=1）]

確かめること（docs/DESIGN.md）:
- JS のエラーが無い / ひまりがちょうど 1 人（静止画・パーツ合成・動画のどれか 1 つだけ表示）
- 中央の帯（x=437〜843）に 参加案内・NEWS・注目人物・速報の帯・大きなカード が収まり、互いに重ならない
- 右の欄は「コメントした人の今」とランキングだけ（操作のチェックボックス・グラフを映さない）
- 描画 fps が 18 以上（ヘッドレスは本番より遅いので下限は低め）
結果は PASS/FAIL の一覧と、画面の画像（data/verify/viewer_<時刻>.png）。1 つでも FAIL なら終了コード 1
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8838
BAND = (437, 843)


def main(query: str = "?hb=1") -> int:
    from playwright.sync_api import sync_playwright
    out = ROOT / "data/verify"
    out.mkdir(parents=True, exist_ok=True)
    srv = subprocess.Popen([str(ROOT / ".venv/bin/python"), str(ROOT / "viewer/serve.py"), "--data", str(ROOT / "data/broadcast/live/seed4"),
                            "--port", str(PORT), "--commentary", str(ROOT / "data/broadcast/himari/commentary.json")],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    results = []
    ok = lambda name, cond, detail="": results.append((name, bool(cond), detail))
    try:
        time.sleep(2)
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page(viewport={"width": 1280, "height": 720})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{PORT}/{query}")
            pg.wait_for_timeout(9000)
            pg.evaluate("""() => { banner('「確認用」さんを追いかけます');
              const c = document.getElementById('bigcard'); c.innerHTML = '<div class=k>🕯 生涯</div><div class=h>確認用 さん</div><div class=b>人間・享年 70 歳<br>死因: 寿命</div>'; c.hidden = false; cardUntil = performance.now() + 60000; }""")
            pg.wait_for_timeout(700)
            info = pg.evaluate("""() => {
              const vis = (id) => { const e = document.getElementById(id); if (!e) return null; const cs = getComputedStyle(e);
                if (cs.display === 'none' || cs.visibility === 'hidden' || +cs.opacity === 0) return null; const r = e.getBoundingClientRect();
                return r.width && r.height ? { x: r.left, y: r.top, w: r.width, h: r.height } : null; };
              const ids = ['invite', 'hud', 'now', 'spot', 'banner', 'bigcard'];
              return { band: Object.fromEntries(ids.map((i) => [i, vis(i)])),
                himari: ['himari', 'himari-rig', 'hv-idle', 'hv-talk'].filter((i) => vis(i)),
                side: [...document.getElementById('side').children].filter((e) => getComputedStyle(e).display !== 'none').map((e) => e.id || e.className || e.tagName),
                fps: parseInt(document.getElementById('fps').textContent) || 0 };
            }""")
            shot = out / f"viewer_{time.strftime('%Y%m%d_%H%M%S')}.png"
            pg.screenshot(path=str(shot))
            b.close()
        ok("JS のエラーが無い", not errs, "; ".join(errs)[:200])
        ok("ひまりがちょうど 1 人", len(info["himari"]) == 1, ",".join(info["himari"]))
        boxes = {k: v for k, v in info["band"].items() if v}
        for k, r in boxes.items():
            ok(f"帯に収まる: {k}", r["x"] >= BAND[0] - 4 and r["x"] + r["w"] <= BAND[1] + 4, f"x {r['x']:.0f}〜{r['x'] + r['w']:.0f}")
        names = list(boxes)
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                a, c = boxes[names[i]], boxes[names[j]]
                inter = max(0, min(a["x"] + a["w"], c["x"] + c["w"]) - max(a["x"], c["x"])) * max(0, min(a["y"] + a["h"], c["y"] + c["h"]) - max(a["y"], c["y"]))
                ok(f"重ならない: {names[i]} と {names[j]}", inter < 40, f"重なり {inter:.0f}px²")
        ok("右の欄は今の人とランキングだけ", set(info["side"]) <= {"viewersBox", "rankBox"}, ",".join(info["side"]))
        ok("描画 fps 18 以上", info["fps"] >= 18, f"{info['fps']} fps")
        print(f"画面: {shot}")
    finally:
        srv.terminate()
    for name, good, detail in results:
        print(("PASS " if good else "FAIL ") + name + (f"（{detail}）" if detail else ""))
    bad = [r for r in results if not r[1]]
    print(f"結果: {'PASS' if not bad else 'FAIL'}（{len(results) - len(bad)}/{len(results)}）")
    (out / "last.json").write_text(json.dumps({"t": time.time(), "ok": not bad, "results": results}, ensure_ascii=False), encoding="utf-8")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "?hb=1"))
