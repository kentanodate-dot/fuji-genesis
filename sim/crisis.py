"""1 シーズン 1 回の大規模世界災害（GPT_TASK:047・2027-01-02 プロデューサー承認）。

- 第 4 期から有効（FIRST_SEASON）。第 3 期・今の世界には出さない。止める: ~/.config/fuji-genesis/crisis.off（再起動なし）
- 期ごとに厳密に 1 件。状態は sim.crisis（保存でそのまま残る・同じ期の記録は 1 つ＝冪等）:
    未抽選 → 予約 → 予告（発生 30 分前から）→ 発生 → 進行中 → 解決 → 終了
- 抽選はイベント専用の乱数（seed・期・"crisis" から作る。sim.rng は使わない＝既存の乱数の歴史を乱さない）。
  候補ごとに今の世界で成立するか確かめ（成立しない種類は予告前に外す）、前の期と同じ種類は成立する限り避ける。
- 発生の時刻はシーズン長の 40〜70%（120h なら 48〜84h）。終焉の予兆（80%）より前。世界の時刻（sim.t）で進むので、止まっている間は進まない
- 永続の地形の変更は apply_terrain() だけを通す（変更の前後・理由・災害 ID・世界時刻を sim.crisis["terrain_log"] に残し、
  map_revision を上げる。配信側は map_revision が変わると地形を読み直す）。一時的な描画（炎・浸水・雪・魔力）は地形に書かない
- 実装済みの種類: IMPLEMENTED。まだのものは「準備中」（抽選に入れない。偽の発生はさせない）
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from .config import FIXED
from .world import T

FIRST_SEASON = 4
OFF_FLAG = Path.home() / ".config/fuji-genesis/crisis.off"
AT_MIN, AT_MAX = 0.40, 0.70            # 発生時刻（シーズン長に対する割合）
WARN_S = 1800                          # 発生の 30 分前から予告（世界の時刻）
ALL_KINDS = ["古代竜の襲来", "隕石落下", "大津波", "大竜巻", "大寒波", "大森林火災", "魔物大侵攻", "魔力暴走", "巨大亀の上陸", "魔王の覚醒"]
IMPLEMENTED = ["隕石落下", "大津波"]
STATES = ["未抽選", "予約", "予告", "発生", "進行中", "解決", "終了"]
LOG_MAX = 4000                         # 地形の変更の記録（1 災害あたり）の上限

CRATER_R = 3
BLAST_R = 10                           # 衝撃波の届く範囲（マス）
METEOR_ORE = 300.0                     # 隕石から届く希少鉱石の量（有限・台帳に記録）
WAVE_SPEED = 4                         # 津波が 10 分ごとに進むマス数
WAVE_REACH = 14                        # 津波が海岸から内陸へ進む最大の距離
SINK_MAX = 60                          # 永久に海になる沿岸の最大数


def enabled(s) -> bool:
    return s.season >= FIRST_SEASON and not OFF_FLAG.exists()


def _rng(s, salt: str) -> np.random.Generator:
    """イベント専用の乱数（sim.rng に触れない）。同じ世界・期・用途なら同じ並び（隔離試験で再現できる）。"""
    k = sum(ord(c) * (i + 1) for i, c in enumerate(salt))
    return np.random.default_rng([int(s.seed) & 0x7FFFFFFF, int(s.season), k])


def state(s) -> dict:
    c = getattr(s, "crisis", None)
    if c is None:
        c = s.crisis = {"version": 1, "records": {}, "history": [], "terrain_log": [], "map_revision": 0,
                        "ledger": {"ore_in": 0.0}}
    return c


def record(s) -> dict | None:
    return state(s)["records"].get(str(s.season))


def _previous_kind(s) -> str | None:
    h = state(s)["history"]
    return h[-1]["kind"] if h else None


# ---------- 成立条件（予告の前に確かめる） ----------

def _land_not_near(s, cells, min_fuji: int = 8):
    w = s.world
    fx, fy = w.fuji
    return [(x, y) for (y, x) in cells if abs(x - fx) + abs(y - fy) >= min_fuji]


def _plan_meteor(s, rng):
    """富士山から離れた、人の集まりのある陸地（同じ陸続き）に落とす。適地がなければ None。"""
    w = s.world
    land = np.argwhere(w.walkable & (s.comp == s.fuji_comp))
    cells = _land_not_near(s, land)
    if not cells:
        return None
    alive = [st for st in s.settle.list if st["alive"]]
    pool = [c for c in cells if all(abs(c[0] - st["x"]) + abs(c[1] - st["y"]) > 2 for st in alive)]   # 集落の真上は避ける
    # 端から 6 マス離す（クレーターが海に触れない）
    pool = [c for c in pool if CRATER_R + 2 < c[0] < w.w - CRATER_R - 2 and CRATER_R + 2 < c[1] < w.h - CRATER_R - 2]
    if not pool:
        return None
    if alive and rng.random() < 0.8:                      # 多くは文明の近く（見せ場）に落ちる。集落から 12〜30 マス
        near = [c for c in pool if 12 <= min(abs(c[0] - st["x"]) + abs(c[1] - st["y"]) for st in alive) <= 30]
        pool = near or pool
    x, y = pool[int(rng.integers(len(pool)))]
    return {"x": int(x), "y": int(y)}


def _coast_cells(s):
    """海に接する陸（同じ陸続き）。"""
    w = s.world
    sea = ~w.walkable
    near = np.zeros_like(sea)
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        near |= np.roll(np.roll(sea, dy, 0), dx, 1)
    return np.argwhere(w.walkable & near & (s.comp == s.fuji_comp))


def _plan_tsunami(s, rng):
    """沿岸に人の集落がある海岸を選ぶ（津波が届く被害を実データで確かめられる場所）。なければ None。"""
    coast = _coast_cells(s)
    sts = [st for st in s.settle.list if st["alive"]]
    if not len(coast) or not sts:
        return None
    cand = [(int(c[1]), int(c[0])) for c in coast if min(abs(c[1] - st["x"]) + abs(c[0] - st["y"]) for st in sts) <= WAVE_REACH]
    if not cand:
        return None
    x, y = cand[int(rng.integers(len(cand)))]
    return {"x": x, "y": y}


PLANNERS = {"隕石落下": _plan_meteor, "大津波": _plan_tsunami}


def choose(s) -> dict | None:
    """この期の災害を確定する（成立する種類だけ・前の期と同じ種類は最後の手段）。適地が無ければ None。"""
    rng = _rng(s, "choose")
    prev = _previous_kind(s)
    kinds = list(IMPLEMENTED)
    rng.shuffle(kinds)
    kinds.sort(key=lambda k: k == prev)                    # 前と同じ種類は後ろへ（成立条件を優先）
    tried = []
    for kind in kinds:
        plan = PLANNERS[kind](s, _rng(s, "plan-" + kind))
        tried.append(kind)
        if plan:
            return {"kind": kind, "plan": plan, "tried": tried}
    return None


# ---------- 地形の共通更新 ----------

def apply_terrain(s, changes, cid: str, reason: str) -> int:
    """永続の地形の変更。changes = [(x, y, 新しい地形の名前)]。富士山の出生圏が 1 割以上減る変更は入れない。
    実際に変えたマスの数を返す。前後・理由・災害 ID・世界時刻を記録し、map_revision を上げる。"""
    w, c = s.world, state(s)
    want = [(int(x), int(y), T[n]) for x, y, n in changes if 0 <= x < w.w and 0 <= y < w.h and w.terrain[y, x] != T[n]]
    if not want:
        return 0
    fx, fy = w.fuji
    want = [(x, y, t) for x, y, t in want if not (abs(x - fx) <= 2 and abs(y - fy) <= 2)]   # 富士山の足もとは変えない
    if not want:
        return 0
    reach0 = int((s.comp == s.fuji_comp).sum())
    old = {(x, y): int(w.terrain[y, x]) for x, y, _ in want}
    for x, y, t in want:
        w.terrain[y, x] = t
    s.endtimes._refresh_terrain()                           # 歩ける・コスト・食料・魔力・海岸・港・航路を作り直す（期末と同じ処理）
    fy0, fx0 = w.fuji[1], w.fuji[0]
    s.fuji_comp = s.comp[fy0, fx0]
    if int((s.comp == s.fuji_comp).sum()) < reach0 * 0.9:     # 出生圏が大きく切れるなら取り消す
        for x, y, t in want:
            w.terrain[y, x] = old[(x, y)]
        s.endtimes._refresh_terrain()
        s.fuji_comp = s.comp[fy0, fx0]
        return 0
    s.reach = np.argwhere(s.comp == s.fuji_comp)
    from .config import TERRAINS
    log = c["terrain_log"]
    for x, y, t in want:
        if len(log) < LOG_MAX * 20:
            log.append({"id": cid, "t": int(s.t), "x": x, "y": y, "from": TERRAINS[old[(x, y)]], "to": TERRAINS[t], "why": reason})
    c["map_revision"] += 1
    return len(want)


# ---------- 進行 ----------

def _cid(s) -> str:
    return f"WC-{s.seed}-S{s.season}"


def _new_record(s, pick: dict, L: float) -> dict:
    rng = _rng(s, "when")
    at = float(rng.uniform(AT_MIN, AT_MAX) * L)
    return {"id": _cid(s), "season": int(s.season), "state": "予約", "kind": pick["kind"], "at": at, "x": pick["plan"]["x"],
            "y": pick["plan"]["y"], "tried": pick["tried"], "seed": int(rng.integers(1 << 30)), "effects": {}, "result": None,
            "t_warn": None, "t_start": None, "t_end": None, "pending_terrain": 0}


def step(s) -> None:
    """毎 tick 呼ぶ。この期の枠は 1 件だけ（記録があれば再抽選しない）。失敗しても世界は止めない（呼び出し側で捕捉）。"""
    if not enabled(s):
        return
    c = state(s)
    rec = record(s)
    L = FIXED["season_hours"] * 3600
    if rec is None:
        if s.t < AT_MIN * L - 3600 or s.endtimes.phase != "平時":
            return                                         # 抽選は発生の 1 時間前ごろから（文明が育ってから適地を確かめる）
        pick = choose(s)
        if pick is None:
            if s.t >= AT_MAX * L:                          # 適地がなく期限も来た: 未発生を明示して枠を閉じる
                c["records"][str(s.season)] = {"id": _cid(s), "season": int(s.season), "state": "終了", "kind": None,
                                                "result": "成立する災害が無く未発生", "effects": {}}
            return
        rec = c["records"][str(s.season)] = _new_record(s, pick, L)
        rec["at"] = max(rec["at"], s.t + WARN_S + 60)      # 予告の時間を必ず確保
        return
    st = rec["state"]
    if st == "終了" or rec.get("kind") is None:
        return
    if st == "予約" and s.t >= rec["at"] - WARN_S:
        plan = PLANNERS[rec["kind"]](s, _rng(s, "plan-" + rec["kind"]))   # 予告の直前にもう一度成立を確かめる
        if plan:
            rec["x"], rec["y"] = plan["x"], plan["y"]
        rec["state"], rec["t_warn"] = "予告", int(s.t)
        s.event(f"空と海が騒がしい。{int(max(1, (rec['at'] - s.t) // 60))}分ほどで「{rec['kind']}」が起こると神託が下った", level=3,
                x=rec["x"], y=rec["y"], crisis=rec["id"])
        return
    if st == "予告" and s.t >= rec["at"]:
        rec["state"], rec["t_start"] = "発生", int(s.t)
        _START[rec["kind"]](s, rec)
        return
    if st in ("発生", "進行中"):
        rec["state"] = "進行中"
        if _TICK[rec["kind"]](s, rec):
            _finish(s, rec)


def _finish(s, rec) -> None:
    c = state(s)
    rec["state"], rec["t_end"] = "終了", int(s.t)
    c["history"].append({"season": rec["season"], "kind": rec["kind"], "id": rec["id"], "t": rec["t_start"], "x": rec["x"], "y": rec["y"]})
    s.event(f"「{rec['kind']}」が収まった（{rec['result']}）", level=3, x=rec["x"], y=rec["y"], crisis=rec["id"])


def _hurt_settlement(s, rec, st, hit: float, cause: str) -> tuple[int, int, int]:
    """集落への被害（家・倉・人）を実際の状態に反映する。hit = 0〜1 の強さ。(家, 死者, 食料) を返す。"""
    lost = int(st["houses"] * hit * 0.5)
    st["houses"] -= lost
    s.settle.stats["houses_lost"] += lost
    gone = float(st["store"]) * hit * 0.3
    st["store"] -= gone
    s.settle.stats["spoiled"] = s.settle.stats.get("spoiled", 0.0) + gone
    mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
    die = mem[_rng(s, f"die-{rec['kind']}-{st['id']}").random(mem.size) < hit * 0.05]
    if die.size:
        s.alive[die] = False
        s.mark_dead(die, 7)
    return lost, int(die.size), int(gone)


def _sum_effects(rec, **kw) -> None:
    e = rec["effects"]
    for k, v in kw.items():
        e[k] = e.get(k, 0) + v


# ---------- 隕石落下 ----------

def _meteor_start(s, rec) -> None:
    from .magic import ORES
    x, y, cid = rec["x"], rec["y"], rec["id"]
    ch = []
    for dy in range(-CRATER_R, CRATER_R + 1):
        for dx in range(-CRATER_R, CRATER_R + 1):
            d = (dx * dx + dy * dy) ** 0.5
            if d <= 1.5:
                ch.append((x + dx, y + dy, "沼地"))         # 窪地（水のたまる底）
            elif d <= CRATER_R:
                ch.append((x + dx, y + dy, "山岳"))         # 盛り上がった縁
    n = apply_terrain(s, ch, cid, "隕石の衝突（クレーター）")
    mag = s.magic
    dp = {"id": len(mag.deposits), "x": x, "y": y, "kind": ORES[-1], "amount": METEOR_ORE, "state": "未発見", "origin": "隕石", "crisis": cid}
    mag.deposits.append(dp)
    mag.ore_initial += METEOR_ORE                             # 外部から届いた有限の資源（台帳 ore_ground が釣り合う）
    state(s)["ledger"]["ore_in"] += METEOR_ORE
    rec["effects"].update(crater_tiles=n, ore_in=METEOR_ORE, houses_lost=0, deaths=0, food_lost=0, hit_settlements=0)
    s.event(f"空から隕石が落ちた！衝撃でクレーターができ、まれな鉱石（{ORES[-1]}）が地中に残った", level=3, x=x, y=y, crisis=cid)
    for st in s.settle.list:
        if not st["alive"]:
            continue
        d = abs(st["x"] - x) + abs(st["y"] - y)
        if d > BLAST_R:
            continue
        hit = float(np.clip(1.2 - d / BLAST_R, 0.1, 1.0))
        h, die, food = _hurt_settlement(s, rec, st, hit, "隕石")
        _sum_effects(rec, houses_lost=h, deaths=die, food_lost=food, hit_settlements=1)
        s.event(f"隕石の衝撃波が{st['name']}を襲った（家 {h} 軒・死者 {die} 人）", level=2, settlement=st["id"], x=st["x"], y=st["y"], crisis=cid)
    rec["phase_t"] = int(s.t)


def _meteor_tick(s, rec) -> bool:
    if s.t - rec["phase_t"] < 1800:                         # 30 分は「衝突後の混乱」として残す（配信の見せ場・復興）
        return False
    e = rec["effects"]
    rec["result"] = f"家 {e.get('houses_lost', 0)} 軒・死者 {e.get('deaths', 0)} 人・隕鉄 {int(METEOR_ORE)} が地中に残った"
    return True


# ---------- 大津波 ----------

def _tsunami_start(s, rec) -> None:
    w = s.world
    x, y = rec["x"], rec["y"]
    # 波の来る向き: 海岸の点から、いちばん近い海の方向の反対（内陸へ）
    best, vec = 99, (0, 0)
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        for k in range(1, 12):
            xx, yy = x + dx * k, y + dy * k
            if not (0 <= xx < w.w and 0 <= yy < w.h) or not w.walkable[yy, xx]:
                if k < best:
                    best, vec = k, (-dx, -dy)
                break
    rec["wave"] = {"dir": list(vec), "front": 0, "flooded": []}
    s.event("海が引いた。沖から大津波が迫っている！", level=3, x=x, y=y, crisis=rec["id"])
    rec["effects"].update(flooded_tiles=0, houses_lost=0, deaths=0, food_lost=0, hit_settlements=0, sunk_tiles=0)
    rec["phase_t"] = int(s.t)
    rec["hit"] = []


def _tsunami_tick(s, rec) -> bool:
    """10 分ごとに波が内陸へ進む。標高が低いほど・海岸に近いほど被害が大きい。波が届いた集落は被害を受ける。
    浸水は一時的（rec['wave']['flooded'] の描画用）。永久に海になるのは、波が最も強く通った沿岸の低地の一部だけ。"""
    w = s.world
    if s.t - rec["phase_t"] < 600:
        return False
    rec["phase_t"] = int(s.t)
    wv = rec["wave"]
    wv["front"] += WAVE_SPEED
    dx, dy = wv["dir"]
    x0, y0 = rec["x"], rec["y"]
    fl = set(map(tuple, wv["flooded"]))
    for k in range(wv["front"] - WAVE_SPEED, wv["front"]):
        for off in range(-8, 9):                           # 海岸に沿って幅 17 マスの波
            px, py = (x0 + dx * k + (off if dx == 0 else 0)), (y0 + dy * k + (off if dy == 0 else 0))
            if 0 <= px < w.w and 0 <= py < w.h and w.walkable[py, px] and w.elev[py, px] < 0.45 + 0.02 * (WAVE_REACH - k):
                fl.add((px, py))
    wv["flooded"] = sorted(fl)
    rec["effects"]["flooded_tiles"] = len(fl)
    for st in s.settle.list:
        key = (st["x"], st["y"])
        if st["alive"] and key in fl and st["id"] not in rec.setdefault("hit", []):
            rec["hit"].append(st["id"])
            hit = float(np.clip(1.0 - w.elev[st["y"], st["x"]], 0.3, 0.9))
            h, die, food = _hurt_settlement(s, rec, st, hit, "津波")
            _sum_effects(rec, houses_lost=h, deaths=die, food_lost=food, hit_settlements=1)
            s.event(f"大津波が{st['name']}を飲み込んだ（家 {h} 軒・死者 {die} 人）", level=2, settlement=st["id"], x=st["x"], y=st["y"], crisis=rec["id"])
    if wv["front"] < WAVE_REACH:
        return False
    sunk = _sink_low_coast(s, rec, fl)
    rec["effects"]["sunk_tiles"] = sunk
    wv["flooded"] = []                                      # 水が引く（一時の浸水は消える）
    rec["result"] = (f"浸水 {rec['effects']['flooded_tiles']} マス・家 {rec['effects']['houses_lost']} 軒・死者 {rec['effects']['deaths']} 人・"
                     f"永久に海になった {sunk} マス")
    return True


def _sink_low_coast(s, rec, fl) -> int:
    """浸水したうち、海岸に接する低地で、人も集落もない所だけが永久に海になる（上限 SINK_MAX）。"""
    w = s.world
    occupied = {(int(s.x[i]), int(s.y[i])) for i in np.nonzero(s.alive[: s.n])[0]}
    occupied |= {(st["x"], st["y"]) for st in s.settle.list if st["alive"]}
    occupied |= {(int(d["x"]), int(d["y"])) for d in s.dungeons.list}
    occupied |= {(int(m["x"]), int(m["y"])) for m in s.monsters.alive_list()}
    coast = {(int(c[1]), int(c[0])) for c in _coast_cells(s)}
    cand = sorted((p for p in fl if p in coast and p not in occupied and w.elev[p[1], p[0]] < 0.3),
                  key=lambda p: (w.elev[p[1], p[0]], p))[:SINK_MAX]
    return apply_terrain(s, [(x, y, "海洋") for x, y in cand], rec["id"], "大津波による地盤沈下（沿岸の低地が海へ）")


_START = {"隕石落下": _meteor_start, "大津波": _tsunami_start}
_TICK = {"隕石落下": _meteor_tick, "大津波": _tsunami_tick}


def public(s) -> dict:
    """配信画面・博物館に出す実データ（偽の値は入れない）。"""
    c = state(s)
    rec = record(s)
    out = {"enabled": enabled(s), "map_revision": c["map_revision"], "implemented": IMPLEMENTED, "pending_kinds": [k for k in ALL_KINDS if k not in IMPLEMENTED],
           "history": c["history"][-10:], "ledger": c["ledger"]}
    if rec and rec.get("kind") and rec["state"] == "予約":            # 1/2 プロデューサー指示: 予約の時点から画面に予兆（種類と発生の予定時刻だけ。場所は予告から）
        out["current"] = {"id": rec.get("id"), "state": "予約", "kind": rec["kind"], "at": rec.get("at")}
    if rec and rec.get("kind") and rec["state"] in ("予告", "発生", "進行中", "終了"):
        r = {k: rec.get(k) for k in ("id", "state", "kind", "at", "x", "y", "t_warn", "t_start", "t_end", "effects", "result")}
        if rec.get("wave") and rec["state"] != "終了":
            r["wave"] = {"dir": rec["wave"]["dir"], "front": rec["wave"]["front"], "flooded": rec["wave"]["flooded"][:600]}
        out["current"] = r
    return out
