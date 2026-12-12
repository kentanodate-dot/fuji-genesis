"""海洋（SPEC: 海陸比・世界マップ・交通と物流の船/港/海上交易・海洋資源/魔物）。

陸路は今のまま「陸続き」だけ。海を渡れるのは、港・船・造船の技術・船員・食料の備えがそろい、海の上だけを通る航路がある時だけ。
- 魚: 海の地域（16×16 マス）ごとの数。増える（収容力まで）・隣の海へ少し移る・獲られる・海の魔物に食べられる
- 漁業（技術「漁業」）: 海に面した集落の漁師が近くの海で魚を獲り、倉に入れる（魚 1 → 食料 1.5）
- 造船（技術「造船」＝漁業＋石材加工）: 港（木材 30）と船（木材 20）。船は 1 隻ずつ ID を持つ。
  集落が持てる船は 4 隻まで（建造の制約）。港に泊められる船は 8 隻まで（入港の制約。満ちていれば沖で待つ）
- 航路: 海だけのマス（4×4 マスがすべて海）をたどる最短の道（陸を横切らない）。道がなければ出ない（到達できない港）
- 船員: 実在の住民（大人・けがのない人。漁師が先）3〜5 人が乗る。乗っている間は陸の行動（採食・移動・仕事・所属）をしない
- 備え: 出航の時に、船員の食事の分 ×（日数＋2 割）の食料を倉から積む。航海の 10 分ごとに実際に食べて減る。
  尽きれば船員は飢える。不死族は食べず、自分の魔力を使う（peoples）。着いた時の残りは着いた港の倉へ
- 交易: 積み荷（食料・木材・道具）は倉の実在庫から。物流（logistics）の荷として「輸送中」に入り、市場の代金・税・輸送の損失・
  戦争の押収の仕組みに乗る（両方に同じ通貨があれば、着いた港の市場が代金を払う。なければ物々交換と同じく代金なし）
- 帰港: 荷を降ろした船は、船員を乗せて母港へ戻る。母港がなくなっていれば着いた港に残る（船員はその集落に加わる）
- 移住: 混み合うか飢えた港の集落は、別の陸地の空いた海岸へ人を送る（乗れるのは 20 人まで）。
  上陸できなければ母港へ戻る。戻れなければ近くの港か海岸を探し、どこにも着けなければ難破する（記録する）
- 危険: 嵐（10 分ごと 1%）、船のいる海の地域の海の魔物。沈むと船・荷・乗っていた人を失う（死因「海難」）
- 地形の変化（終焉の噴火・地震）: 海岸・深い海・魚の収容力・航路・港を作り直す。海岸でなくなった港は失われ、泊まっていた船も失う
検算: 魚「今の数 = 最初 + 生まれた − 獲った − 魔物に食べられた − 失われた」、船「作った = 今ある（港・航海中） + 失った」
"""
from __future__ import annotations

from collections import deque

import numpy as np

from . import growth as G
from .ecology import CELL
from .world import T

T_FISHING, T_SHIPS = 23, 24
PORT_WOOD, SHIP_WOOD = 30.0, 20.0
MAX_SHIPS = 4                 # 集落が持てる船（建造の制約）
DOCK_MAX = 8                  # 港に泊められる船（入港の制約）
SHIP_CAP = 60.0               # 積み荷
BERTHS = 20                   # 乗れる人
CREW_MIN, CREW_MAX = 3, 5
SEA_SPEED = 12.0              # 10 分で進むマス
STORM_P = 0.01
FISH_K = 400.0                # 海の地域 1 つの魚の収容力（海の割合で減る）
FISH_DRIFT = 0.02             # 10 分ごとに隣の海の地域へ移る割合（多い所から少ない所へ）
NAV = 4                       # 航路の格子（4×4 マス）
SEA_LOSS = 0.2                # 海上の荷の損失（陸路の何倍か）
WAIT_MAX = 3                  # 港が満ちている時に沖で待つ回数


class Ocean:
    def __init__(self, sim):
        self.sim = sim
        w = sim.world
        self.R = w.h // CELL
        self.ships: list[dict] = []
        self.voyages: list[dict] = []
        self.voyage_log: list[dict] = []                           # 終わった航海の記録（歴史ファイルへ）
        self.sailor_returns: dict[int, int] = {}
        self.ships_built = 0
        self.stats = {"fish_born": 0.0, "fish_caught": 0.0, "fish_eaten": 0.0, "fish_lost": 0.0, "ships_lost": 0, "storms": 0,
                      "sea_attacks": 0, "voyages": 0, "arrived": 0, "colonies": 0, "colonists": 0, "drowned": 0, "ports": 0,
                      "ports_lost": 0, "ship_wood": 0.0, "port_wood": 0.0, "supplies": 0.0, "supplies_eaten": 0.0,
                      "supplies_returned": 0.0, "cargo_lost": 0.0, "unreachable": 0, "landing_failed": 0, "returned": 0,
                      "stranded": 0, "wrecked": 0, "dock_wait": 0, "trade_paid": 0.0}
        self._terrain()
        self.fish = self.K * 0.7
        self.fish_initial = float(self.fish.sum())

    # ---------- 地形（作り直せる） ----------
    def _terrain(self):
        """海岸・深い海・魚の収容力・航路の格子を地形から作る（地形が変わったら refresh で作り直す）。"""
        w = self.sim.world
        R = self.R
        sea = (~w.walkable).reshape(R, CELL, R, CELL).mean(axis=(1, 3))
        self._coast = self._coastline()
        near = self._coast.reshape(R, CELL, R, CELL).mean(axis=(1, 3))
        self.K = sea * FISH_K * (0.5 + 2.0 * np.minimum(1.0, near * 8))      # 浅い海（海岸の近く）ほど魚が多い
        self.deep = (sea > 0.9) & (near == 0)                                    # 海岸から遠い深い海
        n = w.h // NAV
        self.nav = (~w.walkable).reshape(n, NAV, n, NAV).all(axis=(1, 3))      # 4×4 マスがすべて海の所だけ通れる
        self._routes: dict = {}

    def refresh(self):
        """地形の変化の後: 海岸・収容力・航路を作り直し、収容力を超えた魚は失われる（記録）。海岸でなくなった港は失われる。"""
        s = self.sim
        self._terrain()
        lost = np.maximum(0.0, self.fish - self.K)
        self.fish -= lost
        self.stats["fish_lost"] += float(lost.sum())
        for st in s.settle.list:
            st.pop("coast_cell", None)
            if st.get("port") and (not st["alive"] or self.coastal(st) is None):
                self._lose_port(st, "地形が変わり海岸でなくなった")
        for v in self.voyages:
            v["path"] = None                                   # 航路は次の回に今の位置から引き直す

    def _lose_port(self, st, why):
        s = self.sim
        st["port"] = False
        self.stats["ports_lost"] += 1
        for sh in self.docked(st):
            self._ship_lost(sh, f"港が失われた（{why}）")
        s.event(f"{st['name']}の港が失われた（{why}）", settlement=st["id"])

    def _coastline(self):
        w = self.sim.world
        land = w.walkable
        c = np.zeros_like(land)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            c |= np.roll(np.roll(~land, dy, 0), dx, 1)
        return land & c

    # ---------- 集落と海 ----------
    def coastal(self, st):
        """集落の土地に海岸があれば、その海岸のマス（なければ None）。"""
        r = st.get("radius", 6)
        y0, y1, x0, x1 = max(0, st["y"] - r), st["y"] + r + 1, max(0, st["x"] - r), st["x"] + r + 1
        if "coast_cell" not in st:
            pts = np.argwhere(self._coast[y0:y1, x0:x1])
            st["coast_cell"] = (int(pts[0][0] + y0), int(pts[0][1] + x0)) if len(pts) else None
        return st["coast_cell"]

    def pt(self, st):
        """港の位置（海岸のマス。なければ集落の中心）を (x, y) で。"""
        c = self.coastal(st)
        return (c[1], c[0]) if c else (st["x"], st["y"])

    def owned(self, st):
        return [sh for sh in self.ships if sh["alive"] and sh["home"] == st["id"]]

    def docked(self, st):
        return [sh for sh in self.ships if sh["alive"] and sh["at"] == st["id"]]

    def step(self):
        self._fish_grow()
        self._fish_drift()
        self._sea_monsters()
        from .tech import has
        for st in self.sim.settle.list:
            if not st["alive"]:
                if st.get("port"):
                    self._lose_port(st, "集落がなくなった")
                continue
            if self.coastal(st) is None:
                continue
            if has(st, T_FISHING):
                self._fishing(st)
            if has(st, T_SHIPS):
                self._shipyard(st)
                self._send(st)
        self._sail()

    # ---------- 魚と海の魔物 ----------
    def _sea_monsters(self):
        """海の魔物（大海蛇）: 魔力の濃い海岸の沖で、海岸の魔力を使って生まれる。海の上だけを動き、魚を食べる（ocean が食事、monsters が寿命・飢え）。"""
        s, w = self.sim, self.sim.world
        M = s.monsters
        if s.rng.random() < 0.05 and len(M.alive_list()) < 300:
            y, x = (int(v) for v in s.rng.integers(0, w.h, 2))
            if self._coast[y, x]:
                r = 4
                a = (max(0, y - r), y + r + 1, max(0, x - r), x + r + 1)
                here = float(s.magic.mana[a[0]:a[1], a[2]:a[3]].sum())
                need = 300.0
                sea = [(y + dy, x + dx) for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1))
                       if 0 <= y + dy < w.h and 0 <= x + dx < w.w and not w.walkable[y + dy, x + dx]]
                if here >= need * 1.5 and sea and s.rng.random() < 0.1:
                    s.magic.mana[a[0]:a[1], a[2]:a[3]] *= 1 - need / here
                    s.magic.stats["mana_used"] += need
                    sy, sx = sea[0]
                    m = M.new("大海蛇", sx, sy)
                    m["sea"] = True
                    m["comp"] = -2
                    M.stats["spawned"] += 1
                    s.event(f"大海蛇（#{m['id']}）が海に現れた", monster=m["id"])
        for m in M.alive_list():
            if not m.get("sea"):
                continue
            for _ in range(3):                                   # 海の上だけを動く
                y = int(np.clip(m["y"] + s.rng.integers(-3, 4), 0, w.h - 1))
                x = int(np.clip(m["x"] + s.rng.integers(-3, 4), 0, w.w - 1))
                if not w.walkable[y, x]:
                    m["x"], m["y"] = x, y
                    break
            ry, rx = m["y"] // CELL, m["x"] // CELL
            eat = min(self.fish[ry, rx], 2.0)                    # 魚を食べる
            self.fish[ry, rx] -= eat
            self.stats["fish_eaten"] += eat
            m["hungry"] = eat < 1.0

    def _fish_grow(self):
        b = self.fish * 0.03 * np.clip(1 - self.fish / np.maximum(self.K, 1e-9), 0, 1)
        self.fish += b
        self.stats["fish_born"] += float(b.sum())

    def _fish_drift(self):
        """魚は隣の海の地域へ少し移る（密度の高い所から低い所へ。総数は変わらない）。"""
        K = self.K
        sea = K > 1e-9
        dens = np.where(sea, self.fish / np.maximum(K, 1e-9), 0.0)
        flow = np.zeros_like(self.fish)
        for ax, sh in ((0, 1), (0, -1), (1, 1), (1, -1)):
            nd = np.roll(dens, sh, ax)
            ns = np.roll(sea, sh, ax)
            edge = np.zeros_like(sea)
            if ax == 0:
                edge[0 if sh == 1 else -1, :] = True
            else:
                edge[:, 0 if sh == 1 else -1] = True
            ok = sea & ns & ~edge & (dens > nd)
            out = np.where(ok, self.fish * FISH_DRIFT * (dens - nd) / np.maximum(dens, 1e-9) / 4, 0.0)
            flow -= out
            flow += np.roll(out, -sh, ax)                        # 受け取る側（端をまたがない: edge で止めている）
        self.fish = np.maximum(0.0, self.fish + flow)

    def _fishing(self, st):
        s = self.sim
        cy, cx = self.coastal(st)
        ry, rx = cy // CELL, cx // CELL
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & (s.job[: s.n] == G.J_FISHER) & ~s.aboard[: s.n])[0]
        if mem.size == 0:
            return
        best = None
        for dy in (-1, 0, 1):                                  # 近くの海の地域から一番魚の多い所で
            for dx in (-1, 0, 1):
                y, x = ry + dy, rx + dx
                if 0 <= y < self.R and 0 <= x < self.R and (best is None or self.fish[y, x] > self.fish[best]):
                    best = (y, x)
        avail = self.fish[best]
        catch = min(avail, mem.size * 0.6 * avail / (avail + 50))
        self.fish[best] -= catch
        self.stats["fish_caught"] += catch
        food = catch * 1.5
        st["store"] += food
        s.settle.stats["stored"] += food                       # 倉に入った食料（検算に入る）
        s.gain(mem, G.F_PROD, 1.0)

    # ---------- 港と船 ----------
    def _shipyard(self, st):
        s = self.sim
        if not st.get("port") and st["wood"] >= PORT_WOOD + 5:
            st["wood"] -= PORT_WOOD
            st["port"] = True
            st["port_id"] = f"S{s.season}-PT{st['id']}"
            self.stats["ports"] += 1
            self.stats["port_wood"] += PORT_WOOD
            s.event(f"{st['name']}に港ができた", settlement=st["id"], port=st["port_id"])
        if st.get("port") and len(self.owned(st)) < MAX_SHIPS and len(self.docked(st)) < DOCK_MAX and st["wood"] >= SHIP_WOOD + 5:
            st["wood"] -= SHIP_WOOD
            sh = {"id": f"S{s.season}-SH{self.ships_built}", "home": st["id"], "at": st["id"], "alive": True, "built_t": s.t,
                  "x": st["x"], "y": st["y"], "history": [(s.t, f"{st['name']}で作られた")]}
            self.ships.append(sh)
            self.ships_built += 1
            self.stats["ship_wood"] += SHIP_WOOD
            if self.ships_built == 1:
                s.event(level=3, text=f"世界で初めて海を渡れる船が{st['name']}で作られた", settlement=st["id"], ship=sh["id"])

    def _ports(self):
        return [st for st in self.sim.settle.list if st["alive"] and st.get("port")]

    # ---------- 航路 ----------
    def _nav_start(self, x, y):
        """(x, y) に近い、通れる海の格子（なければ None）。"""
        n = self.nav.shape[0]
        gy, gx = min(n - 1, y // NAV), min(n - 1, x // NAV)
        for r in range(0, 9):
            ys, xs = np.mgrid[max(0, gy - r):min(n, gy + r + 1), max(0, gx - r):min(n, gx + r + 1)]
            ok = self.nav[ys, xs]
            if ok.any():
                d = np.abs(ys - gy) + np.abs(xs - gx)
                d = np.where(ok, d, 10 ** 6)
                k = int(np.argmin(d))
                return int(ys.flat[k]), int(xs.flat[k])
        return None

    def route(self, a, b):
        """a から b への海の上だけの道（4×4 マスの格子の列）。なければ None。"""
        s0, g = self._nav_start(a[0], a[1]), self._nav_start(b[0], b[1])
        if s0 is None or g is None:
            return None
        key = (s0, g)
        if key in self._routes:
            return self._routes[key]
        n = self.nav.shape[0]
        prev = {s0: None}
        q = deque([s0])
        while q:
            c = q.popleft()
            if c == g:
                break
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                y, x = c[0] + dy, c[1] + dx
                if 0 <= y < n and 0 <= x < n and self.nav[y, x] and (y, x) not in prev:
                    prev[(y, x)] = c
                    q.append((y, x))
        if g not in prev:
            self._routes[key] = None
            return None
        path, c = [], g
        while c is not None:
            path.append(c)
            c = prev[c]
        path.reverse()
        self._routes[key] = path
        return path

    # ---------- 出航 ----------
    def _send(self, st):
        """港から船を出す: 混み合うか飢えていれば島への移住、そうでなければ別の陸地の港への交易（余った物）。"""
        s = self.sim
        ships = [sh for sh in self.docked(st) if sh["home"] == st["id"]]
        if not ships or s.rng.random() > 0.1:
            return
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & ~s.aboard[: s.n])[0]
        crowded = mem.size > s.settle.rooms(st) * 1.2 or st.get("hungry_checks", 0) > 0
        if crowded and mem.size >= 12:
            self._colonize(st, mem, ships[0])
            return
        here = s.comp[st["y"], st["x"]]
        others = [p for p in self._ports() if p is not st and s.comp[p["y"], p["x"]] != here]
        if not others:                                             # 沿岸航路: 同じ陸地でも、海路が陸路よりずっと近い港へ
            for p in self._ports():
                if p is st or s.comp[p["y"], p["x"]] != here:
                    continue
                path = self.route(self.pt(st), self.pt(p))
                if path is not None and len(path) * NAV < 0.7 * (abs(p["x"] - st["x"]) + abs(p["y"] - st["y"])) + 40:
                    others.append(p)
            if others:
                self.stats["coastal"] = self.stats.get("coastal", 0) + 1
        if not others:
            return
        dst = others[int(s.rng.integers(len(others)))]
        good, qty = self._cargo(st)
        if qty < 5:
            return
        crew = self._crew(st, mem)
        if crew is None:
            return
        self._launch(st, ships[0], self.pt(dst), dst, crew, "交易", cargo=(good, qty))

    def _cargo(self, st):
        """余っている物（倉の実在庫から）。食料は必要な備蓄を超えた分、木材・道具は少し残して。"""
        spare = {"food": st["store"] - st.get("target", 0.0), "wood": st["wood"] - 60.0, "tools": st.get("tools", 0.0) - 5.0}
        good = max(spare, key=spare.get)
        return good, float(min(SHIP_CAP, max(0.0, spare[good])))

    def _crew(self, st, mem):
        s = self.sim
        ad = mem[s.adults(mem) & (s.hp[mem] >= 50) & (s.ug[mem] == 0)]   # 地下にいる人は船員にしない
        if ad.size < CREW_MIN + 2:                               # 集落に人を残す
            return None
        score = (s.job[ad] == G.J_FISHER) * 100 + s.ability[ad, G.F_PROD] + s.rng.random(ad.size)
        return ad[np.argsort(-score)][:CREW_MAX].astype(int)

    def _colonize(self, st, mem, ship):
        """別の陸地で、まだ誰も住んでいない海岸を探し、移り住む人（大人 6〜10 人と子、20 人まで）を船で送る。"""
        s, w = self.sim, self.sim.world
        here = s.comp[st["y"], st["x"]]
        cy, cx = self.coastal(st)
        for _ in range(30):
            y = int(np.clip(cy + s.rng.integers(-120, 121), 0, w.h - 1))
            x = int(np.clip(cx + s.rng.integers(-120, 121), 0, w.w - 1))
            if self._coast[y, x] and s.comp[y, x] != here and w.owner[y, x] < 0:
                break
        else:
            return
        adults = mem[s.adults(mem) & (s.hp[mem] >= 50)]
        go = adults[np.argsort(-s.curiosity[adults])][: int(s.rng.integers(6, 11))]
        kids = mem[~s.adults(mem) & np.isin(s.mother[mem], go)]
        people = np.concatenate([go, kids]).astype(int)[:BERTHS]
        if go.size < CREW_MIN:
            return
        self._launch(st, ship, (x, y), None, people, "移住")

    def _supplies(self, crew, days):
        from .sim import NEED
        from .config import PARAMS
        from .settle import CHECK_TICKS
        meals = PARAMS["hunger_per_tick"] * CHECK_TICKS / PARAMS["eat_amount"]       # 10 分で食べる回数
        per = float(NEED[self.sim.species[crew]].sum()) * meals
        return per, per * days * 1.2

    def _launch(self, st, ship, goal, dst, crew, kind, cargo=None):
        s = self.sim
        if kind == "交易" and dst is not None and s.finance.blocked(("m", dst["id"])):
            s.finance.stats["trade_stopped"] += 1               # 借りを延滞している港とは交易しない
            return False
        path = self.route(self.pt(st), goal)
        if path is None:
            self.stats["unreachable"] += 1                       # 海の上だけを通って行けない
            return False
        days = max(1, int(np.ceil(len(path) * NAV / SEA_SPEED)))
        per, need = self._supplies(crew, days * 2 if kind == "交易" else days)   # 交易は帰りの分も
        load = need + (cargo[1] if cargo and cargo[0] == "food" else 0.0)
        if st["store"] < load:
            return False
        st["store"] -= need                                      # 航海の備え（倉から出す。食べた分は shared に入る）
        s.settle.stats["shared"] += need
        self.stats["supplies"] += need
        sh_cargo = None
        if cargo:
            owner = self._owner(st, dst, cargo)
            sh_cargo = s.economy.log.ship(cargo[0], cargo[1], st, dst, owner, mode="船")
            if sh_cargo is None:
                st["store"] += need
                s.settle.stats["shared"] -= need
                self.stats["supplies"] -= need
                return False
        crew = np.asarray(crew, int)
        homes = s.settle.home[crew].copy()
        s.settle.home[crew] = -1                                 # 船の上（どの集落にも属さない。陸の行動をしない）
        s.aboard[crew] = True
        s.x[crew], s.y[crew] = st["x"], st["y"]
        ship["at"] = -1
        ship["history"].append((s.t, f"{st['name']}から{kind}に出た（{crew.size} 人）"))
        v = {"id": f"S{s.season}-V{self.stats['voyages']}", "ship": ship["id"], "src": st["id"], "dst": dst["id"] if dst else None,
             "goal": list(goal), "kind": kind, "crew": crew.tolist(), "homes": homes.tolist(), "supplies": need, "per": per,
             "cargo": sh_cargo, "path": path, "pos": 0, "t": s.t, "wait": 0, "leg": "往路", "crew0": int(crew.size),
             "good": cargo[0] if cargo else None, "qty": float(cargo[1]) if cargo else 0.0}
        self.voyages.append(v)
        self.stats["voyages"] += 1
        return True

    def _owner(self, src, dst, cargo):
        """荷の持ち主: 両方に同じ通貨の市場があれば港（市場）どうしの売買、なければ物々交換と同じ（代金なし）。"""
        if dst and src.get("econ", 0) >= 2 and dst.get("econ", 0) >= 2 and src.get("cur") == dst.get("cur") and src.get("price"):
            return {"kind": "port", "id": src["id"], "cost": cargo[1] * src["price"][cargo[0]], "cur": src["cur"]}
        return {"kind": "barter"}

    # ---------- 航海 ----------
    def _ship(self, sid):
        return next(sh for sh in self.ships if sh["id"] == sid)

    def _sail(self):
        s = self.sim
        keep = []
        for v in self.voyages:
            allc = np.array(v["crew"], int)
            if allc.size:
                s.aboard[allc[~s.alive[allc]]] = False          # 船の上で亡くなった人（寿命・飢え）は乗員から外す
            crew = allc[s.alive[allc]] if allc.size else allc
            v["crew"] = crew.tolist()
            self._eat(v, crew)
            if v["path"] is None:                                # 地形が変わった: 今の位置から引き直す
                if not self._reroute(v):
                    self._wreck(v, crew, "地形が変わり航路を失った")
                    continue
            ship = self._ship(v["ship"])
            v["pos"] = min(len(v["path"]) - 1, v["pos"] + max(1, int(SEA_SPEED // NAV)))
            gy, gx = v["path"][v["pos"]]
            ship["x"], ship["y"] = gx * NAV + NAV // 2, gy * NAV + NAV // 2
            s.x[crew], s.y[crew] = ship["x"], ship["y"]
            why = self._danger(ship)
            if why:
                self._sink(v, crew, why)
                continue
            if crew.size == 0:
                self._wreck(v, crew, "乗る人がいなくなった")
                continue
            if v["pos"] < len(v["path"]) - 1:
                keep.append(v)
                continue
            if self._arrive(v, crew):
                keep.append(v)                                   # 帰りの航海・沖で待つ・次の行き先へ
        for v in self.voyages:
            if not any(v is k for k in keep):
                self._log(v)
        self.voyages = keep

    def _log(self, v):
        sl = self.sim.settle.list
        self.voyage_log.append({"id": v["id"], "ship": v["ship"], "kind": v["kind"], "from": f"S{self.sim.season}-ST{v['src']}",
                                "to": f"S{self.sim.season}-ST{v['dst']}" if v.get("dst") is not None else None, "goal": v["goal"],
                                "t0": v["t"], "t1": self.sim.t, "result": v.get("result", "終了"), "crew": v.get("crew0", 0),
                                "good": v.get("good"), "qty": v.get("qty", 0.0),
                                "to_name": sl[v["dst"]]["name"] if v.get("dst") is not None else None})

    def _eat(self, v, crew):
        """備えの食料を実際に食べる。足りなければ食べられた人だけ（飢えは sim の空腹で進む）。"""
        s = self.sim
        from .config import PARAMS
        if crew.size == 0:
            return
        live = crew[s.species[crew] != 6]                        # 不死族は食べない（魔力: peoples）
        if live.size == 0:
            return
        from .sim import NEED
        meals = v["per"] / max(1e-9, float(NEED[s.species[live]].sum())) if v["per"] > 0 else 0.0
        need = NEED[s.species[live]] * meals
        ok = np.cumsum(need) <= v["supplies"] + 1e-9
        ate = float(need[ok].sum())
        v["supplies"] -= ate
        self.stats["supplies_eaten"] += ate
        s.hunger[live[ok]] = np.maximum(0.0, s.hunger[live[ok]] - PARAMS["eat_amount"] * meals)

    def _danger(self, ship):
        s = self.sim
        if s.rng.random() < STORM_P:
            self.stats["storms"] += 1
            return "嵐"
        reg = (ship["y"] // CELL, ship["x"] // CELL)
        for m in s.monsters.alive_list():
            if m.get("sea") and (m["y"] // CELL, m["x"] // CELL) == reg and s.rng.random() < 0.3:
                self.stats["sea_attacks"] += 1
                m["exp"] += 5
                return f"{m['kind']}（#{m['id']}）"
        return ""

    def _reroute(self, v):
        ship = self._ship(v["ship"])
        path = self.route((ship["x"], ship["y"]), tuple(v["goal"]))
        if path is None:
            return False
        v["path"], v["pos"] = path, 0
        return True

    def _cargo_lost(self, v):
        sh = v.get("cargo")
        if sh is None:
            return 0.0
        L = self.sim.economy.log
        if any(x is sh for x in L.ships):
            L.ships = [x for x in L.ships if x is not sh]
            L.stats[f"lost_{sh['good']}"] += sh["qty"]
            self.sim.economy.firms.arrive({**sh, "seized": True})   # 代金は払われない（持ち主の損失）
        v["cargo"] = None
        self.stats["cargo_lost"] += sh["qty"]
        return sh["qty"]

    def _ship_lost(self, ship, why):
        ship["alive"] = False
        ship["at"] = -1
        ship["lost"] = why
        ship["history"].append((self.sim.t, why))
        self.stats["ships_lost"] += 1

    def _sink(self, v, crew, why):
        """船を失う: 船・荷・乗っていた人が海に消える（すべて記録する）。残っていた備えも失う。"""
        s = self.sim
        self._cargo_lost(v)
        self.stats["supplies_eaten"] += v["supplies"]            # 失った備え（食料の収支では食べた扱い）
        v["supplies"] = 0.0
        self._ship_lost(self._ship(v["ship"]), f"{why}で沈んだ")
        v["result"] = f"沈没（{why}）"
        if crew.size:
            s.alive[crew] = False
            s.aboard[crew] = False
            s.mark_dead(crew, 9)
            self.stats["drowned"] += int(crew.size)
        src = s.settle.list[v["src"]]
        s.event(f"{src['name']}の船（{v['ship']}）が{why}で沈んだ（{v['kind']}・{crew.size} 人）", settlement=src["id"], ship=v["ship"])

    def _wreck(self, v, crew, why):
        """どこにも着けない: 難破（乗っている人がいれば海難）。"""
        self.stats["wrecked"] += 1
        self._sink(v, crew, f"難破（{why}）")

    def _dock(self, v, st, crew):
        """港に入る（満ちていれば沖で待つ）。入れたら船員はその集落に加わる・備えの残りは倉へ。"""
        s = self.sim
        if len(self.docked(st)) >= DOCK_MAX:
            v["wait"] += 1
            self.stats["dock_wait"] += 1
            return False
        ship = self._ship(v["ship"])
        ship["at"] = st["id"]
        ship["x"], ship["y"] = st["x"], st["y"]
        self._land(crew, st["id"], st["x"], st["y"])
        sr = self.__dict__.setdefault("sailor_returns", {})        # （古い保存にはない）
        for i in crew.tolist():                                    # 生きて帰った船乗り（称号「海の覇者」に使う）
            sr[i] = sr.get(i, 0) + 1
        left = v["supplies"]
        st["store"] += left
        s.settle.stats["shared"] -= left                         # 食べなかった備えを戻す（食料の収支）
        self.stats["supplies_returned"] += left
        v["supplies"] = 0.0
        return True

    def _land(self, crew, sid, x, y):
        s = self.sim
        s.aboard[crew] = False
        s.settle.home[crew] = sid
        s.x[crew], s.y[crew] = x, y
        s.tx[crew], s.ty[crew] = x, y

    def _arrive(self, v, crew) -> bool:
        """着いた。続く航海があれば True（keep）。"""
        s = self.sim
        sl = s.settle.list
        ship = self._ship(v["ship"])
        if v["leg"] == "帰路" or v["kind"] == "漂流":
            st = sl[v["dst"]]
            if not st["alive"] or not st.get("port"):
                return self._drift(v, crew)
            if not self._dock(v, st, crew):
                return v["wait"] <= WAIT_MAX or self._drift(v, crew)
            ship["home"] = st["id"]                              # 戻った（または引き取られた）港の船になる
            v["result"] = "帰港" if v["leg"] == "帰路" and v["kind"] != "漂流" else "別の港に入った"
            self.stats["returned"] += 1
            ship["history"].append((s.t, f"{st['name']}に入港した"))
            return False
        self.stats["arrived"] += 1
        if v["kind"] == "移住":
            x, y = v["goal"]
            st = s.settle.found_at(x, y, crew, why="海を渡った移住者") if s.world.walkable[y, x] else None
            if st is None:
                self.stats["landing_failed"] += 1
                s.event(f"{sl[v['src']]['name']}の移住船（{v['ship']}）は上陸できなかった", ship=v["ship"])
                return self._go_home(v, crew)
            self._land(crew, st["id"], x, y)
            st["port"], st["port_id"] = True, f"S{s.season}-PT{st['id']}"   # 乗ってきた船の泊まる所（港の設備はまだない）
            ship["home"], ship["at"] = st["id"], st["id"]
            st["store"] += v["supplies"]
            s.settle.stats["shared"] -= v["supplies"]
            self.stats["supplies_returned"] += v["supplies"]
            v["supplies"] = 0.0
            self.stats["colonies"] += 1
            v["result"] = "移住成功"
            self.stats["colonists"] += int(crew.size)
            ship["history"].append((s.t, f"移住者を運び{st['name']}を開いた"))
            s.event(f"{sl[v['src']]['name']}の人々が海を渡り、{st['name']}を開いた（{crew.size} 人）", settlement=st["id"], ship=v["ship"])
            return False
        dst = sl[v["dst"]]                                        # 交易
        sh = v.get("cargo")
        if not dst["alive"] or not dst.get("port"):
            self._cargo_lost(v)                                  # 着く港がない: 荷は失われる（記録）
            return self._go_home(v, crew)
        if sh is not None and any(x is sh for x in s.economy.log.ships):
            sh["left"] = 1                                       # 次の物流の処理で倉に入り、代金が精算される
        v["cargo"] = None
        ship["history"].append((s.t, f"{dst['name']}に荷を届けた"))
        s.language.on_trade(sl[v["src"]], dst, crew.tolist())
        return self._go_home(v, crew)

    def _go_home(self, v, crew) -> bool:
        s = self.sim
        home = s.settle.list[self._ship(v["ship"])["home"]]
        if not home["alive"] or not home.get("port"):
            return self._drift(v, crew)
        ship = self._ship(v["ship"])
        path = self.route((ship["x"], ship["y"]), self.pt(home))
        if path is None:
            return self._drift(v, crew)
        v.update(leg="帰路", dst=home["id"], goal=list(self.pt(home)), path=path, pos=0, wait=0)
        return True

    def _drift(self, v, crew) -> bool:
        """帰れない: 一番近い、行ける港へ向かう。どこにも行けなければ難破。"""
        s = self.sim
        ship = self._ship(v["ship"])
        best = None
        for p in self._ports():
            path = self.route((ship["x"], ship["y"]), self.pt(p))
            if path is not None and (best is None or len(path) < len(best[1])):
                best = (p, path)
        if best is None:
            self.stats["stranded"] += 1
            self._wreck(v, crew, "帰る港がない")
            return False
        p, path = best
        self.stats["stranded"] += 1
        v.update(kind="漂流" if v["kind"] != "交易" else v["kind"], leg="帰路", dst=p["id"], goal=list(self.pt(p)), path=path, pos=0, wait=0)
        ship["history"].append((s.t, f"母港に戻れず{p['name']}へ向かった"))
        return True

    # ---------- 終焉・引き継ぎ ----------
    def legacy(self, season):
        """全滅の時: 残っている船と港を記録し、港は遺跡（港跡）になる。航海中の船は漂流船として記録する。"""
        s = self.sim
        ships = [{"id": sh["id"], "home": s.settle.list[sh["home"]]["name"], "alive": sh["alive"], "lost": sh.get("lost"),
                  "at": s.settle.list[sh["at"]]["name"] if sh["at"] >= 0 else ("航海中" if sh["alive"] else None),
                  "history": sh["history"][-10:]} for sh in self.ships]
        ruins = []
        for st in s.settle.list:
            if st.get("port_id"):
                c = self.coastal(st) or (st["y"], st["x"])
                ruins.append({"id": f"S{season}-PR{st['id']}", "season": season, "name": f"{st['name']}の港跡", "x": int(c[1]), "y": int(c[0]),
                              "kind": "港跡", "books": 0, "houses": 0, "state": 0.4, "materials": PORT_WOOD * 0.2, "lang": st.get("lang"),
                              "decoded": 0.0, "found_by": None, "fate": None, "ships": [sh["id"] for sh in self.ships if sh["home"] == st["id"]]})
        return {"ships": ships, "voyages_at_end": len(self.voyages)}, ruins

    # ---------- 検算 ----------
    def audit(self) -> dict:
        ships = sum(1 for sh in self.ships if sh["alive"])
        sea = sum(1 for sh in self.ships if sh["alive"] and sh["at"] < 0)
        return {"fish": float(self.fish.sum()) - (self.fish_initial + self.stats["fish_born"] - self.stats["fish_caught"] - self.stats["fish_eaten"]
                                                  - self.stats["fish_lost"]),
                "ships": float(ships - (self.ships_built - self.stats["ships_lost"])),
                "ships_at_sea": float(sea - len(self.voyages)),           # 航海中の船 = 航海の数（船の所在の整合）
                "supplies": float(sum(v["supplies"] for v in self.voyages)) - (self.stats["supplies"] - self.stats["supplies_eaten"]
                                                                              - self.stats["supplies_returned"]),
                "aboard": float(int(self.sim.aboard[: self.sim.n][self.sim.alive[: self.sim.n]].sum())
                                - sum(int(self.sim.alive[v["crew"]].sum()) for v in self.voyages if v["crew"]))}   # 船の上の人 = 航海中の船員（二重所属なし）

    def audit_scale(self) -> dict:
        return {"fish": max(1.0, self.fish_initial + self.stats["fish_born"]), "ships": 1.0, "ships_at_sea": 1.0,
                "supplies": max(1.0, self.stats["supplies"]), "aboard": 1.0}

    def summary(self) -> dict:
        return {"魚": round(float(self.fish.sum())), "港": self.stats["ports"], "船": sum(1 for sh in self.ships if sh["alive"]),
                "航海中": len(self.voyages), "航海": self.stats["voyages"], "沈没": self.stats["ships_lost"], "島への移住": self.stats["colonies"],
                "上陸できず": self.stats["landing_failed"], "難破": self.stats["wrecked"], "行けない港": self.stats["unreachable"],
                "海で亡くなった": self.stats["drowned"], "漁獲": round(self.stats["fish_caught"])}
