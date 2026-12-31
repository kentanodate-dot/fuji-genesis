"""富士山の巨大な羊（2027-01-01 プロデューサー指示「1/1 の 12:00 に巨大な羊を富士山から召喚」）。

- 1/1 12:00（日本時間）に、富士山から「巨大な羊」が 1 体現れる（魔物として monsters に入る・1 回だけ。本体が止まっていても、後で動いた時に出す）
- 基本的に何もしない: 人を襲わない（襲撃の気の荒さ 0）。ただのデカい羊なので、街から街へゆっくり歩き、通った集落の家を踏み壊す
  （家の数と倉の食料が少し減る・人は踏まない）
- 踏まれた集落の国は討伐を決め、30 分ごとに討伐隊を出す: その国の大人（狩人・冒険者・戦いの得意な人から）＋同盟国の大人＋近くの冒険者。
  戦いは今までの個体戦闘（sim/combat.py）。羊も身を守るので、討伐隊にも死傷者が出る
- 倒した人は今までの仕組みで功績が入る（sim/legend.py の WEIGHT に「巨大な羊」60 → 英雄の基準 40 を超える）。倒れた時は事件に残る
- 状態は sim の属性 giant_sheep に持つ（保存でそのまま残る）
"""
from __future__ import annotations

import datetime as dt

import numpy as np

KIND = "巨大な羊"
JST = dt.timezone(dt.timedelta(hours=9))
SUMMON_AT = dt.datetime(2027, 1, 1, 12, 0, tzinfo=JST).timestamp()
WALK_S, MUSTER_S, CRUSH_GAP_S = 600, 1800, 3600
CRUSH_R = 3


def _now() -> float:
    import time
    return time.time()


def step(s, now: float | None = None) -> None:
    g = getattr(s, "giant_sheep", None)
    if g is None:
        g = s.giant_sheep = {"done": False, "id": None, "walk_t": 0, "muster_t": 0, "crushed": {}, "wanted": [], "target": None}
    if not g["done"]:
        if (now if now is not None else _now()) >= SUMMON_AT:
            _summon(s, g)
        return
    m = s.monsters.get(g["id"]) if g["id"] is not None else None
    if not m or not m["alive"]:
        return
    if s.t >= g["walk_t"]:
        g["walk_t"] = s.t + WALK_S
        _walk(s, g, m)
        _crush(s, g, m)
    if g["wanted"] and s.t >= g["muster_t"]:
        g["muster_t"] = s.t + MUSTER_S
        _muster(s, g, m)


def _summon(s, g) -> None:
    fx, fy = s.world.fuji
    m = s.monsters.new(KIND, fx, fy)
    m["special"], m["radius"], m["range"] = "giant", 60, 2
    s.monsters.stats["spawned"] += 1
    g["done"], g["id"], g["walk_t"] = True, m["id"], s.t + WALK_S
    s.event(f"富士山から巨大な羊（#{m['id']}）が現れた！ただのとても大きな羊で、街を踏み壊しながら歩いている", level=3, monster=m["id"],
            x=int(fx), y=int(fy))


def _path(s, m, tgt, limit: int = 60000) -> list[tuple[int, int]]:
    """羊の今の場所から集落までの陸の道（幅優先・同じ陸続きだけ）。見つからなければ空。"""
    from collections import deque
    sx, sy, tx, ty = m["x"], m["y"], tgt["x"], tgt["y"]
    prev = {(sx, sy): None}
    q = deque([(sx, sy)])
    W, H, walk, comp, c0 = s.world.w, s.world.h, s.world.walkable, s.comp, m.get("comp")
    while q and len(prev) < limit:
        x, y = q.popleft()
        if abs(x - tx) + abs(y - ty) <= 1:
            out = []
            while (x, y) != (sx, sy):
                out.append((x, y))
                x, y = prev[(x, y)]
            return out[::-1]
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < W and 0 <= ny < H and (nx, ny) not in prev and walk[ny, nx] and comp[ny, nx] == c0:
                prev[(nx, ny)] = (x, y)
                q.append((nx, ny))
    return []


def _walk(s, g, m) -> None:
    """集落から集落へ、陸の道をたどってゆっくり歩く（10 分に 2 マス）。着いたら次の集落（まだ踏んでいない国の集落へ向かいやすい）。"""
    alive = [st for st in s.settle.list if st["alive"] and s.comp[st["y"], st["x"]] == m.get("comp")]
    if not g.get("path"):
        cand = sorted((st for st in alive if st["id"] != g.get("target")), key=lambda st: abs(st["x"] - m["x"]) + abs(st["y"] - m["y"]))
        other = [st for st in cand if st.get("nation", -1) not in g["wanted"]]
        pool = (other[:3] if other and s.rng.random() < 0.6 else cand[:3])
        for _ in range(3):
            if not pool:
                return
            tgt = pool.pop(int(s.rng.integers(0, len(pool))))
            path = _path(s, m, tgt)
            if path:
                g["target"], g["path"] = tgt["id"], [list(p) for p in path]
                break
        else:
            return
    for _ in range(2):
        if not g["path"]:
            break
        x, y = g["path"].pop(0)
        m["x"], m["y"] = int(x), int(y)


def _crush(s, g, m) -> None:
    """集落の上を通ると家を踏み壊す（同じ集落は 1 時間に 1 回）。人は踏まない。踏まれた国は討伐を決める。"""
    for st in s.settle.list:
        if not st["alive"] or abs(st["x"] - m["x"]) + abs(st["y"] - m["y"]) > CRUSH_R:
            continue
        if s.t - g["crushed"].get(str(st["id"]), -1e9) < CRUSH_GAP_S:
            continue
        g["crushed"][str(st["id"])] = s.t
        houses = int(st.get("houses", 0))
        lost = min(houses, 10, max(1, houses // 8)) if houses else 0   # 一度に壊れるのは 1 割ほど・最大 10 軒
        st["houses"] = houses - lost
        food = float(st.get("store", 0.0)) * 0.1
        st["store"] = float(st.get("store", 0.0)) - food
        s.settle.stats["shared"] = s.settle.stats.get("shared", 0.0) + food   # 倉から出た食料（踏まれて駄目になった）
        s.event(f"巨大な羊が{st['name']}を踏み荒らした（家 {lost} 軒が壊れた）", level=2, settlement=st["id"], monster=m["id"], x=st["x"], y=st["y"])
        nat = st.get("nation", -1)
        if nat is not None and nat >= 0 and nat not in g["wanted"]:
            g["wanted"].append(nat)
            g["muster_t"] = min(g["muster_t"] or s.t, s.t + 60)
            nm = next((n["name"] for n in s.nations.list if n.get("id") == nat), None)
            if nm:
                s.event(f"{nm}が国をあげて巨大な羊の討伐を決めた", level=3, nation=nat, monster=m["id"], x=st["x"], y=st["y"])


def _allies(s, nat) -> list[int]:
    out = []
    rel = getattr(s.nations, "rel", None) or {}
    for k, r in rel.items():
        try:
            a, b = k if isinstance(k, tuple) else tuple(int(v) for v in str(k).split("-"))
        except (ValueError, TypeError):
            continue
        if nat in (a, b) and isinstance(r, dict) and r.get("treaty") == "同盟":
            out.append(b if a == nat else a)
    return out


def _muster(s, g, m) -> None:
    """討伐隊: 決めた国の大人（狩人・冒険者・戦いの得意な人から）最大 30 人＋同盟国から最大 15 人＋近くの冒険者 最大 10 人。"""
    from . import growth as G
    n = s.n
    alive = s.alive[:n] & s.adults(np.arange(n))
    home = s.settle.home[:n]
    st_nat = {st["id"]: st.get("nation", -1) for st in s.settle.list if st["alive"]}
    nat_of = np.array([st_nat.get(int(h), -1) for h in home])
    score = lambda idx: idx[np.argsort(-(np.isin(s.job[idx], [G.J_HUNTER, G.J_ADVENTURER])).astype(int) * 100 - s.ability[idx, G.F_COMBAT])]
    team, names = [], []
    for nat in g["wanted"]:
        idx = np.nonzero(alive & (nat_of == nat))[0]
        team += list(score(idx)[:30]) if idx.size else []
        for al in _allies(s, nat):
            idx = np.nonzero(alive & (nat_of == al))[0]
            if idx.size:
                team += list(score(idx)[:15])
                nm = next((x["name"] for x in s.nations.list if x.get("id") == al), None)
                if nm:
                    names.append(nm)
    near = np.nonzero(alive & (s.job[:n] == G.J_ADVENTURER) & (np.abs(s.x[:n] - m["x"]) + np.abs(s.y[:n] - m["y"]) <= 40))[0]
    team += list(near[:10])
    team = list(dict.fromkeys(int(i) for i in team))[:55]
    if not team:
        return
    C = s.combat
    st = next((x for x in s.settle.list if x["id"] == int(home[team[0]])), None)
    if st:
        s.equipment.arm(np.array(team), st)
    people = [C.person(i, st) for i in team]
    nat_names = [next((x["name"] for x in s.nations.list if x.get("id") == nat), "?") for nat in g["wanted"]]
    s.event(f"{'・'.join(nat_names)}{('と同盟国の' + '・'.join(names)) if names else ''}の討伐隊 {len(team)} 人が巨大な羊に挑んだ", level=2,
            monster=m["id"], x=int(m["x"]), y=int(m["y"]))
    C.battle(people, [C.monster(m)], (int(m["x"]), int(m["y"])), "hunt", names=("巨大な羊の討伐隊", KIND))
