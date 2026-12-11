"""海洋（SPEC: 海陸比・世界マップ・交通と物流の船/港/海上交易・海洋資源/魔物）。

陸路は今のまま「陸続き」だけ。海を渡れるのは、港・船・造船の技術・食料の備えがそろった時だけ。
- 魚: 海の地域（16×16 マス）ごとの数。増える（収容力まで）・獲られる・海の魔物に食べられる。獲りすぎれば減る
- 漁業（技術「漁業」）: 海に面した集落の漁師（職業）が近くの海で魚を獲り、倉に入れる（魚 1 → 食料 1.5）
- 造船（技術「造船」＝漁業＋石材加工）: 海に面した集落が港（木材 30）を作り、船（木材 20・最大 4 隻）を作る
- 航海: 港と港の間で、船が荷（食料・木材・道具）を運ぶ。距離で日数が決まり、食料を備えとして使う。
  嵐（10 分ごと 1%×日数）や、通る海の地域に海の魔物がいると、船・荷・船乗りを失うことがある（記録する）
- 移住と島への進出: 混み合うか飢えた港の集落は、船で別の陸地（島）の空いた海岸へ移り住み、新しい集落を作る
- 海の魔物: 魔力の濃い海で、海の魔力を使って生まれる（大海蛇）。魚を食べ、船を襲う
検算: 魚「今の数 = 最初 + 生まれた − 獲った − 魔物に食べられた」、船「作った = 今ある + 沈んだ」
"""
from __future__ import annotations

import numpy as np

from . import growth as G
from .ecology import CELL
from .world import T

T_FISHING, T_SHIPS = 23, 24
PORT_WOOD, SHIP_WOOD = 30.0, 20.0
MAX_SHIPS = 4
SHIP_CAP = 60.0
SEA_SPEED = 12.0              # 10 分で進むマス
STORM_P = 0.01
FISH_K = 400.0                # 海の地域 1 つの魚の収容力（海の割合で減る）


class Ocean:
    def __init__(self, sim):
        self.sim = sim
        w = sim.world
        R = w.h // CELL
        self.R = R
        sea = (~w.walkable).reshape(R, CELL, R, CELL).mean(axis=(1, 3))
        coast = self._coastline()
        near = coast.reshape(R, CELL, R, CELL).mean(axis=(1, 3))
        self.K = sea * FISH_K * (0.5 + 2.0 * np.minimum(1.0, near * 8))      # 浅い海（海岸の近く）ほど魚が多い
        self.deep = (sea > 0.9) & (near == 0)                                    # 海岸から遠い深い海
        self.fish = self.K * 0.7
        self.fish_initial = float(self.fish.sum())
        self.voyages: list[dict] = []
        self.ships_built = 0
        self.stats = {"fish_born": 0.0, "fish_caught": 0.0, "fish_eaten": 0.0, "ships_lost": 0, "storms": 0, "sea_attacks": 0,
                      "voyages": 0, "arrived": 0, "colonies": 0, "colonists": 0, "drowned": 0, "ports": 0, "ship_wood": 0.0,
                      "port_wood": 0.0, "supplies": 0.0, "cargo_lost": 0.0}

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
        w = self.sim.world
        r = st.get("radius", 6)
        y0, y1, x0, x1 = max(0, st["y"] - r), st["y"] + r + 1, max(0, st["x"] - r), st["x"] + r + 1
        if "coast_cell" not in st:
            sub = self._coastline()[y0:y1, x0:x1]
            pts = np.argwhere(sub)
            st["coast_cell"] = (int(pts[0][0] + y0), int(pts[0][1] + x0)) if len(pts) else None
        return st["coast_cell"]

    def step(self):
        self._fish_grow()
        self._sea_monsters()
        from .tech import has
        for st in self.sim.settle.list:
            if not st["alive"] or self.coastal(st) is None:
                continue
            if has(st, T_FISHING):
                self._fishing(st)
            if has(st, T_SHIPS):
                self._shipyard(st)
                self._send(st)
        self._sail()

    def _sea_monsters(self):
        """海の魔物（大海蛇）: 魔力の濃い海岸の沖で、海岸の魔力を使って生まれる。海の上だけを動き、魚を食べる。"""
        s, w = self.sim, self.sim.world
        M = s.monsters
        if s.rng.random() < 0.05 and len(M.alive_list()) < 300:
            coast = self._coastline()
            y, x = (int(v) for v in s.rng.integers(0, w.h, 2))
            if coast[y, x]:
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

    def _fishing(self, st):
        s = self.sim
        cy, cx = self.coastal(st)
        ry, rx = cy // CELL, cx // CELL
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & (s.job[: s.n] == G.J_FISHER))[0]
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

    def _shipyard(self, st):
        s = self.sim
        if not st.get("port") and st["wood"] >= PORT_WOOD + 5:
            st["wood"] -= PORT_WOOD
            st["port"] = True
            st["ships"] = 0
            self.stats["ports"] += 1
            self.stats["port_wood"] += PORT_WOOD
            s.event(f"{st['name']}に港ができた", settlement=st["id"])
        if st.get("port") and st.get("ships", 0) < MAX_SHIPS and st["wood"] >= SHIP_WOOD + 5:
            st["wood"] -= SHIP_WOOD
            st["ships"] = st.get("ships", 0) + 1
            self.ships_built += 1
            self.stats["ship_wood"] += SHIP_WOOD
            if self.ships_built == 1:
                s.event(f"世界で初めて海を渡れる船が{st['name']}で作られた", settlement=st["id"])

    # ---------- 航海 ----------
    def _ports(self):
        return [st for st in self.sim.settle.list if st["alive"] and st.get("port")]

    def _send(self, st):
        """港から船を出す: 混み合うか飢えていれば島への移住、そうでなければ別の港への交易（荷は余った分）。"""
        s = self.sim
        if st.get("ships", 0) <= 0 or s.rng.random() > 0.1:
            return
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
        crowded = mem.size > st["houses"] * 4 * 1.2 or st.get("hungry_checks", 0) > 0
        if crowded and mem.size >= 12:
            self._colonize(st, mem)
            return
        others = [p for p in self._ports() if p is not st and s.comp[p["y"], p["x"]] != s.comp[st["y"], st["x"]]]
        if not others:
            return
        dst = others[int(s.rng.integers(len(others)))]
        spare = max(0.0, st["store"] - st.get("target", 0.0))
        qty = min(SHIP_CAP, spare)
        if qty < 5:
            return
        self._launch(st, dst, {"food": qty}, crew=[], kind="交易")

    def _colonize(self, st, mem):
        """近くの別の陸地で、まだ誰も住んでいない海岸を探し、移り住む人（大人 6〜10 人と子）を船で送る。"""
        s, w = self.sim, self.sim.world
        here = s.comp[st["y"], st["x"]]
        cy, cx = self.coastal(st)
        coast = self._coastline()
        for _ in range(30):
            y = int(np.clip(cy + s.rng.integers(-120, 121), 0, w.h - 1))
            x = int(np.clip(cx + s.rng.integers(-120, 121), 0, w.w - 1))
            if coast[y, x] and s.comp[y, x] != here and w.owner[y, x] < 0:
                break
        else:
            return
        adults = mem[s.adults(mem)]
        go = adults[np.argsort(-s.curiosity[adults])][: int(s.rng.integers(6, 11))]
        kids = mem[~s.adults(mem) & np.isin(s.mother[mem], go)]
        crew = np.concatenate([go, kids]).astype(int)
        self._launch(st, {"x": x, "y": y, "island": True}, {}, crew=list(crew), kind="移住")

    def _launch(self, st, dst, cargo, crew, kind):
        s = self.sim
        from .sim import NEED
        d = abs(dst["x"] - st["x"]) + abs(dst["y"] - st["y"])
        days = max(1, int(np.ceil(d / SEA_SPEED)))
        need = float(NEED[s.species[np.array(crew, int)]].sum()) * 0.1 * days if crew else 0.5 * days
        if st["store"] < need + cargo.get("food", 0.0):
            return
        st["store"] -= need + cargo.get("food", 0.0)            # 航海の備え（食料）と積み荷を倉から出す
        s.settle.stats["shared"] += need
        s.settle.stats["shared"] += cargo.get("food", 0.0)
        self.stats["supplies"] += need
        st["ships"] -= 1
        for i in crew:
            s.settle.home[i] = -1                                # 船の上（どの集落にも属さない）
            s.aboard[i] = True
            s.x[i], s.y[i] = st["x"], st["y"]
        v = {"src": st["id"], "dst": dst, "left": days, "days": days, "cargo": cargo, "crew": crew, "kind": kind, "t": s.t,
             "path": self._path_regions(st, dst)}
        self.voyages.append(v)
        self.stats["voyages"] += 1

    def _path_regions(self, a, b):
        n = max(2, int((abs(a["x"] - b["x"]) + abs(a["y"] - b["y"])) / CELL))
        return [(int((a["y"] + (b["y"] - a["y"]) * k / n) // CELL), int((a["x"] + (b["x"] - a["x"]) * k / n) // CELL)) for k in range(n + 1)]

    def _sail(self):
        s = self.sim
        keep = []
        for v in self.voyages:
            v["left"] -= 1
            crew = np.array([i for i in v["crew"] if s.alive[i]], int)
            if crew.size:
                s.hunger[crew] = np.minimum(s.hunger[crew], 30.0)    # 備えの食料で食べている
            lost = s.rng.random() < STORM_P
            why = "嵐" if lost else ""
            if lost:
                self.stats["storms"] += 1
            reg = v["path"][min(len(v["path"]) - 1, v["days"] - v["left"] - 1)]
            for m in s.monsters.alive_list():
                if m.get("sea") and (m["y"] // CELL, m["x"] // CELL) == reg and s.rng.random() < 0.3:
                    lost = True
                    why = f"{m['kind']}（#{m['id']}）"
                    self.stats["sea_attacks"] += 1
                    m["exp"] += 5
                    break
            if lost:
                self._sink(v, crew, why)
                continue
            if v["left"] > 0:
                keep.append(v)
                continue
            self._arrive(v, crew)
        self.voyages = keep

    def _sink(self, v, crew, why):
        """船を失う: 船・荷・船乗りが海に消える（すべて記録する）。"""
        s = self.sim
        self.stats["ships_lost"] += 1
        food = v["cargo"].get("food", 0.0)
        self.stats["cargo_lost"] += food
        if crew.size:
            s.alive[crew] = False
            s.mark_dead(crew, 9)
            self.stats["drowned"] += int(crew.size)
        src = s.settle.list[v["src"]]
        s.event(f"{src['name']}の船が{why}で沈んだ（{v['kind']}・{crew.size} 人）", settlement=src["id"])

    def _arrive(self, v, crew):
        s = self.sim
        self.stats["arrived"] += 1
        dst = v["dst"]
        if v["kind"] == "移住":
            if crew.size == 0:
                return
            for i in crew:
                s.x[i], s.y[i] = dst["x"], dst["y"]
                s.tx[i], s.ty[i] = dst["x"], dst["y"]
            st = s.settle.found_at(dst["x"], dst["y"], crew, why="海を渡った移住者")
            if st is not None:
                st["ships"] = 1                                  # 乗ってきた船は新しい集落のもの
                self.stats["colonies"] += 1
                self.stats["colonists"] += int(crew.size)
                s.event(f"{s.settle.list[v['src']]['name']}の人々が海を渡り、{st['name']}を開いた（{crew.size} 人）", settlement=st["id"])
            return
        dst["store"] = dst.get("store", 0.0) + v["cargo"].get("food", 0.0)
        s.settle.stats["shared"] -= v["cargo"].get("food", 0.0)  # 出した分を戻し、着いた港の倉に入れる（食料の収支）
        dst["ships"] = dst.get("ships", 0) + 1                   # 船は着いた港に置く（後で戻る）

    def audit(self) -> dict:
        ships = sum(st.get("ships", 0) for st in self.sim.settle.list) + len(self.voyages)
        return {"fish": float(self.fish.sum()) - (self.fish_initial + self.stats["fish_born"] - self.stats["fish_caught"] - self.stats["fish_eaten"]
                                                  - self.stats.get("fish_lost", 0.0)),
                "ships": float(ships - (self.ships_built - self.stats["ships_lost"]))}

    def audit_scale(self) -> dict:
        return {"fish": max(1.0, self.fish_initial + self.stats["fish_born"]), "ships": 1.0}

    def summary(self) -> dict:
        return {"魚": round(float(self.fish.sum())), "港": self.stats["ports"], "船": sum(st.get("ships", 0) for st in self.sim.settle.list),
                "航海": self.stats["voyages"], "沈没": self.stats["ships_lost"], "島への移住": self.stats["colonies"],
                "海で亡くなった": self.stats["drowned"], "漁獲": round(self.stats["fish_caught"])}
