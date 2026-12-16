"""監督の停止試験専用。X11を使わず自己生成映像をループ入力する。"""
from pathlib import Path
import json
import os
import socket
import subprocess as sp
import sys
import time

from tools import longrun as lr
from sim import checkpoint
from sim.sim import Sim
from sim.live import resume


class Headless(lr.Run):
    def start_xvfb(self):
        pass

    def start_chrome(self):
        self.start("chrome", [lr.CHROME[-1], "--headless", "--no-sandbox",
                   "--disable-background-networking", "--disable-sync", "--disable-extensions",
                   "--no-first-run", "--disable-component-update", "--disable-dev-shm-usage",
                   "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                   "--proxy-server=http://127.0.0.1:0", "--proxy-bypass-list=127.0.0.1",
                   f"--user-data-dir={self.out / 'chrome'}", f"--remote-debugging-port={self.dbg}", self.url])

    def start_ffmpeg(self):
        self.start("ffmpeg", ["ffmpeg", "-v", "error", "-re", "-stream_loop", "-1",
                   "-i", "../sample.mp4", "-c", "copy", self.out / "stop.mp4"])

    def metric(self):
        raise RuntimeError("短時間試験の期限超過")


def drill():
    out = Path("data/drill018").resolve()
    out.mkdir(parents=True)
    src = out / "input.pkl.gz"
    checkpoint.save(Sim(1), src)
    with socket.socket() as a, socket.socket() as b:
        for sock in (a,b):
            sock.bind(("127.0.0.1",0))
        ports = [str(sock.getsockname()[1]) for sock in (a,b)]
    p = sp.Popen([sys.executable, "-m", "tools.drill018", "--seed", "1",
                  "--checkpoint", src, "--out", out, "--trial-progress", "--min-free-gb", "1",
                  "--port", ports[0], "--debug-port", ports[1], "--hours", "0.02"])
    try:
        for _ in range(55):
            if p.poll() is not None:
                raise RuntimeError(p.returncode)
            if (out/"rotation.json").exists():
                time.sleep(6)
                break
            time.sleep(1)
        else:
            raise TimeoutError()
        print("running", (out/"progress.json").read_text())
    finally:
        p.terminate()
        rc = p.wait(timeout=80)
    log = (out/"longrun.log").read_text()
    print("TERM",rc,log)
    assert rc == 143 and "停止 live code=0" in log and "例外" not in log
    assert log.count("停止 ") == 5
    assert json.loads((out/"progress.json").read_text())["progress_v1"]["rows"]["soak"]["result"]=="ERROR"
    sp.run(["ffmpeg","-v","error","-xerror","-i",out/"stop.mp4","-f","null","-"],check=True)
    data=out/"live/seed1"
    lv=resume(data/"state.pkl.gz",data,1)
    print("restored", lv.seq)
    assert lv.seq > 1
    print("OK")


if __name__ == "__main__":
    if len(sys.argv)>1:
        lr.main(Headless)
    else:
        drill()
