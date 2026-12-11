"""ダンジョンと冒険者（Issue #9、SPEC: ダンジョン）。

- 誕生: 魔力のとても濃い場所で、土地の魔力を使ってできる（ごくまれ・世界に最大 12）。中身は有限:
  階ごとの魔物（数）・鉱石・魔石・装備（作った時に装備の記録に入る）。中身は増えない（報酬の無限生成なし）
- ギルド: 貨幣のある集落で、近く（同じ陸続き・60 マス以内）にダンジョンがあればできる。大胆な大人が冒険者（職業）になる
- 探索: 冒険者の隊（最大 4 人・HP 60 以上）が今の階の魔物と戦う（個体戦闘）。魔物は戦う時にダンジョンの在庫から出てくる。
  勝ってその階の魔物がいなくなれば攻略。鉱石・魔石は集落へ、装備は隊の誰かへ。負けそう・士気が落ちれば撤退
- 依頼と報酬: ギルドの集落の市場が、攻略・討伐に実際のお金で報酬を払う（市場にお金がなければ払えない）。功績でランク F〜S
- 魔物の流出: 長く誰も入らず魔物が多いダンジョンからは、魔物が外へ出てくる
- 領有: ダンジョンのある土地の国が持ち主。よその国のギルドが入ると揉め事（信用が下がる）
検算: 「魔物の在庫の最初 = 今の在庫 + 外へ出た（戦い・流出）」「鉱石・魔石の最初 = 残り + 持ち出した」
"""
from __future__ import annotations

import numpy as np

from . import growth as G
from .monsters import KINDS as MKINDS

FORM_MANA = 1500.0
FORM_R = 8
MAX_DUNGEONS = 12
RANKS = ["F", "E", "D", "C", "B", "A", "S"]
FLOOR_KIND = ["スライム", "ゴブリン", "魔狼", "ホブゴブリン", "オーク", "大魔狼"]


class Dungeons:
    def __init__(self, sim):
        self.sim = sim
        self.list: list[dict] = []
        self.stats = {"formed": 0, "explorations": 0, "floors_cleared": 0, "cleared": 0, "retreats": 0, "rewards": 0.0,
                      "overflow": 0, "materialized": 0, "loot_ore": 0.0, "loot_stone": 0.0, "loot_items": 0, "disputes": 0,
                      "guilds": 0, "form_mana": 0.0, "dungeon_monsters": 0, "ore_total": 0.0, "stone_total": 0.0}

    def step(self):
        self._form()
        self._guilds()
        for d in self.list:
            if d["alive"]:
                self._overflow(d)
        self._explore()

    # ---------- 誕生 ----------
    def _form(self):
        s, mag = self.sim, self.sim.magic
        if sum(d["alive"] for d in self.list) >= MAX_DUNGEONS or s.rng.random() > 0.05:
            return
        y, x = (int(v) for v in s.rng.integers(0, s.world.h, 2))
        if not s.world.walkable[y, x]:
            return
        self.create(x, y)

    def create(self, x, y, depth=None):
        """(x, y) にダンジョンを作る（範囲の魔力が足りる時だけ。土地の魔力を使う）。"""
        s, mag = self.sim, self.sim.magic
        a = (max(0, y - FORM_R), y + FORM_R + 1, max(0, x - FORM_R), x + FORM_R + 1)
        here = float(mag.mana[a[0]:a[1], a[2]:a[3]].sum())
        if here < FORM_MANA * 2 or not s.world.walkable[y, x]:
            return None
        mag.mana[a[0]:a[1], a[2]:a[3]] *= 1 - FORM_MANA / here       # 土地の魔力を使ってできる
        mag.stats["mana_used"] += FORM_MANA
        self.stats["form_mana"] += FORM_MANA
        depth = depth or int(s.rng.integers(3, 9))
        floors = []
        for f in range(depth):
            kind = FLOOR_KIND[min(len(FLOOR_KIND) - 1, f)]
            floors.append({"kind": kind, "monsters": int(s.rng.integers(2, 6)), "ore": float(s.rng.integers(5, 20)) * (1 + f * 0.3),
                           "stone": float(s.rng.integers(1, 5)) * (1 + f * 0.5), "items": []})
        d = {"id": len(self.list), "name": f"{len(self.list) + 1}番目の迷宮", "x": x, "y": y, "comp": int(s.comp[y, x]), "floors": floors,
             "cleared": 0, "alive": True, "t": s.t, "last_visit": s.t, "owner": None, "history": [(s.t, f"深さ {depth} 階で生まれた")]}
        for f, fl in enumerate(floors):                                # 階の宝の装備（ダンジョン製）
            if s.rng.random() < 0.3 + 0.1 * f:
                it = s.equipment.new(str(s.rng.choice(["剣", "槍", "弓", "杖", "鎧"])), "鉄" if f >= 3 else "青銅",
                                     int(min(3, 1 + f // 2)), -1, ("d", d["id"]))
                it["history"][-1] = (s.t, f"{d['name']}の{f + 1}階に眠っていた")
                fl["items"].append(it["id"])
        self.stats["dungeon_monsters"] += sum(fl["monsters"] for fl in floors)
        self.stats["ore_total"] += sum(fl["ore"] for fl in floors)
        self.stats["stone_total"] += sum(fl["stone"] for fl in floors)
        self.list.append(d)
        self.stats["formed"] += 1
        s.event(f"{d['name']}が魔力の濃い土地にできた（{depth} 階）", dungeon=d["id"])
        return d

    # ---------- ギルドと冒険者 ----------
    def _guilds(self):
        s = self.sim
        for st in s.settle.list:
            if not st["alive"] or st.get("econ", 0) < 2:
                continue
            if not st.get("guild"):
                near = [d for d in self.list if d["alive"] and d["comp"] == s.comp[st["y"], st["x"]]
                        and abs(d["x"] - st["x"]) + abs(d["y"] - st["y"]) <= 60]
                if near:
                    st["guild"] = True
                    self.stats["guilds"] += 1
                    s.event(f"{st['name']}に冒険者ギルドができた", settlement=st["id"])
            if st.get("guild"):
                self._recruit(st)                                # 毎回: 亡くなった・辞めた冒険者の分を補充する

    def _recruit(self, st):
        s = self.sim
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & s.adults(np.arange(s.n)))[0]
        cur = mem[s.job[mem] == G.J_ADVENTURER]
        want = max(0, mem.size // 15 - cur.size)
        free = mem[np.isin(s.job[mem], (G.J_HUNTER, G.J_GATHER)) & (s.bravery[mem] > 0.6)]
        for i in free[:want]:
            s.job[i] = G.J_ADVENTURER
        self.stats["recruited"] = self.stats.get("recruited", 0) + int(min(want, free.size))

    # ---------- 探索 ----------
    def _explore(self):
        s = self.sim
        for st in s.settle.list:
            if not st["alive"] or not st.get("guild") or s.rng.random() > 0.3:
                continue
            ds = [d for d in self.list if d["alive"] and d["comp"] == s.comp[st["y"], st["x"]]
                  and abs(d["x"] - st["x"]) + abs(d["y"] - st["y"]) <= 60]
            if not ds:
                continue
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & (s.job[: s.n] == G.J_ADVENTURER) & (s.hp[: s.n] >= 60))[0]
            if mem.size == 0:
                continue
            party = mem[np.argsort(-s.ability[mem, G.F_COMBAT])[:4]]
            self._delve(ds[0], party, st)

    def _delve(self, d, party, st):
        s, C = self.sim, self.sim.combat
        self.stats["explorations"] += 1
        d["last_visit"] = s.t
        self._dispute(d, st)
        f = d["cleared"]
        fl = d["floors"][f]
        k = min(fl["monsters"], 3)
        mons = []
        for _ in range(k):                                        # ダンジョンの在庫から魔物が出てくる
            m = self._materialize(d, f, fl)
            mons.append(m)
        if not mons:                                              # 在庫が尽きた階: 逃げた魔物を追って戦う
            mons = [s.monsters.get(i) for i in fl.get("out", []) if s.monsters.get(i)["alive"]][:3]
            if not mons:
                self._clear_floor(d, f, fl, [int(i) for i in party if s.alive[i]], st)
                return
            self.stats["pursuits"] = self.stats.get("pursuits", 0) + 1
        s.equipment.arm(party, st)
        people = [C.person(int(i), st) for i in party]
        r = C.battle(people, [C.monster(m) for m in mons], (d["x"], d["y"]), "hunt", names=(f"{st['name']}の冒険者", f"{d['name']}{f + 1}階"))
        fl.setdefault("out", [])
        fl["out"].extend(m["id"] for m in mons if m["id"] not in fl["out"])   # この階から出てきた魔物（攻略の条件に使う）
        alive_m = [m for m in mons if m["alive"]]
        if r["winner"] != 0:                                       # 負け・引き分け: 撤退。生き残った魔物は外へ出た（流出）
            self.stats["retreats"] += 1
            self.stats["overflow"] += len(alive_m)
            for m in alive_m:
                m["history"].append((s.t, f"{d['name']}{f + 1}階から外へ出た（冒険者の撤退）"))
            return
        if alive_m:                                                # 勝ったが逃げた魔物がいる: 外へ出た扱い（倒すまで攻略にならない）
            self.stats["escaped"] = self.stats.get("escaped", 0) + len(alive_m)
        surv = [int(i) for i in party if s.alive[i]]
        for i in surv:
            self._rank(i, 1)
        left_out = [i for i in fl.get("out", []) if s.monsters.get(i)["alive"]]
        if fl["monsters"] == 0 and not left_out:                   # 攻略: 在庫 0、かつこの階から出た魔物が全部倒された
            self._clear_floor(d, f, fl, surv, st)

    def _materialize(self, d, f, fl):
        s = self.sim
        M = s.monsters
        m = M.new(fl["kind"], d["x"], d["y"])
        scale = 1 + 0.25 * f
        for key in ("hp", "hp_max", "atk", "def"):
            m[key] *= scale
        m["home"] = (d["x"], d["y"])
        m["history"][-1] = (s.t, f"{d['name']}の{f + 1}階から出てきた")
        fl["monsters"] -= 1
        M.stats["from_dungeon"] = M.stats.get("from_dungeon", 0) + 1
        self.stats["materialized"] += 1
        return m

    def _clear_floor(self, d, f, fl, surv, st):
        s = self.sim
        d["cleared"] += 1
        self.stats["floors_cleared"] += 1
        st["ore"] = st.get("ore", 0.0) + fl["ore"]
        st["mstone"] = st.get("mstone", 0.0) + fl["stone"]
        self.stats["loot_ore"] += fl["ore"]
        self.stats["loot_stone"] += fl["stone"]
        fl["ore"] = fl["stone"] = 0.0
        for iid in fl["items"]:
            it = s.equipment.items[iid]
            taker = next((i for i in surv if s.equipment.held(i, "a" if it["kind"] == "鎧" else "w") is None), None)
            if taker is not None:
                s.equipment._give(it, taker, "a" if it["kind"] == "鎧" else "w")
            else:
                it["where"] = ("s", st["id"])
            it["history"].append((s.t, f"{st['name']}の冒険者が{d['name']}{f + 1}階から持ち帰った"))
            self.stats["loot_items"] += 1
        fl["items"] = []
        self._reward(st, surv, 5.0 * (f + 1))
        for i in surv:
            self._rank(i, 3)
        d["history"].append((s.t, f"{f + 1}階が{st['name']}の冒険者に攻略された"))
        if d["cleared"] >= len(d["floors"]):
            d["alive"] = False
            self.stats["cleared"] += 1
            s.event(f"{d['name']}が{st['name']}の冒険者に完全に攻略された", dungeon=d["id"], settlement=st["id"])

    def _reward(self, st, surv, units):
        """依頼の報酬: ギルドの集落の市場が実際のお金で払う（食料 units 単位分。足りなければ払えるだけ）。"""
        e = self.sim.economy
        if st.get("econ", 0) < 2 or not surv:
            return
        per = units * st["price"]["food"] / len(surv)
        for i in surv:
            if self.sim.cur[i] == st["cur"] or self.sim.cash[i] <= 1e-9:
                self.stats["rewards"] += e.pay(("m", st), ("p", i), st["cur"], per)

    def _rank(self, i, pts):
        s = self.sim
        s.adv_pts[i] += pts
        r = min(len(RANKS) - 1, int(np.sqrt(s.adv_pts[i] / 3)))
        if r > s.adv_rank[i]:
            s.adv_rank[i] = r
            if r >= 4:
                s.event(f"冒険者 {i} が{RANKS[r]}ランクになった", person=int(i))

    def _overflow(self, d):
        """長く誰も入らず、魔物が多いダンジョンから魔物があふれ出る。"""
        s = self.sim
        if s.t - d["last_visit"] < 60 * 600 or d["cleared"] >= len(d["floors"]):
            return
        fl = d["floors"][d["cleared"]]
        if fl["monsters"] >= 3 and s.rng.random() < 0.05 and len(s.monsters.alive_list()) < 300:
            m = self._materialize(d, d["cleared"], fl)
            m["radius"] = 20
            self.stats["overflow"] += 1
            s.event(f"{d['name']}から{m['kind']}があふれ出た", dungeon=d["id"], monster=m["id"])

    def _dispute(self, d, st):
        """ダンジョンのある土地の国と、入ってきたギルドの国が違えば揉め事。"""
        s = self.sim
        o = int(s.world.owner[d["y"], d["x"]])
        owner = s.settle.list[o].get("nation", -1) if o >= 0 else -1
        d["owner"] = owner if owner >= 0 else None
        mine = st.get("nation", -1)
        if owner >= 0 and mine >= 0 and owner != mine:
            r = s.nations.key(owner, mine)
            r["trust"] = max(-1.0, r["trust"] - 0.05)
            self.stats["disputes"] += 1

    def audit(self) -> dict:
        left_m = sum(fl["monsters"] for d in self.list for fl in d["floors"])
        left_o = sum(fl["ore"] for d in self.list for fl in d["floors"])
        left_s = sum(fl["stone"] for d in self.list for fl in d["floors"])
        held_s = sum(st.get("mstone", 0.0) for st in self.sim.settle.list)
        return {"dungeon_monsters": self.stats["dungeon_monsters"] - (left_m + self.stats["materialized"]),
                "dungeon_ore": self.stats["ore_total"] - (left_o + self.stats["loot_ore"]),
                "dungeon_stone": self.stats["stone_total"] - (left_s + self.stats["loot_stone"]),
                "stone_held": self.stats["loot_stone"] - held_s}

    def summary(self) -> dict:
        s = self.sim
        ranks = {}
        adv = np.nonzero(s.alive[: s.n] & (s.job[: s.n] == G.J_ADVENTURER))[0]
        for r in s.adv_rank[adv]:
            ranks[RANKS[int(r)]] = ranks.get(RANKS[int(r)], 0) + 1
        return {"ダンジョン(残/完全攻略)": f"{sum(d['alive'] for d in self.list)}/{self.stats['cleared']}", "ギルド": self.stats["guilds"],
                "冒険者のランク": ranks, "探索": self.stats["explorations"], "攻略した階": self.stats["floors_cleared"],
                "撤退": self.stats["retreats"], "流出": self.stats["overflow"], "報酬": round(self.stats["rewards"], 1),
                "揉め事": self.stats["disputes"]}
