"""物流（SPEC: 交通・物流、Issue #14 の倉の傷み）。

- 集落間の物資輸送: 積み出した物は「輸送中」になり、距離と道路で決まる時間のあとに着く。途中で一部が傷む・失われる
- 戦争中の国の間の荷は奪われる（補給路の寸断）
- 道路: 研究が進み、荷の往来が多い集落の間に木材で作る。速く・失われにくくなる
- 倉庫: 木材で建てる。倉の容量が増え、傷みが減る
- 食料の保存技術: 研究が進むと傷みが減る（干物・塩漬け → 燻製・保存庫）
- 備蓄量の調整: 倉の上限を「最近の消費量」から決める（所属者×20 の固定ではない）
資源は作らない: 積み出した量 = 届いた量 + 途中で失った量 + 輸送中の量（テストで確かめる）
"""
from __future__ import annotations

GOODS = ("food", "wood", "tools")
STORE_KEY = {"food": "store", "wood": "wood", "tools": "tools"}
BASE_SPOIL = 0.03
PRESERVE = ((900.0, 0.01, "燻製と保存庫"), (250.0, 0.02, "干物と塩漬け"))   # 研究の値 → 傷みの割合
ROAD_RESEARCH = 400.0
ROAD_WOOD_PER_TILE = 0.4
ROAD_TRAFFIC = 60.0
WAREHOUSE_RESEARCH = 150.0
WAREHOUSE_WOOD = 15.0
SPEED = 1.0           # 道のない土地: 10 分（1 回の処理）で 8 マス程度
SPEED_ROAD = 2.5
SEA_LOSS_MULT = 0.2  # 海の荷の損失（陸路の何倍か）
TRANSIT_LOSS = 0.02   # 道のない土地で 1 回の処理ごとに失う割合（食料はこれに傷みも加わる）


class Logistics:
    def __init__(self, sim):
        self.sim = sim
        self.ships: list[dict] = []
        self.roads: dict[tuple[int, int], float] = {}
        self.traffic: dict[tuple[int, int], float] = {}
        self.stats = {f"{k}_{g}": 0.0 for k in ("shipped", "arrived", "lost", "seized") for g in GOODS}
        self.stats.update(roads=0, road_wood=0.0, warehouses=0, warehouse_wood=0.0, preserve_up=0)

    # ---------- 倉の性能 ----------
    def spoil_rate(self, st) -> float:
        from .tech import has
        r = 0.01 if has(st, 3) else (0.02 if has(st, 2) else BASE_SPOIL)   # 保存技術（発明・伝承された知識で決まる）
        r *= 0.7 if st.get("cooled") else 1.0                              # 生活魔法で冷やした回
        return r * (0.6 if st.get("warehouses", 0) else 1.0)

    def store_cap(self, st, mem) -> float:
        """必要な備蓄量（Issue #14）= 最近の倉からの消費 ×（入荷までの時間＋備え）＋ 非常用（種族別の 1 食分の半分 × 所属者）。
        戦争中・食料不足が続く時は備えを増やす。倉庫 1 棟ごとに 150 増える上限つき。これを超える収穫はしない・余りは売る。"""
        from .sim import NEED
        s = self.sim
        need_meal = float(NEED[s.species[mem]].sum()) if len(mem) else 0.0
        lead = st.get("lead_ema", 2.0)
        nid = st.get("nation", -1)
        war = nid >= 0 and any(s.nations.rel[k]["war"] for k in s.nations.active if nid in k)
        buffer = 3.0 + (3.0 if war or st.get("hungry_checks", 0) > 0 else 0.0)
        target = st.get("use_ema", 0.0) * (lead + buffer) + 0.5 * need_meal
        hard = 10.0 * len(mem) + 150.0 * st.get("warehouses", 0)
        st["target"] = max(5.0, min(target, hard))
        # 交易のための上乗せ: 物々交換・商売をしている集落は、最近の出荷量に応じて余分に収穫してよい（売れない物は作らない）
        trade = (st.get("out_ema", 0.0) * 3 + 0.5 * len(mem)) if st.get("econ", 0) >= 1 else 0.0
        return min(hard, st["target"] + trade)

    def check_tech(self, st):
        """保存技術・倉庫の解放（研究で決まる。時間だけでは進まない）。"""
        s = self.sim
        from .tech import has
        if has(st, 11) and st["wood"] >= WAREHOUSE_WOOD * 2 and st.get("warehouses", 0) < 3:   # 倉庫は石材加工を知る集落が建てる
            cap = 10.0 * st.get("members", 0) + 150.0 * st.get("warehouses", 0)
            if st["store"] > 0.7 * cap:
                st["wood"] -= WAREHOUSE_WOOD
                st["warehouses"] = st.get("warehouses", 0) + 1
                self.stats["warehouses"] += 1
                self.stats["warehouse_wood"] += WAREHOUSE_WOOD
                if st["warehouses"] == 1:
                    s.event(f"{st['name']}に倉庫が建った", settlement=st["id"])

    # ---------- 輸送 ----------
    def dist(self, a, b) -> int:
        return abs(a["x"] - b["x"]) + abs(a["y"] - b["y"])

    def has_road(self, a, b) -> bool:
        return (min(a["id"], b["id"]), max(a["id"], b["id"])) in self.roads

    def travel_checks(self, a, b, speed=1.0) -> int:
        from .tech import has
        sp = (SPEED_ROAD * (1.3 if has(a, 8) else 1.0)) if self.has_road(a, b) else SPEED
        sp *= (1.3 if has(a, 7) else 1.0) * speed   # 車輪・交通の手段
        return max(1, int(round(self.dist(a, b) / (8 * sp))))

    def ship(self, good: str, qty: float, src, dst, owner: dict, mode: str | None = None) -> dict | None:
        """src の在庫から qty を積み出す（在庫が足りなければ積めるだけ）。owner は代金の精算に使う。"""
        k = STORE_KEY[good]
        qty = float(min(qty, src.get(k, 0.0)))  # 荷の量も float64 で持つ
        if qty <= 1e-9 or src["id"] == dst["id"]:
            return None
        src[k] = src.get(k, 0.0) - qty
        tr = getattr(self.sim, "transport", None)
        if mode == "船":                                   # 海の荷: 着く時は ocean が決める（航海が終わるまで輸送中）
            plan = {"mode": "船", "speed": 1.0, "loss": SEA_LOSS_MULT, "instant": False}
        else:
            plan = tr.plan(good, qty, src, dst) if tr else {"mode": "陸路", "speed": 1.0, "loss": 1.0, "instant": False}   # 交通の手段（燃料・容量）
        if good == "food":
            src["out_ema"] = src.get("out_ema", 0.0) + 0.2 * qty  # 最近の出荷量（毎回 0.8 倍に減る: settle 側）
        left = 10 ** 9 if mode == "船" else (1 if plan["instant"] else self.travel_checks(src, dst, plan["speed"]))
        sh = {"good": good, "qty": qty, "src": src["id"], "dst": dst["id"], "left": left,
              "road": self.has_road(src, dst), "owner": owner, "t0": self.sim.t, "mode": plan["mode"], "loss_mult": plan["loss"]}
        self.ships.append(sh)
        self.stats[f"shipped_{good}"] += qty
        if plan.get("accident"):                           # 事故: 荷の半分を失う（記録）
            lost = sh["qty"] * 0.5
            sh["qty"] -= lost
            self.stats[f"lost_{good}"] += lost
            self.sim.event(f"{src['name']}から{dst['name']}への{plan['mode']}で事故が起き、荷の半分を失った", settlement=src["id"])
        key = (min(src["id"], dst["id"]), max(src["id"], dst["id"]))
        self.traffic[key] = self.traffic.get(key, 0.0) + qty
        return sh

    def in_transit(self, good: str) -> float:
        return sum(sh["qty"] for sh in self.ships if sh["good"] == good)

    def step(self) -> list[dict]:
        """1 回分進める。着いた荷を返す（代金の精算は経済側）。"""
        sl, arrived, keep = self.sim.settle.list, [], []
        for sh in self.ships:
            src, dst = sl[sh["src"]], sl[sh["dst"]]
            if self._at_war(src, dst) or not dst["alive"]:
                self.stats[f"seized_{sh['good']}"] += sh["qty"]
                sh["seized"] = True
                arrived.append(sh)
                continue
            loss = TRANSIT_LOSS * (0.3 if sh["road"] else 1.0)
            if sh["good"] == "food":
                loss += self.spoil_rate(src)
            loss *= sh.get("loss_mult", 1.0)                       # 鉄道・自動車などは失いにくい
            lost = sh["qty"] * loss
            sh["qty"] -= lost
            self.stats[f"lost_{sh['good']}"] += lost
            sh["left"] -= 1
            if sh["left"] > 0:
                keep.append(sh)
                continue
            dst[STORE_KEY[sh["good"]]] = dst.get(STORE_KEY[sh["good"]], 0.0) + sh["qty"]
            if sh["good"] == "food":  # 入荷までの時間（必要な備蓄量に使う）
                took = (self.sim.t - sh["t0"]) / 600
                dst["lead_ema"] = 0.8 * dst.get("lead_ema", 2.0) + 0.2 * took
            self.stats[f"arrived_{sh['good']}"] += sh["qty"]
            arrived.append(sh)
            info = getattr(self.sim, "info", None)
            if info is not None:
                info.on_trade(src, dst)                     # 荷と一緒に知らせも届く（情報伝達）
        self.ships = keep
        return arrived

    def _at_war(self, a, b) -> bool:
        na, nb = a.get("nation", -1), b.get("nation", -1)
        if na < 0 or nb < 0 or na == nb:
            return False
        r = self.sim.nations.rel.get((min(na, nb), max(na, nb)))
        return bool(r and r["war"])

    # ---------- 道路 ----------
    def build_roads(self):
        """往来の多い集落の間に道路を作る（研究が進んだ側が自分の木材で作る）。"""
        sl, s = self.sim.settle.list, self.sim
        for key, vol in list(self.traffic.items()):
            if key in self.roads or vol < ROAD_TRAFFIC:
                continue
            a, b = sl[key[0]], sl[key[1]]
            if not (a["alive"] and b["alive"]) or s.comp[a["y"], a["x"]] != s.comp[b["y"], b["x"]]:
                continue
            builder = a if a["research"] >= b["research"] else b
            from .tech import has
            cost = self.dist(a, b) * ROAD_WOOD_PER_TILE * (0.7 if has(builder, 8) else 1.0)
            if not has(builder, 7) or builder["wood"] < cost:   # 道路は車輪を知る集落が作る（研究の量では決めない）
                continue
            builder["wood"] -= cost
            self.roads[key] = s.t
            self.stats["roads"] += 1
            self.stats["road_wood"] += cost
            s.event(f"{a['name']}と{b['name']}の間に道路ができた", settlement=builder["id"])

    def summary(self) -> dict:
        return {"輸送中の荷": len(self.ships), "道路": len(self.roads),
                "輸送中": {g: round(self.in_transit(g), 1) for g in GOODS}}
