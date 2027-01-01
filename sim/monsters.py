"""魔物（Issue #7、SPEC: 魔物の成長・文明化の基礎）。重要な生き物なので一体ずつ ID で持つ。

- 誕生: 魔力の濃い土地で、その土地の魔力を使って生まれる（魔力が湧くのではなく、土地の魔力が減る）。ドラゴンはごくまれ
- 食性: 植物（スライム）・動物（ゴブリン・魔狼・オーク）・魔力（ドラゴンは動物と魔力）。食べられなければ弱る
- 成長: 食べる・戦うと経験。レベルで強くなり、決まったレベルで進化（ゴブリン → ホブゴブリン など）。進化しても同じ ID
- 繁殖: スライムは分裂、ゴブリンは群れで増える（よく食べている時だけ。生まれた子も新しい ID）
- 縄張り: 巣のまわりを動く。飢えると縄張りが広がる。縄張りに集落があると襲うことがある（個体戦闘）
- 討伐: 襲われた集落や近くの集落の狩人・大人が討伐に出る（個体戦闘）。倒した人・倒された魔物を記録
- 寿命と繁殖の間隔: 種類ごとに寿命があり、繁殖は前回から一定の間をあける。魔狼はスライムも食べる（ニッチの違い）
- 誕生に使う魔力は種類ごとの範囲から集める（強い魔物ほど広い範囲。ドラゴンは半径 15 マス）。範囲の魔力が足りる所でだけ生まれる
- MAX_ALIVE=300 は処理の負荷を守る暫定の安全装置（生態の決まりではない）。資源（魔力・食べ物）による自然な制約を主にし、
  後続で「活動中の地域だけ細かく計算し、他は地域の集計で持つ」方式にして緩める計画（HANDOFF.md）
検算: 魔物の数「生きている = 生まれた（土地から）＋ 繁殖 − 死んだ」
"""
from __future__ import annotations

import numpy as np

from .ecology import CELL, DEER, RABBIT, WOLF

KINDS = {
    "スライム": {"hp": 20, "atk": 3, "def": 0, "diet": "植物", "mana": 30, "evolve": ("ビッグスライム", 5), "elem": 1, "breed": 0.008, "aggr": 0.0},
    "ビッグスライム": {"hp": 80, "atk": 8, "def": 2, "diet": "植物", "mana": 0, "evolve": None, "elem": 1, "breed": 0.005, "aggr": 0.05},
    "ゴブリン": {"hp": 30, "atk": 6, "def": 1, "diet": "動物", "mana": 60, "evolve": ("ホブゴブリン", 5), "elem": 3, "breed": 0.02, "aggr": 0.15},
    "ホブゴブリン": {"hp": 70, "atk": 12, "def": 3, "diet": "動物", "mana": 0, "evolve": None, "elem": 3, "breed": 0.01, "aggr": 0.2},
    "魔狼": {"hp": 50, "atk": 10, "def": 2, "diet": "動物", "mana": 80, "evolve": ("大魔狼", 6), "elem": 2, "breed": 0.01, "aggr": 0.1},
    "大魔狼": {"hp": 140, "atk": 22, "def": 5, "diet": "動物", "mana": 0, "evolve": None, "elem": 2, "breed": 0.0, "aggr": 0.15},
    "オーク": {"hp": 90, "atk": 14, "def": 4, "diet": "動物", "mana": 150, "evolve": None, "elem": 3, "breed": 0.01, "aggr": 0.2},
    "大海蛇": {"hp": 300, "atk": 30, "def": 8, "diet": "魚", "mana": 300, "evolve": None, "elem": 1, "breed": 0.0, "aggr": 0.0},
    "ドラゴン": {"hp": 1500, "atk": 120, "def": 30, "diet": "動物と魔力", "mana": 3000, "evolve": None, "elem": 0, "breed": 0.0, "aggr": 0.05},
    "巨大な羊": {"hp": 40000, "atk": 30, "def": 28, "diet": "植物", "mana": 0, "evolve": None, "elem": 1, "breed": 0.0, "aggr": 0.0},   # 1/1 の特別な魔物（sim/giant_sheep.py）
}
SPAWN = ["スライム", "ゴブリン", "魔狼", "オーク", "ドラゴン"]
SPAWN_R = {"スライム": 2, "ゴブリン": 3, "魔狼": 6, "オーク": 10, "ドラゴン": 15}     # 魔力を集める範囲（半径）
SPAWN_P = {"スライム": 0.02, "ゴブリン": 0.02, "魔狼": 0.02, "オーク": 0.01, "ドラゴン": 0.002}
LIFE = {"大海蛇": 2000, "スライム": 150, "ビッグスライム": 300, "ゴブリン": 300, "ホブゴブリン": 500, "魔狼": 400, "大魔狼": 700, "オーク": 500,
        "ドラゴン": 50000, "巨大な羊": 10 ** 9}   # 寿命（10 分の回数）
BREED_GAP = 30           # 繁殖の間隔（10 分の回数）
MAX_ALIVE = 300


class Monsters:
    def __init__(self, sim):
        self.sim = sim
        self.list: list[dict] = []
        self.stats = {"spawned": 0, "bred": 0, "died": 0, "evolved": 0, "raids": 0, "subjugations": 0, "deaths_monster": 0,
                      "spawn_mana": 0.0, "mana_eaten": 0.0, "starved": 0}

    def get(self, i):
        return self.list[i]

    def alive_list(self):
        return [m for m in self.list if m["alive"]]

    def new(self, kind, x, y, parent=None):
        k = KINDS[kind]
        m = {"id": len(self.list), "kind": kind, "x": int(x), "y": int(y), "home": (int(x), int(y)), "radius": 8,
             "hp": float(k["hp"]), "hp_max": float(k["hp"]), "atk": float(k["atk"]), "def": float(k["def"]), "lv": 1, "exp": 0.0,
             "element": k["elem"], "diet": k["diet"], "born_t": self.sim.t, "alive": True, "kills": 0, "hungry": False,
             "parent": parent, "history": [(self.sim.t, f"{kind}として誕生")], "range": 1, "age": 0, "last_breed": -BREED_GAP,
             "comp": int(self.sim.comp[int(y), int(x)])}
        self.list.append(m)
        return m

    def step(self):
        s = self.sim
        self._spawn()
        for m in self.alive_list():
            self._live(m)
        self._raids()

    # ---------- 誕生 ----------
    def can_spawn(self, kind, x, y):
        """その場所で、その種類が生まれるだけの魔力が範囲にあるか（範囲の魔力の合計と、範囲）。"""
        r = SPAWN_R[kind]
        a = (max(0, y - r), y + r + 1, max(0, x - r), x + r + 1)
        here = float(self.sim.magic.mana[a[0]:a[1], a[2]:a[3]].sum())
        return here >= KINDS[kind]["mana"] * 1.5, here, a

    def _spawn(self):
        s, mag = self.sim, self.sim.magic
        for _ in range(3):
            if len(self.alive_list()) >= MAX_ALIVE:          # 何体目でも上限を超えない
                return
            y, x = (int(v) for v in s.rng.integers(0, s.world.h, 2))
            self.try_spawn(x, y)

    def try_spawn(self, x, y):
        """その場所で、魔力が濃いほど強い魔物が生まれ得る（1 体まで）。"""
        s, mag = self.sim, self.sim.magic
        if not s.world.walkable[y, x] or len(self.alive_list()) >= MAX_ALIVE:
            return None
        for kind in reversed(SPAWN):
            need = KINDS[kind]["mana"]
            ok, here, area = self.can_spawn(kind, x, y)
            if ok and s.rng.random() < SPAWN_P[kind]:
                m_ = mag.mana[area[0]:area[1], area[2]:area[3]]
                m_ *= 1 - need / here                       # 土地の魔力を使って生まれる
                mag.stats["mana_used"] += need
                self.stats["spawn_mana"] += need
                m = self.new(kind, x, y)
                self.stats["spawned"] += 1
                if kind in ("ドラゴン", "オーク"):
                    s.event(f"{kind}（#{m['id']}）が魔力の濃い土地に現れた", monster=m["id"])
                return m
        return None

    # ---------- 暮らし ----------
    def _live(self, m):
        s = self.sim
        if m.get("special"):                                     # 巨大な羊など特別な魔物は sim/giant_sheep.py が動かす（食べない・飢えない）
            return
        if m.get("sea"):                                         # 海の魔物は海で暮らす（ocean.py が動きと食事）。ここは寿命・飢え・育ち
            m["age"] = m.get("age", 0) + 1
            if m["age"] > LIFE[m["kind"]]:
                self.stats["old_age"] = self.stats.get("old_age", 0) + 1
                return self.die(m["id"], "寿命で死んだ")
            if m.get("hungry"):
                m["hp"] -= m["hp_max"] * 0.05                    # 魚がいないと弱っていく
                if m["hp"] <= 0:
                    self.stats["starved"] += 1
                    return self.die(m["id"], "飢えて死んだ")
            else:
                m["exp"] += 1.0
                m["hp"] = min(m["hp_max"], m["hp"] + m["hp_max"] * 0.05)
                self._grow(m)
            return
        m["age"] = m.get("age", 0) + 1
        if m["age"] > LIFE[m["kind"]]:
            self.stats["old_age"] = self.stats.get("old_age", 0) + 1
            return self.die(m["id"], "寿命で死んだ")
        fed = self._eat(m)
        m["hungry"] = not fed
        if fed:
            m["exp"] += 2.0
            m["hp"] = min(m["hp_max"], m["hp"] + m["hp_max"] * 0.1)
            m["radius"] = max(8, m["radius"] - 1)
        else:
            m["hp"] -= m["hp_max"] * 0.1
            m["radius"] = min(40, m["radius"] + 2)            # 飢えると縄張りが広がる
            if m["hp"] <= 0:
                self.stats["starved"] += 1
                return self.die(m["id"], "飢えて死んだ")
        self._move(m)
        self._grow(m)
        if (fed and KINDS[m["kind"]]["breed"] and m["age"] - m["last_breed"] >= BREED_GAP
                and s.rng.random() < KINDS[m["kind"]]["breed"] and len(self.alive_list()) < MAX_ALIVE):
            m["last_breed"] = m["age"]
            c = self.new(m["kind"], m["x"], m["y"], parent=m["id"])
            self.stats["bred"] += 1

    def _eat(self, m) -> bool:
        s = self.sim
        eco = s.ecology
        ry, rx = m["y"] // CELL, m["x"] // CELL
        need = m["hp_max"] / 50
        if m["diet"] == "植物":
            y0, x0 = max(0, m["y"] - 2), max(0, m["x"] - 2)
            f = s.world.food[y0:m["y"] + 3, x0:m["x"] + 3]
            have = float(f.sum())
            if have < need:
                return False
            f *= np.float32(1 - need / have)
            eco.stats["plants_eaten"] += need
            return True
        got = 0.0
        if m["kind"] in ("魔狼", "大魔狼"):                    # 魔狼はスライムも食べる
            for sl in self.alive_list():
                if sl["kind"] == "スライム" and abs(sl["x"] - m["x"]) + abs(sl["y"] - m["y"]) <= 6 and got < need:
                    self.die(sl["id"], f"魔狼（#{m['id']}）に食べられた")
                    self.stats["preyed"] = self.stats.get("preyed", 0) + 1
                    got += 2.0
        for k, meat in ((DEER, 4.0), (RABBIT, 0.5), (WOLF, 2.0)):
            if got >= need:
                break
            n = min(eco.pop[k][ry, rx], (need - got) / meat)
            got += eco.kill(k, ry, rx, n) * meat
        if "魔力" in m["diet"] and got < need:
            used = s.magic.use_land({"x": m["x"], "y": m["y"], "radius": 6}, (need - got) * 5)
            self.stats["mana_eaten"] += used
            got += used / 5
        return got >= need * 0.8

    def _move(self, m):
        s = self.sim
        hx, hy = m["home"]
        r = m["radius"]
        x = int(np.clip(m["x"] + s.rng.integers(-3, 4), max(0, hx - r), min(s.world.w - 1, hx + r)))
        y = int(np.clip(m["y"] + s.rng.integers(-3, 4), max(0, hy - r), min(s.world.h - 1, hy + r)))
        if s.world.walkable[y, x] and s.comp[y, x] == m.get("comp", s.comp[y, x]):   # 陸続きの所だけ（海は渡れない）
            m["x"], m["y"] = x, y

    def _grow(self, m):
        s = self.sim
        while m["exp"] >= m["lv"] * 20:
            m["exp"] -= m["lv"] * 20
            m["lv"] += 1
            for k in ("hp_max", "atk", "def"):
                m[k] *= 1.1
            ev = KINDS[m["kind"]]["evolve"]
            if ev and m["lv"] >= ev[1]:
                old = m["kind"]
                nk = KINDS[ev[0]]
                m["kind"] = ev[0]
                m["hp_max"] = max(m["hp_max"], float(nk["hp"]))
                m["atk"] = max(m["atk"], float(nk["atk"]))
                m["def"] = max(m["def"], float(nk["def"]))
                m["history"].append((s.t, f"{old}から{ev[0]}に進化"))
                self.stats["evolved"] += 1
                s.event(f"{old}（#{m['id']}）が{ev[0]}に進化した", monster=m["id"])

    def die(self, i, why, killer=None):
        m = self.list[i]
        if not m["alive"]:
            return
        m["alive"] = False
        m["hp"] = 0.0
        m["died"] = (self.sim.t, why, killer)
        m["history"].append((self.sim.t, why))
        self.stats["died"] += 1
        if m["kind"] in ("ドラゴン", "オーク", "大魔狼", "ホブゴブリン", "巨大な羊"):
            who = f"（{self.sim.nm(int(killer[1]))} が倒した）" if killer and killer[0] == "p" else ""   # 番号ではなく名前（1/1）
            self.sim.event(f"{m['kind']}（#{m['id']}）が{why}{who}", monster=i)

    # ---------- 襲撃と討伐 ----------
    def _raids(self):
        """縄張りに集落がある魔物は、飢えていたり気が荒かったりすると襲う。襲われた集落は討伐に出る。"""
        s = self.sim
        for m in self.alive_list():
            if m.get("sea") or m.get("tamed"):
                continue                                         # 海の魔物は陸の集落を襲わない（船を襲う）。従魔（049）も襲わない
            for st in s.settle.list:
                if not st["alive"] or abs(st["x"] - m["x"]) + abs(st["y"] - m["y"]) > m["radius"]:
                    continue
                if s.comp[st["y"], st["x"]] != m.get("comp"):            # 海の向こうの集落は襲えない
                    continue
                if st.get("nation", -1) in m.get("pacts", []):            # 争わない取り決めのある国の集落は襲わない
                    continue
                fan = getattr(s, "fantasy", None)
                p = KINDS[m["kind"]]["aggr"] * (2.0 if m["hungry"] else 1.0) * (fan.aggr_mult(m) if fan else 1.0)   # 魔王軍は荒い
                if s.rng.random() < p:
                    if st.get("guards") and s.crafts.guard_blocks(st, m):   # 049: 従魔の番が退ける
                        break
                    self._fight(m, st, raid=True)
                    if fan:
                        fan.on_raid(m, st)
                elif st.get("raided_t", -1e9) > s.t - 6 * 600 and s.rng.random() < 0.3:
                    self._fight(m, st, raid=False)
                break

    def _fight(self, m, st, raid):
        s = self.sim
        C = s.combat
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & s.adults(np.arange(s.n)))[0]
        if mem.size == 0:
            return
        from . import growth as G
        order = mem[np.argsort(-(s.job[mem] == G.J_HUNTER).astype(int) * 100 - s.ability[mem, G.F_COMBAT])]
        n = min(len(order), 6 if m["kind"] != "ドラゴン" else 40)
        s.equipment.arm(order[:n], st)
        people = [C.person(int(i), st) for i in order[:n]]
        pack = [x for x in self.alive_list() if x["kind"] == m["kind"] and abs(x["x"] - m["x"]) + abs(x["y"] - m["y"]) <= 4][:8]
        mons = [C.monster(x) for x in pack]
        if raid:
            self.stats["raids"] += 1
            st["raided_t"] = s.t
            r = C.battle(mons, people, (st["x"], st["y"]), "monster", names=(f"{m['kind']}の群れ", st["name"]))
            if r.get("rec"):
                r["rec"]["defenders"] = [int(i) for i in order[:n]]   # 守り手（防衛の功績に使う）
            if r["winner"] == 0:                              # 守りきれなければ倉が荒らされる（魔物が食べる）
                loss = st["store"] * 0.2
                st["store"] -= loss
                s.settle.stats["shared"] += loss              # 倉から出た食料（魔物に食べられた）
                for x in pack:
                    if x["alive"]:
                        x["exp"] += 5
        else:
            self.stats["subjugations"] += 1
            r = C.battle(people, mons, (m["x"], m["y"]), "hunt", names=(f"{st['name']}の討伐隊", f"{m['kind']}の群れ"))
        for x in pack:
            if x["alive"]:
                x["exp"] += 3

    def audit(self) -> dict:
        alive = len(self.alive_list())
        return {"monsters": alive - (self.stats["spawned"] + self.stats["bred"] + self.stats.get("from_dungeon", 0) - self.stats["died"])}

    def summary(self) -> dict:
        al = self.alive_list()
        kinds: dict[str, int] = {}
        for m in al:
            kinds[m["kind"]] = kinds.get(m["kind"], 0) + 1
        top = max(al, key=lambda m: m["lv"], default=None)
        return {"生きている魔物": kinds, "生まれた": self.stats["spawned"], "繁殖": self.stats["bred"], "死んだ": self.stats["died"],
                "進化": self.stats["evolved"], "襲撃": self.stats["raids"], "討伐": self.stats["subjugations"],
                "魔物による死者": self.stats["deaths_monster"],
                "最強": f"{top['kind']}#{top['id']} Lv{top['lv']}" if top else None}
