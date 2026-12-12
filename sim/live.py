"""実時間で進める本番用の runner（観戦画面のための読み取り専用データを作る。GPT_TASK:009-4）。

高速の検証用 runner（seasons.py）とは別。シミュレーションの 1 ティック = 現実の tick_s 秒（10 秒）。
  .venv/bin/python -m sim.live --seed 1 --out data/live            （本番の速さ）
  .venv/bin/python -m sim.live --resume data/live/seed1/state.pkl.gz （止めた所から）
出力（data/live/seed{S}/。公開用。秘密・個人情報は入れない）:
- state.json   … ティックごと（10 秒）: 時刻・人の密度（8×8 マスごと）・注目の人物・集落・船・魔物・戦い。順番 seq つき
- stats.json   … 20 秒ごと: 人口・種族・国・神・技術・経済などの集計
- events.jsonl … 事件が起きた時に追記（永続 ID つき。再接続した画面は ID で重複を除く）
- terrain.png / territory.png … 地形（期の始まり・地形が変わった時）と国の領土（60 秒ごと）
- map_S{N}_start/end … 期の地図（maps.py）
どれも一時ファイル → 置き換え（読む側が書きかけを見ない）。
止める（SIGTERM / SIGINT）と状態を保存して終わる。止めている間はゲームの時間も止まる（再開しても追いつこうとしない）。
画面（viewer）を止めても本体は進み続ける。本体を止めても画面は最後の状態を表示できる。
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import pickle
import signal
import time
from pathlib import Path

import numpy as np

from . import maps, png
from .config import PARAMS
from .seasons import perm_ids

SCHEMA = 1
DENSITY = 8                     # 人の密度の格子（8×8 マス）
STATS_EVERY_S = 20.0
TERRITORY_EVERY_S = 60.0
CKPT_EVERY_S = 600.0
MAX_PEOPLE = 400                # 1 回の状態に載せる人（注目の人物）
MAX_MONSTERS = 300


def _atomic(path: Path, data: bytes):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _json(path: Path, obj) -> int:
    b = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=_plain).encode("utf-8")
    _atomic(path, b)
    return len(b)


def _plain(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (set, tuple)):
        return list(o)
    raise TypeError(f"JSON にできない値: {type(o).__name__}")


class Live:
    def __init__(self, sim, out: Path, speed: float = 1.0):
        self.sim = sim
        self.out = Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.speed = speed
        self.seq = 0
        self.ev_sent = 0                                   # events.jsonl に書いた事件の数（この期）
        self.season_seen = None
        self.last_stats = self.last_terr = self.last_ckpt = 0.0
        self.stop = False
        self.bytes = {"state": 0, "stats": 0, "events": 0, "png": 0}
        self.tick_ms: list[float] = []

    # ---------- 書き出し ----------
    def world_id(self):
        return f"seed{self.sim.seed}"

    def _season_start(self):
        s = self.sim
        maps.write(self.out, s, "start")
        _atomic(self.out / "terrain.png", png.terrain_png(s.world.terrain, s.world.fuji))
        self.ev_sent = 0
        (self.out / "events.jsonl").write_text("", encoding="utf-8")
        self.season_seen = s.season
        self._terr()

    def _terr(self):
        arrays, _ = maps.snapshot(self.sim)
        b = png.owner_png(arrays["owner_nation"])
        _atomic(self.out / "territory.png", b)
        self.bytes["png"] += len(b)

    def state(self) -> dict:
        s, N = self.sim, self.sim.season
        n = s.n
        a = np.nonzero(s.alive[:n])[0]
        g = s.world.w // DENSITY
        dens = np.zeros((g, g), np.int32)
        if a.size:
            np.add.at(dens, (np.clip(s.y[a] // DENSITY, 0, g - 1).astype(int), np.clip(s.x[a] // DENSITY, 0, g - 1).astype(int)), 1)
        notable = list(s.legends.heroes)[:MAX_PEOPLE]
        notable += [int(nn["leader"]) for nn in s.nations.list if nn["alive"]][: MAX_PEOPLE - len(notable)]
        people = []
        from .species import SPECIES
        for i in dict.fromkeys(notable):
            if 0 <= i < n and s.alive[i]:
                people.append({"id": f"S{N}-P{i}", "x": int(s.x[i]), "y": int(s.y[i]), "sp": SPECIES[int(s.species[i])]["name"],
                               "hp": round(float(s.hp[i]), 1), "hero": i in s.legends.heroes, "ug": int(s.ug[i] > 0), "sea": bool(s.aboard[i])})
        sts = [{"id": f"S{N}-ST{st['id']}", "name": st["name"], "x": int(st["x"]), "y": int(st["y"]), "pop": int(st.get("members", 0)),
                "nation": f"S{N}-N{st['nation']}" if st.get("nation", -1) >= 0 else None, "port": bool(st.get("port")),
                "ug": bool(s.underground.site(st) and s.underground.site(st)["city"])} for st in s.settle.list if st["alive"]]
        ships = [{"id": sh["id"], "x": int(sh["x"]), "y": int(sh["y"])} for sh in s.ocean.ships if sh["alive"] and sh["at"] < 0]
        mons = [{"id": f"M{m['id']}", "kind": m["kind"], "x": int(m["x"]), "y": int(m["y"]), "lv": int(m["lv"])}
                for m in s.monsters.alive_list()[:MAX_MONSTERS]]
        battles = [{"id": f"S{N}-B{b['id']}", "t": int(b["t"]), "x": int(b["where"][0]), "y": int(b["where"][1]), "cause": b["cause"]}
                   for b in s.combat.log[-10:] if s.t - b["t"] <= 600]
        return {"schema_version": SCHEMA, "world": self.world_id(), "season": N, "seq": self.seq, "t": int(s.t),
                "year": round(s.t / 360.0, 1), "wall": round(time.time(), 3), "phase": s.endtimes.phase, "cause": s.endtimes.cause,
                "pop": int(a.size), "density_grid": DENSITY, "density": dens.ravel().tolist(), "people": people, "settlements": sts,
                "ships": ships, "monsters": mons, "battles": battles, "missing": ["人物の名前（未実装）"]}

    def stats(self) -> dict:
        s, N = self.sim, self.sim.season
        from .species import SPECIES
        sl = s.settle.list
        a = s.alive[: s.n]
        sp = np.bincount(s.species[: s.n][a], minlength=len(SPECIES)) if a.any() else np.zeros(len(SPECIES), int)
        nations = []
        for nn in s.nations.list:
            if not nn["alive"]:
                continue
            mem = s.nations.members(nn)
            nations.append({"id": f"S{N}-N{nn['id']}", "name": nn["name"], "pop": int(len(mem)), "gov": nn.get("gov_name"),
                            "settlements": len(nn["settlements"]), "leader": f"S{N}-P{nn['leader']}"})
        gods = [{"id": f"G{g['id']}", "name": g["name"], "faith": round(float(g["faith"]), 1), "state": g["state"]} for g in s.religion.gods]
        return {"schema_version": SCHEMA, "world": self.world_id(), "season": N, "seq": self.seq, "t": int(s.t), "wall": round(time.time(), 3),
                "pop": int(a.sum()), "species": {SPECIES[k]["name"]: int(v) for k, v in enumerate(sp) if v},
                "nations": sorted(nations, key=lambda x: -x["pop"]), "gods": sorted(gods, key=lambda x: -x["faith"])[:20],
                "tech": {"inventions": s.tech.stats["inventions"]}, "births_fuji": int(s.stats["fuji_births"]),
                "births_natural": int(s.settle.stats["natural_births"]), "ocean": s.ocean.summary(), "underground": s.underground.summary(),
                "transport": s.transport.summary(), "endtimes": s.endtimes.summary(),
                "roads": [[int(sl[a]["x"]), int(sl[a]["y"]), int(sl[b]["x"]), int(sl[b]["y"])] for a, b in s.economy.log.roads
                          if sl[a]["alive"] and sl[b]["alive"]],
                "ruins": [{"id": r["id"], "kind": r["kind"], "x": int(r["x"]), "y": int(r["y"])} for r in getattr(s, "ruins", [])][:300]}

    def events(self) -> int:
        s = self.sim
        new = s.events[self.ev_sent:]
        if not new:
            return 0
        lines = "".join(json.dumps({**perm_ids(s, e), "id": e["id"], "type": e["type"], "level": e["level"]}, ensure_ascii=False,
                                   default=_plain) + "\n" for e in new)
        with open(self.out / "events.jsonl", "a", encoding="utf-8") as f:   # 追記（行の途中で読まれても、画面は最後の行を捨てる）
            f.write(lines)
        self.ev_sent = len(s.events)
        self.bytes["events"] += len(lines.encode("utf-8"))
        return len(new)

    def checkpoint(self):
        p = self.out / "state.pkl.gz"
        tmp = p.with_suffix(".tmp")
        with gzip.open(tmp, "wb") as f:
            pickle.dump({"sim": self.sim, "seq": self.seq, "ev_sent": self.ev_sent}, f)
        os.replace(tmp, p)

    # ---------- 進める ----------
    def tick(self):
        s = self.sim
        if self.season_seen != s.season:
            self._season_start()
        t0 = time.perf_counter()
        s.step()
        self.tick_ms.append((time.perf_counter() - t0) * 1000)
        self.seq += 1
        self.bytes["state"] += _json(self.out / "state.json", self.state())
        self.events()
        now = time.time()
        if now - self.last_stats >= STATS_EVERY_S / self.speed:
            self.bytes["stats"] += _json(self.out / "stats.json", self.stats())
            self.last_stats = now
        if now - self.last_terr >= TERRITORY_EVERY_S / self.speed:
            self._terr()
            self.last_terr = now
        if now - self.last_ckpt >= CKPT_EVERY_S:
            self.checkpoint()
            self.last_ckpt = now
        if s.endtimes.done():                              # 全滅: 期を締めて次の期へ（seasons と同じ手順）
            self._next_season()

    def _next_season(self):
        from .season import finalize, make_legacy
        from .seasons import save_legacy, trim_histories, write_history
        from .sim import Sim
        s = self.sim
        finalize(s)
        write_history(self.out, s)
        maps.write(self.out, s, "end")
        trim_histories(s)
        lg = make_legacy(s)
        save_legacy(self.out, s.season, lg)
        self.sim = Sim(s.seed, legacy=lg)

    def run(self, max_ticks: int | None = None):
        signal.signal(signal.SIGTERM, self._on_stop)
        signal.signal(signal.SIGINT, self._on_stop)
        period = PARAMS["tick_s"] / self.speed
        nxt = time.monotonic()
        k = 0
        while not self.stop and (max_ticks is None or k < max_ticks):
            self.tick()
            k += 1
            nxt += period
            wait = nxt - time.monotonic()
            if wait > 0:
                time.sleep(wait)                           # 実時間に合わせる
            else:
                nxt = time.monotonic()                     # 遅れたら追いつこうとしない（描画と負荷を守る）
        self.checkpoint()

    def _on_stop(self, *a):
        self.stop = True

    def report(self) -> dict:
        ms = np.array(self.tick_ms) if self.tick_ms else np.zeros(1)
        return {"ticks": len(self.tick_ms), "ms_mean": round(float(ms.mean()), 1), "ms_p95": round(float(np.percentile(ms, 95)), 1),
                "ms_max": round(float(ms.max()), 1), "bytes": self.bytes}


def resume(path: str | Path, out: Path, speed: float) -> Live:
    with gzip.open(path, "rb") as f:
        d = pickle.load(f)
    lv = Live(d["sim"], out, speed)
    lv.seq, lv.ev_sent, lv.season_seen = d["seq"], d["ev_sent"], d["sim"].season
    return lv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default="data/live")
    ap.add_argument("--resume", default=None, help="止めた所から（state.pkl.gz）")
    ap.add_argument("--from-checkpoint", default=None, help="検証用: 進んだ状態（checkpoint.save の .pkl.gz）から始める")
    ap.add_argument("--speed", type=float, default=1.0, help="検証用の速さ（本番は 1）")
    ap.add_argument("--ticks", type=int, default=None, help="検証用: このティック数で止める")
    a = ap.parse_args()
    out = Path(a.out) / f"seed{a.seed}"
    if a.resume:
        lv = resume(a.resume, out, a.speed)
    elif a.from_checkpoint:
        from . import checkpoint
        lv = Live(checkpoint.load(a.from_checkpoint), out, a.speed)
    else:
        from .sim import Sim
        lv = Live(Sim(a.seed), out, a.speed)
    lv.run(a.ticks)
    print(json.dumps(lv.report(), ensure_ascii=False))


if __name__ == "__main__":
    main()
