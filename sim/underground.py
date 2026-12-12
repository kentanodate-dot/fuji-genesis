"""地下（SPEC: 地下資源・地下都市・地下文明。地下も有限の土地・維持資源を要し、無制限の拡張はしない）。

- 地下の広さ: 地上の地域（16×16 マス）ごとに、陸の岩の量で決まる有限の体積。階層は 3（暫定。SPEC では未確定）
- 坑道（技術「坑道」＝採掘＋石材加工）: 鉱夫が掘り進める。掘った体積 1 ごとに支えの木材 0.3。木材がなければ掘れない。
  浅い階層から順に、半分まで掘ってから下へ（深い階層ほど広げるのは後）
- 深い鉱脈: 地上からは見えない鉱脈（地下の 2・3 階層目）。その階層まで坑道が届くと掘れる。
  掘った鉱石は入口から地上へ運び出す（入口 1 つで 10 分に 15。入口は木材 10。車輪・舗装道路で 1 つずつ増やせる）
- 地下都市（技術「地下都市」＝坑道＋文字）: 掘った体積が 120 を超えると住める。体積 1 で 0.5 人分の住まい（家と同じに数える）。
  災害・終焉の直撃では、地下に住む人の被害が 3 割になる（そのかわり落盤がある）
- 維持: 掘った体積に応じて毎回木材（坑道 0.002/体積、地下都市は 2 倍）。払えないと傷みがたまり、落盤（死因「落盤」）と崩落が起きる。
  持ち主のいない坑道（集落がなくなった）は少しずつ崩れる。同じ地域の別の集落が引き継いで使える
- 終焉: 直撃の時に落盤が起きやすい（結界で半分）。全滅の後は崩れて 6 割が残り、次の期へ「古い坑道」として引き継ぐ。
  地下都市・大きな坑道は遺跡として記録する（支えの木材が少し残る）
- 人の居場所（GPT_TASK:009）: 地下にいる人は 1 人ずつ記録する（ug = 坑道の地域、ug_lv = 階層）。地下都市の住民と、坑道で働く鉱夫。
  地下にいる人は地上の採食・移動をしない（食事は集落の倉）。地上と地下の二重生活はない。入口から出入りし、入口の位置にいる
- 自律の行動: 維持の木材が足りず傷みが出たら、掘るのをやめ、修繕を先にし、危険を知らせる（事件）。傷みが大きければ住民は地上へ避難する。
  ひどく飢えた住民は地上へ出て食べ物を探す。落盤で亡くなるのは、その時その坑道にいた人だけ
- 地下の遺跡: 入口（坑道を掘った集落の場所）を見つけ、採掘を知っている集落だけが入れる
- 未実装: 地下の魔物・ダンジョンとのつながり（DATA_CONTRACT に明記）
検算: 体積「今の掘った量 = 最初 + 掘った − 崩れた」・どの地域も上限を超えない。木材・鉱石は既存の台帳に入れる。
  地下にいる人「人ごとの記録の合計 = 坑道ごとの人数」、船の上と地下の両方にいる人・持ち主の集落の人でない人は 0
"""
from __future__ import annotations

import numpy as np

from .ecology import CELL
from .world import T

T_TUNNEL, T_UG_CITY = 25, 26
LEVELS = 3                    # 地下の階層（暫定）
VOL_PER_LEVEL = 200.0         # 岩だけの地域 1 つ・1 階層の体積（山岳は 1.5 倍）
SUPPORT_WOOD = 0.3            # 掘った体積 1 の支え
DIG_RATE = 0.3                # 鉱夫 1 人・10 分で掘る体積
UPKEEP = 0.002                # 体積 1 あたり毎回の維持の木材
CITY_VOL = 120.0
ROOMS_PER_VOL = 0.5
ENTRANCE_WOOD = 10.0
HAUL = 15.0                   # 入口 1 つで 10 分に運び出せる鉱石
REACH_VOL = 20.0              # その階層をこれだけ掘ると、その階層の鉱脈に届く
SHELTER = 0.3                 # 地下に住む人の災害の被害（地上の 3 割）
EVACUATE = 0.5                # 傷みがこれを超えたら住民は避難する
HUNGRY_OUT = 80.0             # これ以上飢えた住民は地上へ出る
ABANDON_DECAY = 0.01          # 持ち主のいない坑道が 10 分ごとに崩れる割合


class Underground:
    def __init__(self, sim):
        self.sim = sim
        w = sim.world
        R = w.h // CELL
        self.R = R
        rock = (w.walkable & (w.terrain != T["河川"]) & (w.terrain != T["沼地"])).reshape(R, CELL, R, CELL).mean(axis=(1, 3))
        hill = (w.terrain == T["山岳"]).reshape(R, CELL, R, CELL).mean(axis=(1, 3))
        self.cap = np.repeat((rock * VOL_PER_LEVEL * (1 + 0.5 * hill))[:, :, None], LEVELS, axis=2)
        self.dug = np.zeros((R, R, LEVELS))
        self.dug_initial = 0.0
        self.sites: dict[tuple[int, int], dict] = {}
        self.stats = {"dug": 0.0, "collapsed": 0.0, "support_wood": 0.0, "upkeep_wood": 0.0, "entrance_wood": 0.0, "entrances": 0,
                      "deep_ore": 0.0, "haul_blocked": 0.0, "cave_ins": 0, "deaths_cave": 0, "cities": 0, "reused": 0}
        self._deep_deposits(sim, hill)

    def _deep_deposits(self, sim, hill):
        """地上からは見えない鉱脈（地下の 2・3 階層目）。量は有限で、鉱石の台帳（magic）に最初から入れる。"""
        from .magic import ORES
        rng = np.random.default_rng(sim.seed * 7 + 11)
        cand = np.argwhere(self.cap[:, :, 1] > 20)
        if len(cand) == 0:
            return
        p = hill[cand[:, 0], cand[:, 1]] + 0.1
        M = sim.magic
        for k in rng.choice(len(cand), min(20, len(cand)), replace=False, p=p / p.sum()):
            ry, rx = (int(v) for v in cand[k])
            lv = int(rng.integers(1, LEVELS))
            amt = float(rng.integers(400, 1500))
            M.deposits.append({"id": len(M.deposits), "x": rx * CELL + CELL // 2, "y": ry * CELL + CELL // 2, "kind": ORES[int(rng.choice(3, p=[0.5, 0.35, 0.15]))],
                               "amount": amt, "state": "未発見", "level": lv})
            M.ore_initial += amt

    # ---------- 集落と地下 ----------
    def region(self, st):
        return min(self.R - 1, st["y"] // CELL), min(self.R - 1, st["x"] // CELL)

    def code(self, r) -> int:
        return r[0] * self.R + r[1] + 1                       # 人の ug に入れる番号（0 は地上）

    def people(self, r):
        s = self.sim
        return np.nonzero((s.ug[: s.n] == self.code(r)) & s.alive[: s.n])[0]

    def site(self, st):
        """集落の地域の坑道（持ち主がこの集落なら）。"""
        sv = self.sites.get(self.region(st))
        return sv if sv and sv["st"] == st["id"] else None

    def can_dig(self, st) -> bool:
        from .tech import has
        if not has(st, T_TUNNEL):
            return False
        r = self.region(st)
        return bool((self.dug[r] < 0.9 * self.cap[r] - 1e-9).any()) or bool(self._deep_in(r))

    def rooms(self, st) -> int:
        sv = self.site(st)
        return int(self.dug[self.region(st)].sum() * ROOMS_PER_VOL) if sv and sv["city"] and sv["decay"] <= EVACUATE else 0

    def _deep_in(self, r):
        return [dp for dp in self.sim.magic.deposits if dp.get("level", 0) > 0 and dp["amount"] > 0
                and dp["y"] // CELL == r[0] and dp["x"] // CELL == r[1] and self.dug[r][dp["level"]] >= REACH_VOL]

    def _claim(self, st):
        """地域の坑道を使う。持ち主がいなければこの集落が引き継ぐ（古い坑道の再利用）。"""
        s = self.sim
        r = self.region(st)
        sv = self.sites.get(r)
        if sv and sv["st"] != st["id"]:
            owner = s.settle.list[sv["st"]] if 0 <= sv["st"] < len(s.settle.list) else None
            if owner is not None and owner["alive"]:
                return None
            sv.update(st=st["id"], decay=0.0)
            self.stats["reused"] += 1
            s.event(f"{st['name']}が古い坑道を引き継いだ", settlement=st["id"])
        if sv is None:
            sv = {"st": st["id"], "city": False, "decay": 0.0, "entrances": 0, "since": s.t, "lang": st.get("lang")}
            self.sites[r] = sv
            if self.dug[r].sum() > 1:
                self.stats["reused"] += 1
                s.event(f"{st['name']}が昔の坑道の跡を見つけて使い始めた", settlement=st["id"])
        return sv

    # ---------- 毎回 ----------
    def step(self):
        s = self.sim
        from . import growth as G
        for st in s.settle.list:
            if not st["alive"] or not self.can_dig(st):
                continue
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
            miners = int(np.count_nonzero(s.job[mem] == G.J_MINER))
            if miners == 0:
                continue
            sv = self._claim(st)
            if sv is None:
                continue
            self._entrances(st, sv)
            if sv["decay"] > 0:                                   # 傷みがあれば掘らない（修繕が先）
                self.stats["dig_stopped"] = self.stats.get("dig_stopped", 0) + 1
            else:
                self._dig(st, sv, miners)
                self._mine_deep(st, sv, miners)
            self._city(st, sv)
        self._upkeep()
        self._place_people()
        self._depths()

    def _depths(self):
        """地下の魔物とダンジョン（GPT_TASK:011。値は暫定）: いちばん深い層まで掘った坑道は、
        近くのダンジョンにつながることがあり（記録）、まれに地下の魔力から魔物が生まれて出てくる（土地の魔力を使う）。"""
        s = self.sim
        from .monsters import KINDS
        for r, sv in self.sites.items():
            if self.dug[r][LEVELS - 1] < REACH_VOL:
                continue
            owner = s.settle.list[sv["st"]] if 0 <= sv["st"] < len(s.settle.list) else None
            if owner is None or not owner["alive"]:
                continue
            if sv.get("dungeon") is None:
                for d in s.dungeons.list:
                    if d["alive"] and abs(d["x"] - owner["x"]) + abs(d["y"] - owner["y"]) <= 16:
                        sv["dungeon"] = d["id"]
                        self.stats["dungeon_links"] = self.stats.get("dungeon_links", 0) + 1
                        s.event(f"{owner['name']}の坑道が{d['name']}につながった", settlement=owner["id"], level=2)
                        break
            if s.rng.random() < 0.01:
                need = KINDS["ゴブリン"]["mana"]
                got = s.magic.use_land(owner, need)
                if got >= need - 1e-9:
                    s.monsters.stats["spawn_mana"] += got
                    m = s.monsters.new("ゴブリン", owner["x"], owner["y"])
                    m["comp"] = int(s.comp[owner["y"], owner["x"]])
                    m["from_depths"] = True
                    s.monsters.stats["spawned"] += 1
                    self.stats["depth_monsters"] = self.stats.get("depth_monsters", 0) + 1
                    s.event(f"{owner['name']}の坑道の奥から魔物が出てきた", settlement=owner["id"], monster=m["id"])


    def _dig(self, st, sv, miners):
        r = self.region(st)
        vol = min(DIG_RATE * miners, st["wood"] / SUPPORT_WOOD)
        for half in (0.5, 0.9):                                 # 浅い階層から半分まで → それから広げる
            for lv in range(LEVELS):
                if vol <= 1e-9:
                    break
                room = max(0.0, half * self.cap[r][lv] - self.dug[r][lv])
                d = min(vol, room)
                if d <= 0:
                    continue
                self.dug[r][lv] += d
                st["wood"] -= d * SUPPORT_WOOD
                self.stats["support_wood"] += d * SUPPORT_WOOD
                self.stats["dug"] += d
                vol -= d
                if lv > 0 and self.dug[r][lv] - d < REACH_VOL <= self.dug[r][lv]:
                    self.sim.event(f"{st['name']}の坑道が地下{lv + 1}層に届いた", settlement=st["id"])

    def _entrances(self, st, sv):
        from .tech import has
        want = 1 + int(has(st, 7)) + int(has(st, 8))
        while sv["entrances"] < want and st["wood"] >= ENTRANCE_WOOD:
            st["wood"] -= ENTRANCE_WOOD
            sv["entrances"] += 1
            self.stats["entrance_wood"] += ENTRANCE_WOOD
            self.stats["entrances"] += 1

    def _mine_deep(self, st, sv, miners):
        """深い鉱脈を掘り、入口から地上へ運び出す（運べる量が上限）。"""
        s = self.sim
        deep = self._deep_in(self.region(st))
        if not deep or sv["entrances"] == 0:
            return
        haul = HAUL * sv["entrances"]
        share = 0.5 if s.magic.deposits_in(st) else 1.0          # 地上の鉱脈もあれば半分ずつ
        want = 0.5 * miners * share
        if want > haul:
            self.stats["haul_blocked"] += want - haul
        want = min(want, haul)
        for dp in deep:
            take = min(dp["amount"], want / len(deep))
            dp["amount"] -= take
            st["ore"] = st.get("ore", 0.0) + take
            s.magic.stats["ore_mined"] += take
            self.stats["deep_ore"] += take
            if dp["state"] == "未発見":
                dp["state"] = "採掘中"
                s.event(f"{st['name']}が地下{dp['level'] + 1}層で{dp['kind']}の鉱脈を見つけた", settlement=st["id"])
            if dp["amount"] <= 1e-9:
                dp["state"] = "枯渇"

    def _city(self, st, sv):
        from .tech import has
        r = self.region(st)
        if not sv["city"] and has(st, T_UG_CITY) and self.dug[r].sum() >= CITY_VOL:
            sv["city"] = True
            self.stats["cities"] += 1
            self.sim.event(f"{st['name']}の地下に都市ができた", settlement=st["id"])

    def _place_people(self):
        """地下にいる人を決める（1 人ずつ）: 鉱夫は坑道へ、地下都市には住まいの数まで住民。避難・飢え・転職・離脱で地上へ。"""
        s = self.sim
        from . import growth as G
        n = s.n
        ug = s.ug[:n]
        alive = s.alive[:n]
        for r, sv in self.sites.items():
            c = self.code(r)
            owner = s.settle.list[sv["st"]] if 0 <= sv["st"] < len(s.settle.list) else None
            here = np.nonzero((ug == c) & alive)[0]
            if owner is None or not owner["alive"] or sv["decay"] > EVACUATE:
                if here.size:
                    self._surface(here, owner)                   # 持ち主がいない・傷みがひどい: 全員地上へ（避難）
                    if owner is not None and owner["alive"]:
                        self.stats["evacuated"] = self.stats.get("evacuated", 0) + int(here.size)
                        s.event(f"{owner['name']}の地下が危ないので{here.size}人が地上へ避難した", settlement=owner["id"])
                continue
            mem = (s.settle.home[:n] == owner["id"]) & alive & ~s.aboard[:n]
            out = here[(s.settle.home[here] != owner["id"]) | s.aboard[here] | (s.hunger[here] >= HUNGRY_OUT)]
            if out.size:
                self._surface(out, owner)                        # 所属が変わった・飢えた人は地上へ
            here = np.nonzero((ug == c) & alive)[0]
            miners = np.nonzero(mem & (s.job[:n] == G.J_MINER))[0]
            go = miners[(ug[miners] != c) & (s.hunger[miners] < HUNGRY_OUT)]
            left = here[(s.job[here] != G.J_MINER)]
            rooms = int(self.dug[r].sum() * ROOMS_PER_VOL) if sv["city"] else 0
            if left.size > rooms:                                # 住まいより多い住民は地上へ
                self._surface(left[rooms:], owner)
            free = rooms - min(left.size, rooms)
            if free > 0:
                cand = np.nonzero(mem & (ug == 0) & (s.job[:n] != G.J_MINER) & (s.hunger[:n] < HUNGRY_OUT))[0]
                go = np.concatenate([go, cand[:free]])
            if go.size:
                self._below(go, r, owner)

    def sync(self):
        """毎ティックの最後: 所属が変わった人・船に乗った人・持ち主のいない坑道の人は地上へ（二重生活をさせない）。"""
        s = self.sim
        n = s.n
        ug = s.ug[:n]
        if not ug.any():
            return
        own = np.full(self.R * self.R + 1, -2, np.int64)
        for r, sv in self.sites.items():
            own[self.code(r)] = sv["st"]
        bad = np.nonzero((ug > 0) & ((s.settle.home[:n] != own[ug]) | s.aboard[:n]))[0]
        if bad.size:
            s.ug[bad] = 0
            self.stats["left"] = self.stats.get("left", 0) + int(bad.size)

    def _below(self, ids, r, st):
        s = self.sim
        s.ug[ids] = self.code(r)
        lv = int(np.argmax(self.dug[r] > 1e-9)) if (self.dug[r] > 1e-9).any() else 0
        s.ug_lv[ids] = lv
        s.x[ids], s.y[ids] = st["x"], st["y"]                    # 入口の位置
        s.tx[ids], s.ty[ids] = st["x"], st["y"]

    def _surface(self, ids, st):
        s = self.sim
        s.ug[ids] = 0
        if st is not None:
            s.x[ids], s.y[ids] = st["x"], st["y"]                # 入口から出る

    def _upkeep(self):
        s = self.sim
        for r, sv in self.sites.items():
            vol = float(self.dug[r].sum())
            if vol <= 1e-9:
                continue
            owner = s.settle.list[sv["st"]] if 0 <= sv["st"] < len(s.settle.list) else None
            if owner is None or not owner["alive"]:
                self._collapse(r, ABANDON_DECAY)                   # 持ち主のいない坑道は少しずつ崩れる
                continue
            need = UPKEEP * vol * (2 if sv["city"] else 1)
            pay = min(need, owner["wood"])
            owner["wood"] -= pay
            self.stats["upkeep_wood"] += pay
            if pay < need - 1e-9:
                if sv["decay"] == 0:
                    s.event(f"{owner['name']}の地下で支えが傷み始めた（木材が足りない。掘るのをやめて修繕する）", settlement=owner["id"])
                sv["decay"] = min(1.0, sv["decay"] + 0.1)
                self.stats["warnings"] = self.stats.get("warnings", 0) + 1
            else:
                fix = min(sv["decay"], 0.1)                      # 修繕（木材があれば傷みを直す。掘るより先）
                cost = fix * UPKEEP * vol * 10
                if fix > 0 and owner["wood"] >= cost:
                    owner["wood"] -= cost
                    self.stats["upkeep_wood"] += cost
                    sv["decay"] -= fix
                    self.stats["repairs"] = self.stats.get("repairs", 0) + 1
            if sv["decay"] > 0 and s.rng.random() < 0.01 + 0.05 * sv["decay"]:
                self.cave_in(owner, sv, 0.1, "維持が足りず")

    def _collapse(self, r, frac):
        lost = self.dug[r] * frac
        self.dug[r] -= lost
        self.stats["collapsed"] += float(lost.sum())

    def cave_in(self, st, sv, frac, why):
        """落盤: 掘った所の一部が崩れ、地下にいた人（地下都市の住民・鉱夫）が亡くなることがある。"""
        s = self.sim
        from . import growth as G
        r = self.region(st)
        self._collapse(r, frac)
        self.stats["cave_ins"] += 1
        below = self.people(r)                                   # その時、その坑道にいた人だけ
        die = below[s.rng.random(below.size) < frac]
        if die.size:
            s.alive[die] = False
            s.ug[die] = 0
            s.mark_dead(die, 10)
            self.stats["deaths_cave"] += int(die.size)
        if sv["city"] and self.dug[r].sum() < CITY_VOL:
            sv["city"] = False
            self.stats["cities"] -= 1
        s.event(f"{st['name']}の地下で落盤が起きた（{why}・{die.size}人が亡くなった）", settlement=st["id"])

    # ---------- 終焉 ----------
    def sheltered(self, st, mem):
        """地下にいる人（災害の被害が小さい）。"""
        return mem[self.sim.ug[mem] > 0]

    def on_strike(self):
        from .tech import has
        s = self.sim
        for r, sv in list(self.sites.items()):
            owner = s.settle.list[sv["st"]] if 0 <= sv["st"] < len(s.settle.list) else None
            if owner is None or not owner["alive"]:
                self._collapse(r, 0.3)
                continue
            if s.rng.random() < (0.15 if has(owner, 16) else 0.3):
                self.cave_in(owner, sv, 0.3, "大災害で")

    def legacy(self, season):
        """全滅の後: 坑道は崩れて 6 割が残る。地下都市・大きな坑道は遺跡になる。"""
        s = self.sim
        ruins = []
        for r, sv in self.sites.items():
            vol = float(self.dug[r].sum())
            if vol < 40:
                continue
            ruins.append({"id": f"S{season}-U{r[0]}_{r[1]}", "season": season, "name": f"{s.settle.list[sv['st']]['name']}の" + ("地下都市" if sv["city"] else "坑道"),
                          "x": int(r[1] * CELL + CELL // 2), "y": int(r[0] * CELL + CELL // 2), "kind": "地下都市" if sv["city"] else "坑道跡",
                          "books": 0, "houses": 0, "state": 0.5, "materials": vol * 0.1, "lang": sv.get("lang"),
                          "decoded": 0.0, "found_by": None, "fate": None, "underground": True,
                          "entrance": [int(s.settle.list[sv["st"]]["x"]), int(s.settle.list[sv["st"]]["y"])]})
        return {"dug": self.dug * 0.6, "collapsed_interlude": float(self.dug.sum() * 0.4)}, ruins

    def apply(self, lg):
        if not lg:
            return
        self.dug = np.minimum(np.asarray(lg["dug"], float), self.cap)
        self.dug_initial = float(self.dug.sum())

    # ---------- 検算 ----------
    def audit(self) -> dict:
        s = self.sim
        n = s.n
        a = s.alive[:n]
        ug = s.ug[:n]
        listed = sum(int(self.people(r).size) for r in self.sites)
        bad = 0
        for r, sv in self.sites.items():                        # 地下の人は坑道の持ち主の集落の人だけ
            p = self.people(r)
            bad += int((s.settle.home[p] != sv["st"]).sum())
        return {"ug_volume": float(self.dug.sum()) - (self.dug_initial + self.stats["dug"] - self.stats["collapsed"]),
                "ug_over_cap": float(np.maximum(0.0, self.dug - self.cap - 1e-9).sum()),
                "ug_people": float(int(((ug > 0) & a).sum()) - listed),          # 人ごとの記録 = 坑道ごとの人数
                "ug_double": float(int(((ug > 0) & a & s.aboard[:n]).sum()) + bad)}   # 船と地下の両方・別の集落の人

    def summary_people(self) -> int:
        s = self.sim
        return int(((s.ug[: s.n] > 0) & s.alive[: s.n]).sum())

    def audit_scale(self) -> dict:
        return {"ug_volume": max(1.0, self.dug_initial + self.stats["dug"]), "ug_over_cap": 1.0, "ug_people": 1.0, "ug_double": 1.0}

    def summary(self) -> dict:
        return {"掘った体積": round(float(self.dug.sum()), 1), "地下の上限": round(float(self.cap.sum()), 1),
                "坑道": len(self.sites), "地下都市": sum(1 for v in self.sites.values() if v["city"]),
                "入口": self.stats["entrances"], "深い鉱石": round(self.stats["deep_ore"], 1), "落盤": self.stats["cave_ins"],
                "落盤の死": self.stats["deaths_cave"], "引き継いだ坑道": self.stats["reused"], "地下にいる人": self.summary_people(),
                "避難": self.stats.get("evacuated", 0), "危険の知らせ": self.stats.get("warnings", 0), "修繕": self.stats.get("repairs", 0)}
