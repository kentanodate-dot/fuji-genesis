"""隔離コピーで python3 -m tests.rotation_smoke。外部プロセスの起動なし。"""
import io
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from himari.commentator import Himari
from tools.longrun import Run


def smoke(root):
    run = Run.__new__(Run)
    run.out = run.live_dir = root
    run.log = io.StringIO()
    run.alerts = root / "alerts.jsonl"
    run.a = SimpleNamespace(slot_h=3 / 3600)
    run.t0 = time.time()
    run.start_rotation()
    run.rot.backoff0 = 0.1
    run.rot.api.faults["chat"] = ["timeout"]
    inbox = root / "himari" / "himari_inbox.jsonl"
    h = Himari(inbox.parent)
    start = time.monotonic()
    lines = []
    restarted = False
    while time.monotonic() - start < 10:
        elapsed = time.monotonic() - start
        world = {"season": 1 if elapsed < 2 else 2, "year": int(elapsed)}
        (root / "state.json").write_text(json.dumps(world))
        run.rot.step()
        if inbox.exists():
            for row in inbox.read_text().splitlines():
                m = json.loads(row)
                h.announce(m["text"], m["key"])
            if h.queue:
                lines.append(h.speak()["how"])
        if run.rot.cur() and run.rot.cur()["part"] == 2 and not restarted:
            run.start_rotation()
            h = Himari(inbox.parent)
            restarted = True
        if run.rot.cur() and run.rot.cur()["part"] == 3:
            break
        time.sleep(0.05)
    slots = run.rot.st["slots"]
    data = run.rot.api.d
    assert restarted and [s["state"] for s in slots] == ["終了", "終了", "配信中"]
    assert len(slots[0]["spans"]) == 2 and len(data["broadcasts"]) == 3
    assert lines == ["配信の案内（定型）"] * 2 and len(data["chat"]) == 2
    assert len(inbox.read_text().splitlines()) == 2
    for old, new, chat in zip(slots, slots[1:], data["chat"]):
        assert old["duration_status"] == "within" and old["final"]
        assert new["url"] in data["broadcasts"][old["bid"]]["description"]
        assert new["url"] in chat["text"] and chat["bid"] == old["bid"]
    assert "chat:1" in run.alerts.read_text()
    print(f"mock integration OK elapsed={elapsed:.3f}s slots=3 switches=2 restart=1 seasons=2 chat=2 desc=2 announcements=2 chat_timeout=1")
    print("length_s", [round(s["end_wall"] - s["start_wall"], 3) for s in slots[:2]])


if __name__ == "__main__":
    with TemporaryDirectory(dir=".") as directory:
        smoke(Path(directory))
