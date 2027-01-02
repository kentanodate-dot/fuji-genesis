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

復旧（GPT_TASK:010。SPEC のセーブ・障害復旧の方向: 1 分ごとの自動セーブ・1 時間ごとのバックアップ・重複防止）:
- 事件には期をまたぐ通し番号 eseq を付け、events.jsonl は期が変わっても空にしない（画面は eseq を続きの目印にする）
- 保存（state.pkl.gz）は 1 分ごと。前の保存は .bak に残し、1 時間ごとに backups/ へ控え（24 個まで）
- 異常終了で保存が公開より古い時: 保存から、公開済みの seq まで「公開せずに」計算し直して追いつく（同じ乱数の状態から同じ結果になる）。
  事件は eseq で、公開済みの分は書き直さない。公開した seq は戻らない。保存が公開より新しいことはない（seq を確かめる）
- 期の切替: 締める → 次の期の世界を作る → すぐ保存（まだ始まりの公開をしていない印つき）→ 始まりの地図などを公開 → 保存。
  どこで止まっても、再開すると足りない所からやり直す
- 世界 ID（seed と作った時の乱数）を出力と保存に入れ、別の世界の出力に混ぜない
- 保存の読み込み（pickle）は信頼できるローカルの場所だけ（checkpoint.ALLOWED。パスの境界で判定）

GPT_REVIEW:010 の P0（GPT_TASK:011-1）:
- events.jsonl の末尾の書きかけ行（改行のない最後の行）だけを安全に切り戻してから追記する。途中の行が壊れていれば止めて知らせる（履歴は消さない）
- 再開時は公開済みの事件を全部確かめる（eseq が 1 ずつ増える・永続 ID）。計算し直した事件は、公開済みの同じ eseq の事件と
  ID・文が一致するかを確かめ、違えば番号だけで飛ばさずに止める
- 世界 ID は最初の公開の前に world.json に書く（state.json がまだ無い時の障害でも、別の世界を混ぜない）
- 保存はファイルを fsync してから置き換え、ディレクトリも fsync。1 時間ごとの控えも一時ファイル → 置き換え
- 期の切替では、締めの処理（finalize）が足した事件も公開してから次の期へ
- 検証用: 環境変数 FG_CRASH_AT に段階名を入れると、その段階でプロセスを強制終了する（障害注入のテスト用）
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
from .climate import DAY_REAL_S
from .config import PARAMS
from .growth import JOBS as JOBS_
from .jobcmd import JOBS
from .jobwish import step as job_wish_step
from .seasons import perm_ids
from .survivors import repair_display_names
from .survivors import shown_name as _shown_name

SCHEMA = 1
DENSITY = 8                     # 人の密度の格子（8×8 マス）
STATS_EVERY_S = 20.0
TERRITORY_EVERY_S = 60.0
CKPT_EVERY_S = 60.0             # 1 分ごとの自動セーブ（SPEC）
BACKUP_EVERY_S = 3600.0         # 1 時間ごとの復旧用バックアップ（SPEC）
BACKUPS_KEEP = 24
EVENTS_MAX_ROWS = 500
def SPECIES_NAME(s, i):
    from .species import SPECIES
    return SPECIES[int(s.species[i])]["name"]


OBIT_CAUSE = {"寿命": "寿命", "餓死": "飢え", "病死": "病気", "戦死": "戦い", "魔物": "魔物の襲撃", "魔法の事故": "魔法の事故", "災害": "災害",
              "魔力の枯渇": "魔力の枯渇", "海難": "海の事故", "落盤": "落盤", "殺人": "殺人", "刑死": "刑罰"}   # 訃報の読み（死因 → 「〜で亡くなった」）
REAL_S_PER_T = 1.0             # 現実の 6 分 = 創世暦 1 年（360）
VIEWER_DEAD_SHOW_S = 3600      # 亡くなった人は現実の 1 時間で「コメントした人の今」から外す（ランキングの歴代には残る）
COMMENT_GAP_T = 60              # 同じ人のコメントのお礼は世界の時刻で 60（現実 約 1 分）に 1 回
ACT_KEEP = 15                   # 日常の行動は人ごとに直近 15 件だけ（ライブ用）
VIEWER_MAX = 30                 # 観戦画面に出すコメントした人の数（新しい順）
GENERAL_PEOPLE = 200            # 状態に載せる一般の住民の数（観戦画面のドット絵用）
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


class EventLogError(RuntimeError):
    pass


def _crash(stage: str):
    """障害注入（テスト用）: FG_CRASH_AT がこの段階ならプロセスを即座に終わらせる。"""
    if os.environ.get("FG_CRASH_AT") == stage:
        os._exit(9)


def _fsync_dir(d: Path):
    try:
        fd = os.open(d, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def repair_tail(path: Path) -> int:
    """末尾の書きかけ行（改行で終わっていない最後の行）だけを切り戻す。切った長さを返す。"""
    if not path.exists():
        return 0
    with open(path, "rb+") as f:
        f.seek(0, 2)
        size = f.tell()
        if size == 0:
            return 0
        f.seek(size - 1)
        if f.read(1) == b"\n":
            return 0
        keep, end, step = 0, size, 1 << 20               # 改行が見つかるまで少しずつさかのぼる（長い行でも全履歴を消さない）
        while end > 0:
            start = max(0, end - step)
            f.seek(start)
            k = f.read(end - start).rfind(b"\n")
            if k >= 0:
                keep = start + k + 1
                break
            end = start
        f.truncate(keep)                                  # 改行が一つもない＝ファイル全体が書きかけの 1 行のときだけ 0
        f.flush()
        os.fsync(f.fileno())
    return size - keep


def scan_events(path: Path, keep_after: int = 0) -> dict[int, dict]:
    """公開済みの事件を全部確かめる: どの行も読める・eseq が 1 から 1 ずつ増える。
    keep_after より後の事件は、全項目（正規化した JSON）を eseq → 事件で返す（再計算の照合に使う）。
    途中の行が壊れていれば EventLogError（履歴は消さず、止めて知らせる）。"""
    out: dict[int, dict] = {}
    if not path.exists():
        return out
    prev = 0
    with open(path, "rb") as f:
        for k, raw in enumerate(f, 1):
            if not raw.endswith(b"\n"):
                break                                      # 末尾の書きかけ（repair_tail で切る）
            try:
                e = json.loads(raw)
                es = int(e["eseq"])
            except (ValueError, KeyError) as ex:
                raise EventLogError(f"events.jsonl の {k} 行目が壊れている（止める。履歴は消さない）: {ex}") from ex
            if es != prev + 1:
                raise EventLogError(f"events.jsonl の {k} 行目で eseq が飛んでいる（{prev} の次が {es}）")
            if es > keep_after:
                out[es] = e
            prev = es
    out[0] = {"max": prev}                                  # 最後の eseq（0 番は印）
    return out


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
        self.eseq = 0                                      # 期をまたぐ事件の通し番号（最後に付けた番号）
        self.pub_seq = -1                                  # 公開済みの seq（再開した時に、これ以下は公開しない）
        self.pub_eseq = 0                                  # 公開済みの事件の通し番号
        self.last_backup = 0.0
        self.published: dict[int, tuple[str, str]] = {}  # 再開の時に確かめる公開済みの事件
        self.tail_ok = False
        import secrets
        self.wid = f"seed{sim.seed}-{secrets.token_hex(4)}"

    # ---------- 書き出し ----------
    def world_id(self):
        return self.wid

    def publishing(self) -> bool:
        return self.seq > self.pub_seq

    def claim(self):
        """最初の公開の前に、出力先をこの世界のものにする（world.json）。別の世界のものなら止める。"""
        w = self.out / "world.json"
        if w.exists():
            have = json.loads(w.read_text(encoding="utf-8")).get("world")
            if have != self.wid:
                raise RecoveryError(f"出力先は別の世界（{have}）のもの")
            return
        _json(w, {"world": self.wid, "seed": self.sim.seed, "created": round(time.time(), 3)})
        _fsync_dir(self.out)

    def _season_start(self):
        """期の始まりの公開（何度やっても同じ結果。events.jsonl は空にしない）。終わったら保存する。"""
        s = self.sim
        self.claim()
        maps.write(self.out, s, "start")
        _crash("season_start_mid")
        _atomic(self.out / "terrain.png", png.terrain_png(s.world.terrain, s.world.fuji))
        self.ev_sent = 0
        self.season_seen = s.season
        self._terr()
        self.checkpoint()

    def _terr(self):
        arrays, _ = maps.snapshot(self.sim)
        sts = [{"id": int(st["id"]), "x": int(st["x"]), "y": int(st["y"]), "pop": int(st.get("members", 0))}
               for st in self.sim.settle.list if st["alive"]]
        key = png.influence_map(self.sim.world.walkable, sts, arrays["owner_settlement"])
        nation_of = {int(st["id"]): int(st["nation"]) for st in self.sim.settle.list if st["alive"] and st.get("nation", -1) >= 0}
        b = png.influence_png(key, nation_of)                   # 勢力分布（集落ごと・国ごとに色分け）
        _atomic(self.out / "territory.png", b)
        self.bytes["png"] += len(b)

    def state(self) -> dict:
        now_w = time.time()                                # 時刻・昼夜の明るさ・昼夜の位相を同じ時刻から
        s, N = self.sim, self.sim.season
        n = s.n
        a = np.nonzero(s.alive[:n])[0]
        g = s.world.w // DENSITY
        dens = np.zeros((g, g), np.int32)
        if a.size:
            np.add.at(dens, (np.clip(s.y[a] // DENSITY, 0, g - 1).astype(int), np.clip(s.x[a] // DENSITY, 0, g - 1).astype(int)), 1)
        from .names import name as pname
        brave = s.legends.slots.get("勇者")
        viewers = [i for i in getattr(s, "viewer_names", {}) if s.alive[i]]
        notable = viewers + ([brave] if brave is not None else []) + list(s.legends.heroes) + list(s.display_names)
        notable += [t_["person"] for t_ in s.fantasy.titles]
        notable += [int(nn["leader"]) for nn in s.nations.list if nn["alive"]]
        people = []
        from .species import SPECIES
        titles = {}
        for t_ in s.fantasy.titles:
            titles.setdefault(t_["person"], []).append(t_["title"])
        alive_idx = np.flatnonzero(s.alive[:n])                         # 一般の住民も一部（寄った画面で暮らしが見えるように・033-2）。番号の間引きなので毎回ほぼ同じ人
        step_ = max(1, alive_idx.size // GENERAL_PEOPLE)
        notable += [int(i) for i in alive_idx[::step_][:GENERAL_PEOPLE]]
        for i in list(dict.fromkeys(notable))[:MAX_PEOPLE]:
            if 0 <= i < n and s.alive[i]:
                role = "勇者" if i == brave else ("英雄" if i in s.legends.heroes else ("転生者" if i in s.display_names else
                       ("王" if any(int(nn["leader"]) == i for nn in s.nations.list if nn["alive"]) else
                       ("コメント" if i in getattr(s, "viewer_names", {}) else ""))))
                act = self._people_act(i)
                people.append({"act": act[0], "act_t": act[1], "id": f"S{N}-P{i}", "name": pname(s, i), "x": int(s.x[i]), "y": int(s.y[i]), "sp": SPECIES[int(s.species[i])]["name"],
                               "hp": round(float(s.hp[i]), 1), "hero": i in s.legends.heroes, "ug": int(s.ug[i] > 0), "sea": bool(s.aboard[i]),
                               "age": round(float(s.age[i]) / 360, 1), "role": role, "titles": titles.get(i, []),
                               "kills": int(s.kills[i]), "job": JOBS_[int(s.job[i])] if 0 <= int(s.job[i]) < len(JOBS_) else None})   # 職業（MUSE_TASK:006 の見た目のモーション用）
        sts = [{"id": f"S{N}-ST{st['id']}", "name": st["name"], "x": int(st["x"]), "y": int(st["y"]), "pop": int(st.get("members", 0)),
                "nation": f"S{N}-N{st['nation']}" if st.get("nation", -1) >= 0 else None, "port": bool(st.get("port")),
                "ug": bool(s.underground.site(st) and s.underground.site(st)["city"])} for st in s.settle.list if st["alive"]]
        ships = [{"id": sh["id"], "x": int(sh["x"]), "y": int(sh["y"])} for sh in s.ocean.ships if sh["alive"] and sh["at"] < 0]
        mons = [{"id": f"M{m['id']}", "kind": m["kind"], "x": int(m["x"]), "y": int(m["y"]), "lv": int(m["lv"]),
                 **({"special": m["special"], "hp": round(float(m["hp"])), "hp_max": round(float(m["hp_max"]))} if m.get("special") else {})}
                for m in sorted(s.monsters.alive_list(), key=lambda m: not m.get("special"))[:MAX_MONSTERS]]   # 巨大な羊は必ず載せる
        battles = [{"id": f"S{N}-B{b['id']}", "t": int(b["t"]), "x": int(b["where"][0]), "y": int(b["where"][1]), "cause": b["cause"]}
                   for b in s.combat.log[-10:] if s.t - b["t"] <= 600]
        return {"schema_version": SCHEMA, "world": self.world_id(), "season": N, "seq": self.seq, "t": int(s.t),
                "year": round(s.t / 360.0, 1), "wall": round(now_w, 3), "phase": s.endtimes.phase, "cause": s.endtimes.cause, "end": self._end_times(),
                "pop": int(a.size), "density_grid": DENSITY, "density": dens.ravel().tolist(), "people": people, "settlements": sts,
                "ships": ships, "crisis": self._crisis_pub(), "monsters": mons, "battles": battles, "missing": ["人物の名前（未実装）"],
                "viewers": self.viewer_status(), "viewer_rank": self.viewer_rank(), "fuji": [int(v) for v in s.world.fuji],
                "dungeons": [{"id": d["id"], "name": d["name"], "kind": d.get("kind", "地下"), "rank": d.get("rank", "F"), "x": int(d["x"]), "y": int(d["y"]),
                              "floors": len(d["floors"]), "cleared": int(d["cleared"]), "alive": bool(d["alive"])} for d in s.dungeons.list],
                "season_of_year": s.climate.season(), "daylight": round(s.climate.daylight(now_w), 3),   # 昼夜は演出
                "day_phase": round((now_w % DAY_REAL_S) / DAY_REAL_S, 4), "day_period_s": DAY_REAL_S}   # 昼夜の位相（0 正午・0.5 真夜中。同じ時刻から）

    def _crisis_pub(self) -> dict:
        try:
            from . import crisis
            return crisis.public(self.sim)
        except Exception:
            return {"enabled": False}

    def layers(self) -> dict:
        """切り替えて見る層（60 秒ごと）: 魔力・資源（植物・鉱脈）・宗教（集落ごとの信仰）。32×32 に集めた実データ。"""
        s = self.sim
        g = 16
        def grid(a):
            h, w = a.shape
            return np.round(a.reshape(h // g, g, w // g, g).mean(axis=(1, 3)), 2).ravel().tolist()
        rel = []
        for st in s.settle.list:
            if not st["alive"]:
                continue
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
            f = s.faith[mem]
            f = f[f >= 0]
            if f.size:
                k = int(np.bincount(f).argmax())
                rel.append({"x": int(st["x"]), "y": int(st["y"]), "god": s.religion.gods[k]["name"], "share": round(float((f == k).mean()), 2)})
        return {"schema_version": SCHEMA, "season": s.season, "seq": self.seq, "grid": g, "mana": grid(s.magic.mana.astype(np.float64)),
                "food": grid(s.world.food.astype(np.float64)),
                "ores": [{"x": int(d["x"]), "y": int(d["y"]), "kind": d["kind"], "left": round(float(d["amount"]), 1), "deep": bool(d.get("level", 0))}
                         for d in s.magic.deposits if d["amount"] > 0][:200], "religion": rel}

    def series_add(self, st: dict):
        """グラフ用の時系列（人口・国の数・神・お金・技術）。最大 720 点（20 秒ごとで 4 時間ぶん）。"""
        p = self.out / "series.json"
        try:
            ser = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"points": []}
        except json.JSONDecodeError:
            ser = {"points": []}
        if ser.get("season") != st["season"]:
            ser = {"season": st["season"], "points": []}
        money = 0.0
        for c in self.sim.economy.cur:
            money += c["minted"] - c["burned"]
        ser["points"].append({"t": st["t"], "pop": st["pop"], "nations": len(st["nations"]), "gods": len(st["gods"]),
                              "inventions": st["tech"]["inventions"], "money": round(money, 1)})
        ser["points"] = ser["points"][-720:]
        ser["schema_version"] = SCHEMA
        self.bytes["stats"] += _json(p, ser)

    def _end_times(self) -> dict:
        """終焉の時刻（GPT_TASK:044 の赤い前線の描画用・世界の時刻）: 予兆・災害・時間切れ・区切り。進み方は変えない。"""
        from .season import CUT_AFTER_END_H, OMEN, STRIKE
        E = self.sim.endtimes
        L = E.season_s()
        return {"omen_t": int(OMEN * L), "strike_t": int(STRIKE * L), "end_t": int(L), "cut_t": int(L + CUT_AFTER_END_H * 3600),
                "extinct_t": E.extinct_t}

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
                            "settlements": len(nn["settlements"]), "leader": f"S{N}-P{nn['leader']}",
                            "marriage": ({"kind": nn["marriage"]["kind"], "same_sex": nn["marriage"]["same_sex"], "max": nn["marriage"]["max"]}
                                         if nn.get("marriage") else None)})
        gods = [{"id": f"G{g['id']}", "name": g["name"], "faith": round(float(g["faith"]), 1), "state": g["state"]} for g in s.religion.gods]
        return {"schema_version": SCHEMA, "world": self.world_id(), "season": N, "seq": self.seq, "t": int(s.t), "wall": round(time.time(), 3),
                "pop": int(a.sum()), "species": {SPECIES[k]["name"]: int(v) for k, v in enumerate(sp) if v},
                "nations": sorted(nations, key=lambda x: -x["pop"]), "gods": sorted(gods, key=lambda x: -x["faith"])[:20],
                "tech": {"inventions": s.tech.stats["inventions"]}, "births_fuji": int(s.stats["fuji_births"]),
                "births_natural": int(s.settle.stats["natural_births"]), "breed_log": dict(s.settle.stats.get("breed_log", {})),
                "breed_settlements": [{"name": x["name"], "full_rate": x.get("full_rate"), "why": x.get("breed_why"), "log": dict(x.get("breed_log", {}))}
                                      for x in s.settle.list if x.get("alive")][:60], "ocean": s.ocean.summary(), "underground": s.underground.summary(),
                "transport": s.transport.summary(), "endtimes": s.endtimes.summary(),
                "end_roster": [{"soul": r["soul"], "name": _shown_name(r), "species": r["species"]}
                               for r in s.survivors.roster],                       # この期の終焉の生存者（判定の後）
                "reborn": [{"person": f"S{N}-P{i}", "name": nm} for i, nm in s.display_names.items() if s.alive[i]],   # 確定転生した人
                "roads": [[int(sl[a]["x"]), int(sl[a]["y"]), int(sl[b]["x"]), int(sl[b]["y"])] for a, b in s.economy.log.roads
                          if sl[a]["alive"] and sl[b]["alive"]],
                "ruins": [{"id": r["id"], "kind": r["kind"], "x": int(r["x"]), "y": int(r["y"]), "name": r.get("name"), "season": r.get("season"),
                           "nation": r.get("nation_name") or self._old_nation(r.get("id"))} for r in getattr(s, "ruins", [])][:300],   # 034: 旧〇〇国の遺跡
                "meibutsu": list(s.equipment.__dict__.get("meibutsu", []))[-200:],                          # 045: 銘品の記録（博物館・画面）
                "smiths": sorted(({"pid": k, **{kk: v[kk] for kk in ("name", "season", "made", "named", "legend", "works", "settlement")}}
                                  for k, v in s.equipment.__dict__.get("smiths", {}).items()), key=lambda r: (-r["named"], -r["made"]))[:30],
                "hall": self._hall(), "landmarks": self._landmarks()}                                       # 049: 職業・偉人・師弟・名家・作品・建物の実記録

    def _hall(self) -> dict:
        try:
            from .renown import ensure as ensure_renown
            return ensure_renown(self.sim).public()
        except Exception:                                  # noqa: BLE001 — 博物館用の記録の不具合で状態の公開を止めない
            import sys
            import traceback
            print(f"[hall] 記録を作れなかった:\n{traceback.format_exc()}", file=sys.stderr, flush=True)
            return {}

    def _landmarks(self) -> list[dict]:
        """地図に出す大きな建物（049）: 現存・建設中・遺跡に眠る。世界遺産は wonder。"""
        from .crafts import book
        return [{"id": l["pid"], "kind": l["kind"], "name": l["name"], "x": l["x"], "y": l["y"], "status": l["status"], "wonder": bool(l["wonder"]), "season": l["season"]}
                for l in book(self.sim)["landmarks"] if l["status"] in ("現存", "建設中", "遺跡に眠る")][-200:]

    def _old_nation(self, ruin_id) -> str | None:
        """遺跡（S<期>-R<集落の番号>）がどの国の集落だったか。その期の終わりの地図（map_S<期>_end.json）から。無ければ None（034）。"""
        if not hasattr(self, "_old_nat"):
            self._old_nat = {}
            for f in sorted(self.out.glob("map_S*_end.json")):
                try:
                    m = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                names = {n.get("id"): n.get("name") for n in m.get("nations") or []}
                for st in m.get("settlements") or []:
                    sid = str(st.get("id", ""))
                    if "-ST" in sid and names.get(st.get("nation")):
                        self._old_nat[sid.replace("-ST", "-R", 1)] = names[st["nation"]]
        return self._old_nat.get(str(ruin_id))

    def events(self) -> int:
        """新しい事件に通し番号を付けて追記する（公開済みの番号以下は書かない＝再開しても重複しない）。"""
        s = self.sim
        new = s.events[self.ev_sent:]
        if not new:
            return 0
        rows = []
        for e in new:
            self.eseq += 1
            row = {**perm_ids(s, e), "eseq": self.eseq, "season": s.season, "id": e["id"], "type": e["type"], "level": e["level"]}
            if self.eseq <= self.pub_eseq:
                had = self.published.get(self.eseq)         # 公開済み: 計算し直した事件の全項目が同じかを確かめる
                if had is None:
                    raise RecoveryError(f"公開済みのはずの事件 eseq={self.eseq} が見つからない（欠落）。止める")
                now = json.loads(json.dumps(row, ensure_ascii=False, default=_plain))
                if now != had:
                    diff = sorted(k for k in set(now) | set(had) if now.get(k) != had.get(k))
                    raise RecoveryError(f"計算し直した事件 eseq={self.eseq} が公開済みのものと違う（{diff}）。番号だけで飛ばさずに止める")
                continue
            rows.append(json.dumps(row, ensure_ascii=False, default=_plain) + "\n")
        self.ev_sent = len(s.events)
        if rows:
            lines = "".join(rows)
            if not self.tail_ok:
                cut = repair_tail(self.out / "events.jsonl")       # 前の異常終了で残った書きかけの行だけを切る
                if cut:
                    self.bytes["repaired_tail"] = cut
                self.tail_ok = True
            with open(self.out / "events.jsonl", "a", encoding="utf-8") as f:
                f.write(lines)
                f.flush()
                os.fsync(f.fileno())
            self.pub_eseq = self.eseq
            self.bytes["events"] += len(lines.encode("utf-8"))
        return len(rows)

    def checkpoint(self):
        """保存（一時ファイル → 前のものを .bak へ → 置き換え）。1 時間ごとに backups/ にも控える。"""
        p = self.out / "state.pkl.gz"
        tmp = p.with_suffix(".tmp")
        with open(tmp, "wb") as raw:
            with gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=1) as f:
                pickle.dump({"version": 2, "world": self.wid, "sim": self.sim, "seq": self.seq, "ev_sent": self.ev_sent, "eseq": self.eseq,
                             "season_seen": self.season_seen, "name_done": sorted(getattr(self, "name_done", set()))}, f)
            raw.flush()
            os.fsync(raw.fileno())                         # 中身を書き終えてから置き換える（耐久性）
        if p.exists():
            os.replace(p, p.with_suffix(".gz.bak"))
        os.replace(tmp, p)
        _fsync_dir(self.out)
        self.last_ckpt = time.time()
        if self.last_ckpt - self.last_backup >= BACKUP_EVERY_S:
            self.backup()

    def backup(self, tag: str = "") -> Path:
        """今の保存を backups/ に控える（原子的・新しい 24 本を残す）。tag は手動の控え（管理画面）の印。"""
        import shutil
        p = self.out / "state.pkl.gz"
        b = self.out / "backups"
        b.mkdir(exist_ok=True)
        dst = b / f"state_{time.strftime('%Y%m%d%H')}{tag}.pkl.gz"
        shutil.copy2(p, dst.with_suffix(".tmp"))
        os.replace(dst.with_suffix(".tmp"), dst)           # 控えも原子的に
        _fsync_dir(b)
        for old in sorted(b.glob("state_*.pkl.gz"))[:-BACKUPS_KEEP]:
            old.unlink()
        self.last_backup = self.last_ckpt
        return dst

    # ---------- 進める ----------
    def tick(self):
        s = self.sim
        if self.season_seen != s.season:
            self._season_start()
        t0 = time.perf_counter()
        s.step()
        try:
            from . import shrine
            shrine.step(s)                                 # 常連の家の特別な仕組み（033 補足・資源は動かさない）
        except Exception as ex:                            # 失敗しても世界は止めない
            print("shrine:", type(ex).__name__, ex, flush=True)
        try:
            from . import giant_sheep
            giant_sheep.step(s)                            # 1/1 12:00 の巨大な羊
        except Exception as ex:                            # 失敗しても世界は止めない
            print("giant_sheep:", type(ex).__name__, ex, flush=True)
        try:
            from . import crisis
            crisis.step(s)                                 # 1 期 1 回の大規模災害（第 4 期から・GPT_TASK:047）
            rev = crisis.state(s)["map_revision"]
            if rev != getattr(self, "map_rev_out", rev):    # 永久の地形が変わった: 配信用の地形画像を書き直す
                _atomic(self.out / "terrain.png", png.terrain_png(s.world.terrain, s.world.fuji))
            self.map_rev_out = rev
        except Exception as ex:                            # 失敗しても世界は止めない
            print("crisis:", type(ex).__name__, ex, flush=True)
        self.tick_ms.append((time.perf_counter() - t0) * 1000)
        self.seq += 1
        self.events()                                      # 事件を先に（状態の seq が事件より先に進まないように）
        if not self.publishing():                          # 異常終了からの追いつき中: 公開済みの seq までは書かない
            return self._maybe_next()
        st = self.state()
        st["eseq"] = self.pub_eseq                          # ここまでの事件を書き終えた後の状態（コミットの境界）
        self.bytes["state"] += _json(self.out / "state.json", st)
        self.pub_seq = self.seq
        now = time.time()
        if now - self.last_stats >= STATS_EVERY_S / self.speed:
            sd = self.stats()
            self.bytes["stats"] += _json(self.out / "stats.json", sd)
            self.series_add(sd)
            self.last_stats = now
            if getattr(self.sim, "viewer_names", None):
                _json(self.out / "participants.json", self.participants())   # 博物館の参加者名鑑（公開用・GPT_TASK:031-B）
            if self.sim.dungeons.list:
                _json(self.out / "dungeons.json", self.dungeon_records())     # 博物館のダンジョン（公開用・038-C）
        if now - self.last_terr >= TERRITORY_EVERY_S / self.speed:
            self._terr()
            self.bytes["png"] += _json(self.out / "layers.json", self.layers())
            self.last_terr = now
        if now - self.last_ckpt >= CKPT_EVERY_S:
            self.checkpoint()
        self._maybe_next()

    def _maybe_next(self):
        s = self.sim
        if s.endtimes.done():                              # 全滅: 期を締めて次の期へ（seasons と同じ手順）
            self._next_season()

    def _next_season(self):
        from .season import finalize, make_legacy
        from .seasons import save_legacy, trim_histories, write_history
        from .sim import Sim
        s = self.sim
        finalize(s)
        self.events()                                      # 締めの処理が足した事件も公開してから
        _crash("after_finalize")
        write_history(self.out, s)
        from .seasons import write_roster
        write_roster(self.out, s)
        maps.write(self.out, s, "end")
        _crash("after_history")
        trim_histories(s)
        lg = make_legacy(s)
        if hasattr(self, "_old_nat"):
            del self._old_nat                              # 終わった期の地図が増えたので読み直す
        for r in lg.get("ruins", []):                      # 034: 遺跡に「旧〇〇国」の国名（終わりの地図の実記録から）
            if not r.get("nation_name"):
                r["nation_name"] = self._old_nation(r.get("id"))
        save_legacy(self.out, s.season, lg)
        _crash("after_legacy")
        self.sim = Sim(s.seed, legacy=lg)
        self.season_settings(self.sim.season)
        self.checkpoint()                                  # 次の期の世界（始まりの公開はまだ: season_seen は前の期のまま）
        _crash("after_new_season_checkpoint")

    def run(self, max_ticks: int | None = None):
        signal.signal(signal.SIGTERM, self._on_stop)
        signal.signal(signal.SIGINT, self._on_stop)
        period = PARAMS["tick_s"] / self.speed
        nxt = time.monotonic()
        k = 0
        while not self.stop and (max_ticks is None or k < max_ticks):
            if self.paused():                              # 一時停止（管理画面）: ゲームの時間も止まる
                time.sleep(min(1.0, period))
                nxt = time.monotonic()
                continue
            self.tick()
            self.names()
            self.viewer_comments()
            job_wish_step(self.sim)                       # 046-ADD: 就職待ちの条件を調べる
            self.camera_requests()
            self.viewer_votes()
            self.admin_dungeons()
            self.viewer_watch()
            self.viewer_actions()
            self.viewer_deaths()
            k += 1
            nxt += period
            wait = nxt - time.monotonic()
            if wait > 0:
                time.sleep(wait)                           # 実時間に合わせる
            else:
                nxt = time.monotonic()                     # 遅れたら追いつこうとしない（描画と負荷を守る）
        self.checkpoint()

    def _people_act(self, i) -> tuple:
        """画面に載せる人の直近の実際の行動（035-A）: 採集・狩りの数、空腹の減少（食事）の前回との差だけ。本体の計算は変えない。
        ライブ用の有限の記録（画面に載る人だけ・保存しない）。行動が無ければ前の行動を世界の時刻つきで返す（画面が鮮度で消す）。"""
        s = self.sim
        rec = self.__dict__.setdefault("_pact", {})
        cur = (int(s.gathered[i]), int(s.hunted[i]), float(s.hunger[i]))
        old = rec.get(i)
        kind, t = (old[3], old[4]) if old else (None, None)
        if old:
            if cur[1] > old[1]:
                kind, t = "狩り", int(s.t)
            elif cur[0] > old[0]:
                kind, t = "採集", int(s.t)
            elif cur[2] < old[2] - 0.05:
                kind, t = "食事", int(s.t)
        rec[i] = (*cur, kind, t)
        if len(rec) > 3000:
            for k in list(rec)[:1000]:
                rec.pop(k, None)
        return kind, t

    def dungeon_records(self) -> dict:
        """博物館のダンジョンの記録（公開してよい値だけ）: 種類・難易度・階・攻略・生まれた時・歴史・参加者の隊と戦い（事件から）。"""
        s, N = self.sim, self.sim.season
        by_d = {}
        for e in s.events:
            if e.get("dungeon") is not None and e["type"] in ("パーティー", "ダンジョン戦闘", "ダンジョン") or (e.get("dungeon") is not None and e.get("level", 1) >= 2):
                by_d.setdefault(int(e["dungeon"]), []).append({"t": int(e["t"]), "type": e["type"], "text": e["text"], "id": e.get("id"),
                                                              "members": e.get("members"), "result": e.get("result")})
        rows = []
        for d in s.dungeons.list:
            evs = by_d.get(d["id"], [])
            rows.append({"id": f"S{N}-D{d['id']}", "season": d.get("season", N), "name": d["name"], "kind": d.get("kind", "地下"), "rank": d.get("rank", "F"),
                         "x": int(d["x"]), "y": int(d["y"]), "floors": len(d["floors"]), "cleared": int(d["cleared"]), "alive": bool(d["alive"]),
                         "born_t": int(d["t"]), "history": [[int(t), str(x)] for t, x in d.get("history", [])][-40:],
                         "parties": [e for e in evs if e["type"] == "パーティー"][-30:],
                         "battles": [e for e in evs if e["type"] == "ダンジョン戦闘"][-30:],
                         "events": [e for e in evs if e["type"] not in ("パーティー", "ダンジョン戦闘")][-30:]})
        return {"season": N, "year": round(s.t / 360, 1), "dungeons": rows, "summary": s.dungeons.summary()}

    def participants(self) -> dict:
        """コメント参加者の名鑑（博物館用・公開してよい値だけ）: 全世代（亡くなった代も）の生涯・家族・出来事・職の変遷・転生の前後。
        投稿者の鍵（HMAC）は出さない。転生の前後は記録した分だけ（それ以前は当時未記録）。"""
        s, N = self.sim, self.sim.season
        vn = getattr(s, "viewer_names", {})
        from .growth import JOBS
        from .names import name as pname
        from .sim import DEATH
        from .species import SPECIES
        n = s.n
        prev_of = getattr(s, "viewer_prev", {})
        next_of = {v: k for k, v in prev_of.items()}
        pid = lambda i: f"S{N}-P{int(i)}"
        ref = lambda i: ({"id": pid(i), "name": pname(s, i), "alive": bool(s.alive[i]), "participant": int(i) in vn}
                         if i is not None and 0 <= int(i) < n else None)
        by_person = {}
        for e in s.events:
            p_ = e.get("person")
            if p_ in vn:
                by_person.setdefault(p_, []).append({"t": int(e["t"]), "type": e["type"], "text": e["text"], "id": e.get("id")})
        rows = []
        for i, name in vn.items():
            if not (0 <= i < n):
                continue
            h = int(s.settle.home[i])
            st = s.settle.list[h] if h >= 0 else None
            nat = st.get("nation", -1) if st else -1
            nation = next((x["name"] for x in s.nations.list if x.get("id") == nat), None) if nat is not None and nat >= 0 else None
            kids = [int(k) for k in np.where((s.mother[:n] == i) | (s.father[:n] == i))[0]]
            m, f = int(s.mother[i]), int(s.father[i])
            sib = [int(k) for k in np.where(((s.mother[:n] == m) & (m >= 0)) | ((s.father[:n] == f) & (f >= 0)))[0] if k != i][:20]
            evs = by_person.get(i, [])
            alive = bool(s.alive[i])
            fam = self._lineage(i, kids, n)
            rows.append({"id": pid(i), "name": name, "gen": int(getattr(s, "viewer_gen", {}).get(i, 1)), "alive": alive,
                         "species": SPECIES[int(s.species[i])]["name"], "born_y": int(s.born_t[i] // 360),
                         "died_y": None if alive else int(s.died_t[i] // 360), "age": round(float(s.age[i]) / 360, 1),
                         "cause": None if alive else DEATH.get(int(s.cause[i])), "settlement": st["name"] if st else None, "nation": nation,
                         "job": JOBS[int(s.job[i])] if 0 <= int(s.job[i]) < len(JOBS) else None,
                         "jobs": [x for x in evs if x["type"] in ("就職", "転職", "昇進")], "goal": s.lifeai.goal(i), "goal_met": bool(s.goal_met[i]),
                         "titles": [t_["title"] for t_ in s.fantasy.titles if t_["person"] == i], "kills": int(s.kills[i]),
                         "hero": i in s.legends.heroes, "spouse": ref(int(s.spouse[i])) if int(s.spouse[i]) >= 0 else None,
                         "spouses": [ref(k) for k in s.marriage.spouses(i)],
                         "parents": [r for r in (ref(m) if m >= 0 else None, ref(f) if f >= 0 else None) if r],
                         "children": [ref(k) for k in kids], "siblings": [ref(k) for k in sib],
                         "grandchildren": [ref(k) for k in fam["grand"][:20]], "lineage": fam["summary"],
                         "prev": pid(prev_of[i]) if i in prev_of else None, "next": pid(next_of[i]) if i in next_of else None,
                         "events": evs[-80:]})
        return {"season": N, "t": int(s.t), "year": round(s.t / 360, 1), "people": rows, "rank": self.viewer_rank()}

    def _lineage(self, i: int, kids: list, n: int) -> dict:
        """家系（043-D）: 実際の親子 ID から子・孫・ひ孫…（4 代まで）を数え、子孫の功績（称号・英雄）を拾う。結果は変えない。"""
        s = self.sim
        par_m, par_f = s.mother[:n], s.father[:n]
        gen_rows, cur_ = [], np.array(kids, np.int64)
        for _ in range(3):                                   # 孫・ひ孫・やしゃご
            if cur_.size == 0:
                break
            nxt = np.where(np.isin(par_m, cur_) | np.isin(par_f, cur_))[0]
            gen_rows.append(nxt)
            cur_ = nxt
        allk = np.concatenate([np.array(kids, np.int64)] + gen_rows) if kids else np.array([], np.int64)
        tset = {t_["person"]: t_["title"] for t_ in s.fantasy.titles}
        feats = [f"{self._nm(k)}（{tset[k]}）" for k in allk.tolist() if k in tset][:5]
        feats += [f"{self._nm(k)}（英雄）" for k in allk.tolist() if k in s.legends.heroes and k not in tset][:5 - len(feats)]
        return {"grand": [int(k) for k in (gen_rows[0] if gen_rows else [])],
                "summary": {"children": len(kids), "grandchildren": int(gen_rows[0].size) if gen_rows else 0,
                            "descendants": int(allk.size), "alive": int(s.alive[allk].sum()) if allk.size else 0,
                            "depth": len([g for g in gen_rows if g.size]) + (1 if kids else 0), "feats": feats}}

    def _nm(self, k: int) -> str:
        from .names import name as pname
        return pname(self.sim, int(k))

    def viewer_rank(self) -> dict:
        """コメントした人のランキング（GPT_TASK:028-3）: 長寿（年齢）・倒した数・子の数。現役（生きている人）と歴代（亡くなった代も）。
        同じ値は同じ順位。生まれ変わりは何代目かを付ける。名前（公開の表示名）以外は出さない。上位 5。"""
        s = self.sim
        vn = getattr(s, "viewer_names", {})
        if not vn:
            return {}
        n, gens = s.n, getattr(s, "viewer_gen", {})
        rows = []
        for i, name in vn.items():
            if not (0 <= i < n):
                continue
            rows.append({"name": name, "gen": int(gens.get(i, 1)), "alive": bool(s.alive[i]), "age": round(float(s.age[i]) / 360, 1),
                         "kills": int(s.kills[i]), "kids": int(np.count_nonzero((s.mother[:n] == i) | (s.father[:n] == i)))})
        out = {}
        for key in ("age", "kills", "kids"):
            for scope, pool in (("now", [r for r in rows if r["alive"]]), ("all", rows)):
                top = sorted((r for r in pool if r[key] > 0), key=lambda r: -r[key])[:5]
                rank, prev = 0, None
                for k, r in enumerate(top):
                    if r[key] != prev:
                        rank, prev = k + 1, r[key]
                    top[k] = {**r, "rank": rank}
                out[f"{key}_{scope}"] = top
        return out

    def viewer_status(self) -> list[dict]:
        """コメントから生まれた人の今（観戦画面の「コメントした人」）: 生死・年齢・集落・国・職業・配偶者・子の数・目標・最近の出来事。
        新しく生まれた順に最大 VIEWER_MAX 人。事実だけ（作らない）。"""
        s = self.sim
        vn = getattr(s, "viewer_names", {})
        if not vn:
            return []
        from .growth import JOBS
        from .names import name as pname
        from .sim import DEATH
        from .species import SPECIES
        N = s.season
        current = set(getattr(s, "viewer_of", {}).values())         # コメントした人ごとに今の代だけ（生まれ変わった前の代は出さない）
        dead_wall = s.__dict__.setdefault("viewer_dead_wall", {})   # 亡くなった（と気づいた）現実の時刻
        now = time.time()
        for i in vn:
            if not s.alive[i] and i not in dead_wall:          # 世界の時刻の差から現実の時刻へ（1 年 360 = 現実 6 分 → 世界の時刻 1 = 1 秒）
                dead_wall[i] = now - max(0.0, float(s.t - s.died_t[i])) * REAL_S_PER_T
        ids = [i for i in vn if i in current and (s.alive[i] or now - dead_wall.get(i, now) < VIEWER_DEAD_SHOW_S)][-VIEWER_MAX:][::-1]
        last = {}
        for e in reversed(s.events[-3000:]):                    # 最近の出来事（その人が関わった事件。出生・コメントは除く）
            p = e.get("person")
            if p in ids and p not in last and e.get("type") not in ("出生", "コメント"):
                last[p] = e["text"]
        out = []
        n = s.n
        for i in ids:
            if not (0 <= i < n):
                continue
            h = int(s.settle.home[i])
            st = s.settle.list[h] if h >= 0 else None
            nat = st.get("nation", -1) if st else -1
            nation = next((x["name"] for x in s.nations.list if x.get("id") == nat), None) if nat is not None and nat >= 0 else None
            sp = int(s.spouse[i])
            kid_ids = np.where((s.mother[:n] == i) | (s.father[:n] == i))[0]
            kids = int(kid_ids.size)
            others = [int(s.father[k]) if int(s.mother[k]) == i else int(s.mother[k]) for k in kid_ids]   # 子のもう一人の親（結婚とは限らない）
            partners = [pname(s, o) for o in dict.fromkeys(others) if o >= 0 and o != sp][:3]
            alive = bool(s.alive[i])
            out.append({"id": f"S{N}-P{i}", "name": vn[i], "alive": alive, "age": round(float(s.age[i]) / 360, 1),
                        "sp": SPECIES[int(s.species[i])]["name"], "settlement": st["name"] if st else None, "nation": nation,
                        "job": JOBS[int(s.job[i])] if 0 <= int(s.job[i]) < len(JOBS) else None,
                        "spouse": pname(s, sp) if sp >= 0 else None, "kids": kids, "goal": s.lifeai.goal(i), "goal_met": bool(s.goal_met[i]),
                        "kills": int(s.kills[i]), "cause": None if alive else DEATH.get(int(s.cause[i])), "last": last.get(i), "partners": partners,
                        "aboard": bool(s.aboard[i]) if alive else False, "gen": int(getattr(s, "viewer_gen", {}).get(i, 1)),
                        "role": getattr(s, "viewer_role", {}).get(i), "dg_wait": s.dungeons.not_ready(i) if alive and getattr(s, "viewer_role", {}).get(i) else None,
                        "acts": getattr(s, "viewer_acts", {}).get(i, [])[-5:], "now_t": int(s.t)})
        return out

    def _dungeon_wish(self, i, name, role):
        """ダンジョンの参加の希望（038-B）を記録する。職が分からなければ一覧を案内。準備ができていなければ理由。"""
        s = self.sim
        if role == "?":
            s.event(f"「{name}」さんのダンジョンの希望: 職が分からない", level=1, type="ダンジョン希望", person=int(i), name=name, role=None)
            return
        s.__dict__.setdefault("viewer_role", {})[int(i)] = role
        why = s.dungeons.not_ready(int(i))
        s.event(f"「{name}」さんが{role}でダンジョンに参加を希望した" + (f"（準備中: {why}）" if why else ""), level=1, type="ダンジョン希望",
                person=int(i), name=name, role=role, why=why)

    def _take_job(self, i, name, job):
        """コメントで選んだ職業の希望（041 遺跡調査員・045 鍛冶師・046-ADD 職業コマンドの共通の登録）。受付・就職待ち・就職完了・変更不可・準備中は sim/jobwish.py。"""
        from .jobwish import request
        request(self.sim, int(i), name, job)

    def admin_dungeons(self):
        """運営のダンジョンの依頼（admin_dungeons.jsonl・{"kind":"地下"|"塔","rank":"F","floors":5}）。1 行 1 回だけ（行数を状態に保存）。"""
        p = self.out / "admin_dungeons.jsonl"
        if not p.exists():
            return
        s = self.sim
        lines = p.read_text(encoding="utf-8").splitlines()
        for ln in lines[s.__dict__.get("admin_dg_n", 0):]:
            s.admin_dg_n = s.__dict__.get("admin_dg_n", 0) + 1
            try:
                r = json.loads(ln)
                kind = "塔" if r.get("kind") == "塔" else "地下"
                rank = str(r.get("rank", "F"))[:1]
                cost = {"F": 300.0, "E": 500.0, "D": 800.0, "C": 1200.0}.get(rank, 500.0)
                d, why = s.dungeons.create_near_guild(kind, rank, int(r.get("floors", 5)), cost)
            except (json.JSONDecodeError, ValueError, TypeError):
                continue
            with open(self.out / "admin_dungeons_result.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"line": s.admin_dg_n, "ok": bool(d), "name": d["name"] if d else None, "why": why}, ensure_ascii=False) + "\n")

    def camera_requests(self):
        """観戦の依頼（042・camera_requests.jsonl）を実際の場所・人物に結び付けて camera.json に書く（最近 10 件）。
        カメラだけの依頼で、ゲームの進行・人物には何もしない。ひまり用に事件「カメラ」を出す（同じ人は 30 秒に 1 回）。"""
        p = self.out / "camera_requests.jsonl"
        if not p.exists():
            return
        s, N = self.sim, self.sim.season
        lines = p.read_text(encoding="utf-8").splitlines()
        n0 = s.__dict__.get("cam_req_n", 0)
        if n0 >= len(lines):
            return
        from .names import name as pname
        out = s.__dict__.setdefault("cam_out", [])
        said = s.__dict__.setdefault("cam_said", {})
        for ln in lines[n0:]:
            try:
                r = json.loads(ln)
            except json.JSONDecodeError:
                continue
            res = self._cam_resolve(r, pname, N)
            res.update({"id": str(r.get("id", ""))[:24], "name": str(r.get("name", ""))[:12], "wall": round(time.time(), 1)})
            out.append(res)
            if time.time() - said.get(r.get("author"), 0) >= 30:
                said[r.get("author")] = time.time()
                s.event(f"「{res['name']}」さんの観戦の依頼: {res['label']}", level=1, type="カメラ", name=res["name"], label=res["label"],
                        ok=res["ok"], why=res.get("why"))
        s.cam_req_n = len(lines)
        s.cam_out = out[-10:]
        _json(self.out / "camera.json", {"reqs": s.cam_out})

    VOTE_EVERY, VOTE_OPEN = 600, 75        # 投票は 10 分ごとに 75 秒（043-E。暫定）
    VOTE_ORDER = ("ダンジョン", "英雄", "国", "恋愛", "参加者", "戦闘")   # 候補の順（同数の時はこの順の巡回で決める）

    def viewer_votes(self):
        """視聴者投票（043-E）: 実在する候補だけで投票を開き、1 アカウント 1 票（最初の 1 票）を数える。締切で最多の候補を
        観戦の依頼として camera.json に出す（カメラだけ。ゲームの結果には何もしない）。0 票なら何も映さず巡回を続ける。"""
        s, now = self.sim, time.time()
        v = s.__dict__.setdefault("vote", {"n": 0, "open": False, "next": now + 120, "line": 0, "k": 0})
        p = self.out / "vote_requests.jsonl"
        lines = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
        if v["line"] > len(lines):
            v["line"] = 0
        if not v["open"]:
            v["line"] = len(lines)                           # 受付中でない時の投票は数えない
            if now >= v["next"]:
                self._vote_open(v, now)
        else:
            for ln in lines[v["line"]:]:
                try:
                    r = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                t, who = str(r.get("target", "")), str(r.get("author", ""))
                if t.startswith("#") and t[1:].isdigit() and 1 <= int(t[1:]) <= len(v["choices"]):
                    t = v["choices"][int(t[1:]) - 1]
                if t in v["choices"] and who and who not in v["voters"]:
                    v["voters"][who] = t
            v["line"] = len(lines)
            if now >= v["ends"]:
                self._vote_close(v, now)
        _json(self.out / "vote.json", {"open": v["open"], "n": v["n"], "choices": v.get("choices", []), "ends": v.get("ends"),
                                       "counts": {c: sum(1 for x in v.get("voters", {}).values() if x == c) for c in v.get("choices", [])},
                                       "result": v.get("result"), "next": v["next"], "wall": round(now, 1)})

    def _vote_choices(self) -> list:
        s = self.sim
        out = []
        for c in self.VOTE_ORDER:
            if c == "恋愛":
                ok = self._vote_love() is not None
            elif c == "参加者":
                ok = any(s.alive[i] for i in getattr(s, "viewer_names", {}))
            else:
                ok = self._cam_resolve({"target": c}, __import__("sim.names", fromlist=["name"]).name, s.season).get("ok")
            if ok:
                out.append(c)
        return out

    def _vote_love(self):
        """恋愛の候補: 直近（世界の時間 1200）の実際の結婚の場所。無ければ None（恋愛は実際の出来事がある時だけ）。"""
        s = self.sim
        for e in reversed(s.events[-400:]):
            if s.t - e["t"] > 1200:
                break
            if e.get("type") == "結婚" and "x" in e:
                return e
        return None

    def _vote_open(self, v, now):
        ch = self._vote_choices()
        if len(ch) < 2:                                     # 選べる候補が 2 つ未満なら開かない（次の機会に）
            v["next"] = now + 120
            return
        v.update({"open": True, "n": v["n"] + 1, "choices": ch, "voters": {}, "ends": now + self.VOTE_OPEN, "result": None})

    def _vote_close(self, v, now):
        s, N = self.sim, self.sim.season
        counts = {c: sum(1 for x in v["voters"].values() if x == c) for c in v["choices"]}
        top = max(counts.values()) if counts else 0
        v.update({"open": False, "next": now + self.VOTE_EVERY})
        if top == 0:
            v["result"] = {"n": v["n"], "winner": None, "counts": counts, "at": round(now, 1)}
            return
        tied = [c for c in v["choices"] if counts[c] == top]
        win = tied[v["k"] % len(tied)]                       # 同数は巡回の順
        v["k"] += 1
        from .names import name as pname
        if win == "恋愛":
            e = self._vote_love()
            res = {"ok": True, "kind": "pos", "x": int(e["x"]), "y": int(e["y"]), "label": e["text"][:24]} if e else {"ok": False}
        elif win == "参加者":
            alive = [i for i in getattr(s, "viewer_names", {}) if s.alive[i]]
            i = alive[v["n"] % len(alive)] if alive else None
            res = {"ok": True, "kind": "person", "person": f"S{N}-P{int(i)}", "x": int(s.x[i]), "y": int(s.y[i]), "label": f"{pname(s, i)}さん"} if i is not None else {"ok": False}
        else:
            res = self._cam_resolve({"target": win}, pname, N)
        v["result"] = {"n": v["n"], "winner": win, "counts": counts, "label": res.get("label"), "at": round(now, 1)}
        if res.get("ok"):
            res.update({"id": f"vote-{v['n']}", "name": "投票", "vote": True, "wall": round(now, 1)})
            out = s.__dict__.setdefault("cam_out", [])
            out.append(res)
            s.cam_out = out[-10:]
            _json(self.out / "camera.json", {"reqs": s.cam_out})

    def _cam_resolve(self, r, pname, N) -> dict:
        s = self.sim
        t = str(r.get("target", ""))
        ds = [d for d in s.dungeons.list if d["alive"]]
        pos = lambda x, y, label: {"ok": True, "kind": "pos", "x": int(x), "y": int(y), "label": label}
        per = lambda i, label: {"ok": True, "kind": "person", "person": f"S{N}-P{int(i)}", "x": int(s.x[i]), "y": int(s.y[i]), "label": label}
        no = lambda label, why: {"ok": False, "kind": "none", "label": label, "why": why}
        if t in ("ダンジョン", "地下", "塔"):
            pool = [d for d in ds if t == "ダンジョン" or d.get("kind", "地下") == t]
            if not pool:
                return no(t, f"今は{'ダンジョン' if t == 'ダンジョン' else t}がないよ")
            d = max(pool, key=lambda d: d.get("last_visit", 0))
            return pos(d["x"], d["y"], d["name"])
        if t == "戦闘":
            recent = [b for b in s.combat.log if s.t - b["t"] <= 1200]
            if not recent:
                return no("戦闘", "今は戦いが起きていないよ")
            b = recent[-1]
            return pos(b["where"][0], b["where"][1], f"戦い#{b['id']}（{b['sides'][0]} 対 {b['sides'][1]}）")
        if t in ("英雄", "賢者"):
            if t == "英雄":
                cand = [i for i in s.legends.heroes if s.alive[i]]
            else:
                cand = list(dict.fromkeys(tt["person"] for tt in s.fantasy.titles if "賢者" in tt["title"] and s.alive[tt["person"]]))
            if not cand:
                return no(t, f"今は生きている{t}がいないよ")
            i = cand[len(s.__dict__.get("cam_out", [])) % len(cand)]   # 順番に（本体の乱数は使わない）
            return per(i, f"{t}{pname(s, i)}")
        if t == "国":
            ns = [n for n in s.nations.list if n["alive"]]
            if not ns:
                return no("国", "まだ国がないよ")
            n = max(ns, key=lambda n: len([q for q in s.settle.list if q["alive"] and q.get("nation") == n["id"]]))
            cap = s.settle.list[n["capital"]] if n.get("capital") is not None and 0 <= n["capital"] < len(s.settle.list) else None
            return pos(cap["x"], cap["y"], n["name"]) if cap else no(n["name"], "都の場所が分からないよ")
        if t == "富士山":
            fx, fy = s.world.fuji
            return pos(fx, fy, "富士山")
        if t == "全体":
            return {"ok": True, "kind": "all", "label": "世界全体"}
        if t == "自分":
            i = getattr(s, "viewer_of", {}).get(str(r.get("author")))
            if i is None:
                return no("自分", "まだこの世界に生まれていないよ。コメントすると生まれるよ")
            if not s.alive[i]:
                return no("自分", "今のあなたは亡くなっているよ。またコメントすると生まれ変わるよ")
            return per(i, f"{pname(s, i)}さん")
        if t.startswith("名前:"):
            q = t[3:]
            for st in s.settle.list:
                if st["alive"] and st["name"] == q:
                    return pos(st["x"], st["y"], q)
            for d in ds:
                if d["name"] == q:
                    return pos(d["x"], d["y"], q)
            for n in s.nations.list:
                if n["alive"] and n["name"] == q and n.get("capital") is not None:
                    cap = s.settle.list[n["capital"]]
                    return pos(cap["x"], cap["y"], q)
            people = list(getattr(s, "viewer_names", {})) + list(s.legends.heroes) + [tt["person"] for tt in s.fantasy.titles]
            for i in dict.fromkeys(people):
                if s.alive[i] and pname(s, i) == q:
                    return per(i, f"{q}さん")
            return no(q, f"「{q}」は見つからなかったよ")
        return no(t, "その場所は分からないよ")

    def viewer_actions(self):
        """コメントした人の日常の行動（GPT_TASK:031-A）。本体が実際に記録した値の増減だけから作る（職業や目標から推測しない・
        本体の計算は変えない）: 採集・狩りの数、空腹の減少（食事）、住む集落の変化（移住）、移動、10 分野の経験の増加（研究・生産・商業など）、
        覚えた技術、所持金、船の上・地下、友・敵の変化。人ごとに直近 ACT_KEEP 件だけ（ライブ用・永久には残さない）。"""
        s = self.sim
        vn = getattr(s, "viewer_names", {})
        if not vn:
            return
        from .config import TERRAINS
        from .growth import FIELDS
        from .names import name as pname
        prev = s.__dict__.setdefault("viewer_act_prev", {})
        acts = s.__dict__.setdefault("viewer_acts", {})
        for i in vn:
            if not s.alive[i]:
                continue
            h = int(s.settle.home[i])
            cur = {"g": int(s.gathered[i]), "h": int(s.hunted[i]), "hu": float(s.hunger[i]), "home": h, "x": int(s.x[i]), "y": int(s.y[i]),
                   "exp": [round(float(v), 2) for v in s.exp[i]], "know": int(s.know[i]), "cash": float(s.cash[i]), "ab": bool(s.aboard[i]),
                   "ug": int(s.ug[i]), "fr": int(s.friend[i]), "rv": int(s.rival[i])}
            old = prev.get(i)
            prev[i] = cur
            if old is None:
                continue
            what = []
            if cur["g"] > old["g"]:
                what.append(("採集", f"採集した（{cur['g'] - old['g']} 回）"))
            if cur["h"] > old["h"]:
                what.append(("狩り", f"狩りをした（{cur['h'] - old['h']} 回）"))
            if cur["hu"] < old["hu"] - 0.05:
                what.append(("食事", "食事をした"))
            if cur["home"] != old["home"] and cur["home"] >= 0:
                what.append(("移住", f"{s.settle.list[cur['home']]['name']}に住み始めた"))
            for k, f in enumerate(FIELDS):
                if k < len(old["exp"]) and cur["exp"][k] > old["exp"][k] + 1e-6 and f not in ("繁殖", "環境適応"):
                    what.append((f, f"{f}の経験を積んだ"))
            if cur["know"] != old["know"] and bin(cur["know"]).count("1") > bin(old["know"]).count("1"):
                what.append(("技術", "新しい技術を覚えた"))
            if cur["ab"] and not old["ab"]:
                what.append(("航海", "船に乗った"))
            if cur["ug"] and not old["ug"]:
                what.append(("地下", "地下（坑道）に入った"))
            if cur["fr"] != old["fr"] and cur["fr"] >= 0:
                what.append(("交流", f"{pname(s, cur['fr'])}と友だちになった"))
            if cur["rv"] != old["rv"] and cur["rv"] >= 0:
                what.append(("交流", f"{pname(s, cur['rv'])}と仲が悪くなった"))
            if abs(cur["cash"] - old["cash"]) >= 1:
                what.append(("お金", f"所持金が{'増えた' if cur['cash'] > old['cash'] else '減った'}（{cur['cash'] - old['cash']:+.0f}）"))
            moved = abs(cur["x"] - old["x"]) + abs(cur["y"] - old["y"])
            if not what and moved:
                what.append(("移動", "移動中"))
            if not what:
                continue
            ter = TERRAINS[int(s.world.terrain[cur["y"], cur["x"]])] if 0 <= cur["y"] < s.world.terrain.shape[0] else ""
            where = s.settle.list[h]["name"] if h >= 0 and abs(s.settle.list[h]["x"] - cur["x"]) + abs(s.settle.list[h]["y"] - cur["y"]) <= 3 else ter
            rec = {"t": int(s.t), "kinds": [k for k, _ in what], "text": "・".join(dict.fromkeys(t_ for _, t_ in what)), "where": where}
            lst = acts.get(i, [])
            if lst and lst[-1]["text"] == rec["text"] and (lst[-1]["where"] == rec["where"] or rec["kinds"] == ["移動"]):
                lst[-1] = {**lst[-1], "t": rec["t"], "where": rec["where"], "n": lst[-1].get("n", 1) + 1}    # 同じ行動が続く時は 1 件にまとめる
                acts[i] = lst
            else:
                acts[i] = (lst + [rec])[-ACT_KEEP:]

    def viewer_watch(self):
        """コメントから生まれた人の結婚・子の誕生・就職/転職/昇進・参戦を、前の状態との差で 1 回ずつ事件にする（GPT_TASK:029）。
        本体の計算は変えない（記録を読むだけ）。前の状態は状態に保存（再開しても繰り返さない）。"""
        s = self.sim
        vn = getattr(s, "viewer_names", {})
        if not vn:
            return
        from .growth import JOBS
        from .names import name as pname
        tr = s.__dict__.setdefault("viewer_track", {})
        n = s.n
        for i, name in vn.items():
            if not s.alive[i]:
                continue
            sp, job = int(s.spouse[i]), int(s.job[i])
            kids = [int(k) for k in np.where((s.mother[:n] == i) | (s.father[:n] == i))[0]]
            old = tr.get(i)
            tr[i] = {"spouse": sp, "job": job, "kids": kids}
            if old is None:
                continue
            if sp >= 0 and sp != old["spouse"]:
                s.event(f"「{name}」さんが{pname(s, sp)}と結婚した", level=2, type="結婚", person=int(i), name=name, partner=pname(s, sp),
                        partner_id=f"S{s.season}-P{sp}")
            for k in kids:
                if k not in old["kids"]:
                    other = int(s.father[k]) if int(s.mother[k]) == i else int(s.mother[k])
                    s.event(f"「{name}」さんに子ども「{pname(s, k)}」が生まれた", level=2, type="出産", person=int(i), name=name, child=pname(s, k),
                            child_id=f"S{s.season}-P{k}", partner=pname(s, other) if other >= 0 else None)
            if job != old["job"] and 0 <= job < len(JOBS):
                before = JOBS[old["job"]] if 0 <= old["job"] < len(JOBS) else "なし"
                kind = "昇進" if JOBS[job] == "長" else ("就職" if before == "なし" else "転職")
                s.event(f"「{name}」さんが{JOBS[job]}になった（{kind}・前は{before}）", level=2, type=kind, person=int(i), name=name,
                        job=JOBS[job], before=before)
        seen = s.__dict__.setdefault("viewer_battle_seen", 0)
        new = [b for b in s.combat.log if b["id"] > seen]
        if new:
            s.viewer_battle_seen = max(b["id"] for b in new)
        for b in new:
            for side, pid, hits, kills in b.get("people", []):
                if pid not in vn:
                    continue
                foe = b["sides"][1 - side]
                kind = "ダンジョン探索" if "階" in str(foe) else {"monster": "魔物との戦い", "war": "国どうしの戦い", "hunt": "狩り"}.get(b["cause"], "戦い")
                res = "引き分け" if b["winner"] == "引き分け" else ("勝ち" if b["winner"] == b["sides"][side] else "負け")
                alive = bool(s.alive[pid])
                s.event(f"「{vn[pid]}」さんが{foe}と戦った（{kind}・{res}）", level=2, type="参戦", person=int(pid), name=vn[pid], foe=foe,
                        kind=kind, result=res, size=list(b["size"]), dead=list(b["dead"]), hits=hits, kills=kills, alive=alive,
                        hp=round(float(s.hp[pid]), 1) if alive else 0.0, battle=f"S{s.season}-B{b['id']}")

    def viewer_deaths(self):
        """コメントから生まれた人が亡くなったら、1 回だけ「訃報」の事件（死因・年齢。事実だけ）。ひまりが読む。"""
        s = self.sim
        vn = getattr(s, "viewer_names", {})
        if not vn:
            return
        told = s.__dict__.setdefault("viewer_dead_told", set())
        from .sim import DEATH
        for i, name in vn.items():
            if i in told or s.alive[i]:
                continue
            told.add(i)
            raw = DEATH.get(int(s.cause[i]), "")
            cause, age = OBIT_CAUSE.get(raw, raw or "不明な理由"), int(float(s.age[i]) / 360)
            from .growth import JOBS
            n = s.n
            h = int(s.settle.home[i])
            st = s.settle.list[h] if h >= 0 else None
            nat = st.get("nation", -1) if st else -1
            nation = next((x["name"] for x in s.nations.list if x.get("id") == nat), None) if nat is not None and nat >= 0 else None
            kids = int(np.count_nonzero((s.mother[:n] == i) | (s.father[:n] == i)))
            titles = [t_["title"] for t_ in s.fantasy.titles if t_["person"] == i]
            life = {"gen": int(getattr(s, "viewer_gen", {}).get(i, 1)), "species": SPECIES_NAME(s, i),
                    "born_y": int(s.born_t[i] / 360), "died_y": int(s.t / 360), "job": JOBS[int(s.job[i])] if 0 <= int(s.job[i]) < len(JOBS) else None,
                    "nation": nation, "settlement": st["name"] if st else None, "kids": kids, "kills": int(s.kills[i]), "titles": titles,
                    "hero": i in s.legends.heroes, "goal": s.lifeai.goal(i), "goal_met": bool(s.goal_met[i])}
            s.event(f"「{name}」さんが{cause}で亡くなった（{age} 歳）", level=2, type="訃報", person=int(i), name=name, cause=cause, age=age, **life)

    def viewer_comments(self):
        """配信のコメント（viewer_requests.jsonl。tools/yt_chat.py が書く）。初めての人・亡くなった人は富士山から生まれ、
        生きている人がまたコメントしたら「コメント」の事件（観戦画面がその人を追う）。読んだ行数は状態に保存（再開しても二重にしない）。"""
        p = self.out / "viewer_requests.jsonl"
        if not p.exists():
            return
        s = self.sim
        from .sim import DEATH
        lines = p.read_text(encoding="utf-8").splitlines()
        for ln in lines[s.viewer_req_n:]:
            s.viewer_req_n += 1
            try:
                r = json.loads(ln)
                key, name = str(r["author"]), str(r["name"])[:12]
            except (json.JSONDecodeError, KeyError, TypeError):
                continue
            role = r.get("role") if isinstance(r, dict) else None
            job = r.get("job") if isinstance(r, dict) and r.get("job") in JOBS else None     # 職業の希望（共通の登録 sim/jobcmd.py・046-ADD）
            i = s.viewer_of.get(key)
            if job and i is not None and s.alive[i]:                # 生きている人の職業の希望（二重に生まれない）
                s.viewer_names[i] = name
                self._take_job(i, name, job)
            elif i is not None and s.alive[i] and role:              # 生きている人のダンジョンの希望（二重に生まれない）
                s.viewer_names[i] = name
                self._dungeon_wish(i, name, role)
            elif i is not None and s.alive[i]:
                s.viewer_names[i] = name
                last = s.__dict__.setdefault("viewer_said_t", {})
                if s.t - last.get(i, -10**9) >= COMMENT_GAP_T:    # 生まれた直後・直前のお礼から 60 秒以内の連投はまとめる（事件を出さない）
                    last[i] = s.t
                    s.event(f"「{name}」さんがコメントした", level=1, type="コメント", person=int(i), name=name)
            elif i is not None:                            # 亡くなった人がまたコメント: 生まれ変わり（何代目か・前の死因と年齢）
                gens = s.__dict__.setdefault("viewer_gen", {})
                raw = DEATH.get(int(s.cause[i]), "")
                prev = {"cause": OBIT_CAUSE.get(raw, raw or "不明な理由"), "age": int(float(s.age[i]) / 360)}
                s.viewer_of[key] = s.spawn_viewer(name, gen=gens.get(i, 1) + 1, prev=prev)
                s.__dict__.setdefault("viewer_prev", {})[s.viewer_of[key]] = int(i)     # 転生の前後（博物館で辿る）
                s.__dict__.setdefault("viewer_said_t", {})[s.viewer_of[key]] = s.t
            else:
                s.viewer_of[key] = s.spawn_viewer(name)
                s.__dict__.setdefault("viewer_said_t", {})[s.viewer_of[key]] = s.t
            if role and not (i is not None and s.alive[i]):        # 生まれた・生まれ変わった人の希望
                self._dungeon_wish(s.viewer_of[key], name, role)
            elif job and not (i is not None and s.alive[i]):
                self._take_job(s.viewer_of[key], name, job)

    def names(self):
        """命名の依頼（name_requests.jsonl）を名簿に反映する。依頼 ID で 1 回だけ。結果は name_results.jsonl。"""
        p = self.out / "name_requests.jsonl"
        if not p.exists():
            return
        done = self.__dict__.setdefault("name_done", set())
        s = self.sim
        for ln in p.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(ln)
            except json.JSONDecodeError:
                continue
            if r["id"] in done:
                continue
            done.add(r["id"])
            if r["season"] == s.season:
                ok, why = s.survivors.set_name(r["soul"], r["name"], r["by"])
            elif r["season"] == s.season - 1:
                ok, why = s.inheritance.set_prev_name(r["soul"], r["name"], r["by"])
            else:
                ok, why = False, "受け付けていない期"
            with open(self.out / "name_results.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"id": r["id"], "ok": ok, "why": why, "t": int(s.t)}, ensure_ascii=False) + "\n")

    def paused(self) -> bool:
        """管理画面の操作（control.json）。pause: 止めている間は保存して待つ（ゲームの時間も止まる）。
        save・backup: 番号が増えたら 1 回だけ手動で保存・控える（結果は control_done.json。再起動しても繰り返さない）。"""
        p = self.out / "control.json"
        try:
            c = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        except (json.JSONDecodeError, OSError):
            c = {}
        on = bool(c.get("pause"))
        if on and not getattr(self, "_was_paused", False):
            self.checkpoint()
        self._was_paused = on
        self._requests(c)
        return on

    def _requests(self, c: dict):
        dp = self.out / "control_done.json"
        try:
            done = json.loads(dp.read_text(encoding="utf-8")) if dp.exists() else {}
        except (json.JSONDecodeError, OSError):
            done = {}
        changed = False
        for k in ("save", "backup"):
            n = c.get(k)
            if not isinstance(n, int) or n <= done.get(k, 0):
                continue
            self.checkpoint()
            if k == "backup":
                done["backup_file"] = self.backup("_manual").name
            done[k] = n
            done[f"{k}_t"] = round(time.time(), 1)
            changed = True
        if changed:
            _json(dp, done)

    def season_settings(self, season: int):
        """承認済みの次期設定（管理画面の承認の流れ）を次の期に記録する。規則（出生率など）は変えない: 表示用の title・note だけ。"""
        p = self.out / "next_season.json"
        try:
            d = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        except (json.JSONDecodeError, OSError):
            return
        if d.get("status") != "承認済":
            return
        st = {k: v for k, v in (d.get("settings") or {}).items() if k in ("title", "note")}
        _json(self.out / f"season_settings_S{season}.json", {"season": season, "settings": st, "proposal": d.get("id")})
        _json(p, {**d, "status": "適用済", "applied_season": season})

    def _on_stop(self, *a):
        self.stop = True

    def report(self) -> dict:
        ms = np.array(self.tick_ms) if self.tick_ms else np.zeros(1)
        return {"ticks": len(self.tick_ms), "ms_mean": round(float(ms.mean()), 1), "ms_p95": round(float(np.percentile(ms, 95)), 1),
                "ms_max": round(float(ms.max()), 1), "bytes": self.bytes}


class RecoveryError(RuntimeError):
    pass


def _load(path: Path) -> dict:
    from .checkpoint import ALLOWED
    p = Path(path).resolve()
    if not any(p.is_relative_to(r.resolve()) for r in ALLOWED):   # パスの境界で判定（文字列の前方一致ではない）
        raise PermissionError("信頼できるローカルの保存場所以外からは読み込まない")
    with gzip.open(p, "rb") as f:
        d = pickle.load(f)
    if d.get("version") != 2:
        raise RecoveryError(f"保存の形式が違う: {d.get('version')}")
    d["sim"].upgrade()                                     # コードが新しくなった時、足りない欄・モジュールを補う
    return d


def _published(out: Path) -> tuple[int, int, str | None]:
    """公開済みの (seq, eseq, 世界 ID)。"""
    seq, wid = -1, None
    sp = out / "state.json"
    if sp.exists():
        st = json.loads(sp.read_text(encoding="utf-8"))
        seq, wid = int(st["seq"]), st.get("world")
    eseq = 0
    ep = out / "events.jsonl"
    if ep.exists():
        with open(ep, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 65536))
            tail = f.read().decode("utf-8", "replace").split("\n")
        for ln in reversed(tail[:-1] if tail and tail[-1] else tail):
            try:
                eseq = int(json.loads(ln)["eseq"])
                break
            except (ValueError, KeyError, json.JSONDecodeError):
                continue
    return seq, eseq, wid


def resume(path: str | Path, out: Path, speed: float) -> Live:
    """保存から再開する。壊れていれば .bak。公開済みより古ければ、公開せずに追いつく。"""
    out = Path(out)
    p = Path(path)
    try:
        d = _load(p)
    except (OSError, EOFError, pickle.UnpicklingError, RecoveryError) as e:
        bak = p.with_suffix(".gz.bak") if p.suffix == ".gz" else Path(str(p) + ".bak")
        if not bak.exists():
            raise RecoveryError(f"保存が壊れていて、予備もない: {e}") from e
        try:
            d = _load(bak)
        except (OSError, EOFError, pickle.UnpicklingError, RecoveryError) as e2:
            raise RecoveryError(f"保存も予備も壊れている（新しく作り直さずに止める）: {e2}") from e2
    pub_seq, pub_eseq, wid = _published(out)
    wj = out / "world.json"
    if wj.exists():                                        # state.json が無い（初回公開の前に止まった）時も確かめる
        wid = json.loads(wj.read_text(encoding="utf-8")).get("world")
    if wid is not None and wid != d["world"]:
        raise RecoveryError(f"出力先は別の世界（{wid}）のもの。保存は {d['world']}")
    repair_tail(out / "events.jsonl")                      # 末尾の書きかけだけ切る
    try:
        published = scan_events(out / "events.jsonl", keep_after=d["eseq"])   # 途中の破損・番号の飛びは止める
    except EventLogError as e:
        raise RecoveryError(str(e)) from e
    pub_eseq = published.pop(0)["max"]
    if d["seq"] > pub_seq + 1 and pub_seq >= 0:
        raise RecoveryError("保存が公開より新しい（ありえない状態）")
    try:
        repair_display_names(d["sim"], out)                  # 046-A: 旧版の既定名の転生者の表示を前世の名前へ（原本は変えない）
    except Exception as e:                                 # 表示の補正なので、失敗しても再開は止めない（記録して続ける）
        print(f"[046-A] 表示名の補正に失敗: {e!r}", flush=True)
    lv = Live(d["sim"], out, speed)
    lv.wid = d["world"]
    lv.seq, lv.ev_sent, lv.eseq, lv.season_seen = d["seq"], d["ev_sent"], d["eseq"], d["season_seen"]
    lv.pub_seq, lv.pub_eseq = pub_seq, pub_eseq
    lv.published = published                               # 計算し直す範囲（保存より後）の公開済みの事件
    lv.tail_ok = True
    lv.name_done = set(d.get("name_done", []))           # 命名の依頼は再開しても 1 回だけ
    lv.last_ckpt = time.time()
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
    elif (out / "state.json").exists() or (out / "world.json").exists():
        raise SystemExit(f"{out} には別の世界の出力がある。続けるなら --resume、新しく始めるなら別の --out を使う")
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
