"""シーズン終焉・継承・転生（Issue #4・#10・#11、SPEC: シーズン終焉・シーズン間継承・英雄の神格化と転生・海陸比）。

時間の流れ（暫定。SPEC で「終焉の開始時刻・出生の停止/再開は未確定」。シーズンの長さに対する割合で決める）:
  0%〜      : 富士山から 1 分 1 人の出生（シーズンの終わりまで。合計は 1 分 1 人 × シーズンの長さ）
  80%（96h）: 予兆（地鳴り・噴煙）。神々が終焉を悟る。研究の進んだ集落は予測して備蓄を増やし、文献や装備を遺そうとする
  90%（108h）: 世界規模の自然災害（富士山の大噴火・大地震・連鎖噴火のどれか）。直接の被害（家・倉・人）と、
              世界の食料生産の崩壊（植物の収容力が数時間でほぼ 0 へ）。魔法や技術で直接の被害を減らすことはできる
  100%（120h）: 富士山の出生が止まる。残った人は蓄えと代替の食料を使い切り、食料不足で亡くなる（終焉期間。全滅の確認で終わる。安全の上限 12 時間）
  全滅の確認後: 次のシーズンへ継承（知的種族の人口 0・原始時代から）
  ※ 出生は 120h まで続くため、120h ちょうどに全滅はしない。「120h の後の終焉期間で全滅」を暫定とし、判断を仰ぐ（HANDOFF.md）
死者は記録なしに消さない（死因は「終焉の飢え」「災害」）。生存者の持ち越しはない。
"""
from __future__ import annotations

import numpy as np

from .config import FIXED
from .world import T

OMEN, STRIKE = 0.8, 0.9
CAUSES = ["富士山の大噴火", "大地震", "連鎖噴火"]
END_GRACE_H = 12.0         # 安全のための上限。終わりは「全滅の確認」で決める（実測は約 2〜3 時間）


class EndTimes:
    """シーズンの中の終焉の進行（予兆・災害・食料崩壊・全滅の確認）。"""

    def __init__(self, sim):
        self.sim = sim
        self.phase = "平時"
        self.cause = CAUSES[int(np.random.default_rng(sim.seed + 31 + sim.season * 7).integers(len(CAUSES)))]
        self.stats = {"deaths_disaster": 0, "deaths_end_starve": 0, "barrier": 0, "stockpile": 0, "books_saved": 0,
                      "food_cap_lost": 0.0, "land_changed": 0, "mana_lost": 0.0}
        self.extinct_t = None

    def season_s(self):
        return FIXED["season_hours"] * 3600

    def step(self):
        s = self.sim
        L = self.season_s()
        if self.phase == "平時" and s.t >= OMEN * L:
            self._omen()
        if self.phase == "予兆" and s.t >= STRIKE * L:
            self._strike()
        if self.phase in ("崩壊", "終焉期間"):
            self._collapse()
            if s.t >= L and self.phase == "崩壊":
                self.phase = "終焉期間"
                s.event("富士山からの出生が止まった（シーズンの終わり）")
        if self.phase == "終焉期間" and self.extinct_t is None and not s.alive[: s.n].any():
            self.extinct_t = s.t
            self.phase = "全滅"
            s.event(f"知的種族が死に絶えた（{self.cause}の後の食料の崩壊）")

    def done(self):
        """シーズンの終わり = 知的種族の全滅の確認。上限を過ぎても生存者がいれば、その数を記録して止める（消さない）。"""
        if self.phase == "全滅":
            return True
        if self.sim.t >= self.season_s() + END_GRACE_H * 3600:
            self.stats["survivors_at_cutoff"] = int(self.sim.alive[: self.sim.n].sum())
            return True
        return False

    # ---------- 予兆 ----------
    def _omen(self):
        s = self.sim
        self.phase = "予兆"
        s.event(f"大地が鳴り、富士山が煙を上げ始めた（予兆）。神々は世界の終わりを悟った")
        from .tech import has
        for st in s.settle.list:
            if not st["alive"]:
                continue
            if has(st, 19) or has(st, 16) or st["research"] > 3000:       # 暦・魔法理論・研究の進んだ集落は予測する
                st["foresee"] = True
                self.stats["stockpile"] += 1
                if has(st, 9):
                    st["books"] = int(st.get("books", 0)) | int(st.get("known", 0))   # 知識を文献に遺す
                    self.stats["books_saved"] += 1
                s.event(f"{st['name']}の人々は滅びを予感し、備えと記録を始めた", settlement=st["id"])

    # ---------- 災害 ----------
    def _strike(self):
        s, w = self.sim, self.sim.world
        self.phase = "崩壊"
        s.event(f"{self.cause}が起きた。世界中で作物が育たなくなっていく")
        from .tech import has
        fx, fy = w.fuji
        ys, xs = np.mgrid[0:w.h, 0:w.w]
        d = np.hypot(xs - fx, ys - fy)
        # 地形の変化（収支を記録）: 噴火は富士山のまわりの海が陸に、地震は海沿いが沈む
        before = int(w.walkable.sum())
        if "噴火" in self.cause:
            rise = (d < 40) & (w.terrain == T["海洋"]) & (s.rng.random((w.h, w.w)) < 0.3)
            w.terrain[rise] = T["山岳"]
        else:
            coast = (w.terrain != T["海洋"]) & (s.rng.random((w.h, w.w)) < 0.02)
            near_sea = np.zeros_like(coast)
            sea = w.terrain == T["海洋"]
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                near_sea |= np.roll(np.roll(sea, dy, 0), dx, 1)
            w.terrain[coast & near_sea] = T["海洋"]
        self._refresh_terrain()
        self.stats["land_changed"] = int(w.walkable.sum()) - before
        # 直接の被害: 家・倉・人（魔法理論を知る集落は結界で被害を半分に）
        for st in s.settle.list:
            if not st["alive"]:
                continue
            shield = 0.5 if has(st, 16) else 1.0
            if shield < 1:
                self.stats["barrier"] += 1
            dist = abs(st["x"] - fx) + abs(st["y"] - fy)
            hit = shield * (0.6 if dist < 60 else 0.25)
            lost = int(st["houses"] * hit)
            st["houses"] -= lost
            s.settle.stats["houses_lost"] += lost
            gone = st["store"] * hit * 0.5
            st["store"] -= gone
            s.settle.stats["spoiled"] = s.settle.stats.get("spoiled", 0.0) + gone   # 倉の食料が失われた（傷んだ扱い）
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
            die = mem[s.rng.random(mem.size) < hit * 0.15]
            s.alive[die] = False
            self.stats["deaths_disaster"] += int(die.size)
        drop = float(s.magic.mana.sum()) * 0.5                             # 終焉で自然の魔力も減る
        s.magic.mana *= 0.5
        s.magic.stats["mana_used"] += drop
        self.stats["mana_lost"] += drop

    def _refresh_terrain(self):
        s, w = self.sim, self.sim.world
        from .config import PARAMS, TERRAINS
        w.walkable = w.terrain != T["海洋"]
        w.cost = np.array([PARAMS["move_cost"][n] for n in TERRAINS], np.float32)[w.terrain]
        w.food_cap = np.where(w.walkable, w.food_cap, 0).astype(np.float32)
        w.food = np.minimum(w.food, w.food_cap)
        s.magic.cap = np.where(w.walkable, s.magic.cap, 0.0)
        over = float(np.maximum(0.0, s.magic.mana - s.magic.cap).sum())
        s.magic.mana = np.minimum(s.magic.mana, s.magic.cap)
        s.magic.stats["mana_used"] += over
        from .sim import land_components
        s.comp = land_components(w.walkable)

    def _collapse(self):
        """食料生産の崩壊: 災害からシーズンの終わりまでに、植物の収容力と回復がちょうど 0 になる（灰・地割れ・寒冷化）。
        終焉期間には植物は育たず、倉の食料も灰と腐敗で 1 回ごとに 2 割失われる。草食の動物も飢え、食物連鎖ごと崩れる。"""
        s, w = self.sim, self.sim.world
        if not hasattr(self, "cap0"):
            self.cap0, self.reg0, self.t0 = w.food_cap.copy(), w.regen.copy(), s.t
        L = self.season_s()
        frac = float(np.clip((s.t - self.t0) / max(1.0, L - self.t0), 0, 1))
        before = float(w.food_cap.sum())
        w.food_cap = (self.cap0 * (1 - frac)).astype(np.float32)
        w.regen = (self.reg0 * (1 - frac)).astype(np.float32)
        w.food = np.minimum(w.food, w.food_cap)
        self.stats["food_cap_lost"] += max(0.0, before - float(w.food_cap.sum()))
        if s.t >= L:
            for st in s.settle.list:
                if st["alive"] and st["store"] > 0:
                    gone = st["store"] * 0.2
                    st["store"] -= gone
                    s.settle.stats["spoiled"] = s.settle.stats.get("spoiled", 0.0) + gone
                    self.stats["store_lost"] = self.stats.get("store_lost", 0.0) + gone
            E = s.ecology                                       # 植物が育たないので、動物も飢えて減る（食物連鎖ごと崩れる）
            for k in range(E.pop.shape[0]):
                E._sub(k, E.pop[k] * 0.4, "starved")

    def on_starve(self, n):
        if self.phase in ("崩壊", "終焉期間", "全滅"):
            self.stats["deaths_end_starve"] += int(n)

    def summary(self):
        return {"段階": self.phase, "原因": self.cause, **{k: round(v, 1) if isinstance(v, float) else v for k, v in self.stats.items()}}


# ======================= 継承 =======================

def make_legacy(sim) -> dict:
    """シーズンの終わりに、次のシーズンへ引き継ぐもの（と、引き継がないものの記録）をまとめる。"""
    s, w = sim, sim.world
    season = s.season
    ruins = list(getattr(s, "ruins", []))
    for st in s.settle.list:                                   # 集落は遺跡になる（住民はいない）
        ruins.append({"id": f"S{season}-R{st['id']}", "season": season, "name": st["name"], "x": st["x"], "y": st["y"],
                      "kind": "都市" if st.get("peak", 0) >= 150 else ("村" if st.get("peak", 0) >= 30 else "集落"),
                      "books": int(st.get("books", 0)), "houses": int(st.get("houses", 0)), "state": 0.6 if st.get("foresee") else 0.4,
                      "decoded": 0.0, "found_by": None, "fate": None})
    roads = [{"a": [k[0], k[1]], "season": season} for k in s.economy.log.roads]
    items = s.equipment.items
    kept, decayed = 0, 0
    for it in items:                                            # 名品・伝説（神器）は残り、普通の品は朽ちる（記録する）
        if not it["alive"]:
            continue
        if it["q"] >= 3 or it.get("name"):
            st_id = None
            wh = it["where"]
            if wh[0] == "s":
                st_id = wh[1]
            elif wh[0] == "p":
                h = int(s.settle.home[wh[1]])
                st_id = h if h >= 0 else None
                it["past_owner_soul"] = f"soul-S{season}-P{wh[1]}"   # 持ち主の魂（転生した時の目覚めのきっかけ）
            it["where"] = ("遺跡", f"S{season}-R{st_id}") if st_id is not None else ("地面",)
            it["history"].append((f"S{season}", "持ち主が絶えて残された"))
            kept += 1
        else:
            it["alive"] = False
            it["where"] = ("朽ちた", f"S{season}")
            it["history"].append((f"S{season}", "シーズンの終わりに朽ちた"))
            decayed += 1
    L = s.legends
    souls = dict(L.souls)
    for c in L.reincarnation:                                  # 転生の候補（神格化した魂は除く）
        sid = c["soul"]
        souls.setdefault(sid, {"lives": [sid], "hero_count": 1, "deify_next": False})
        souls[sid]["candidate"] = True
        souls[sid]["ranks"] = s.ranks[sid].copy() if isinstance(sid, int) and sid < s.n else souls[sid].get("ranks")
        souls[sid]["exp"] = s.exp[sid].copy() if isinstance(sid, int) and sid < s.n else souls[sid].get("exp")
    deified = {g.get("hero") for g in s.religion.gods if g.get("hero") is not None}
    for sid in deified:
        if sid in souls:
            souls[sid]["deified"] = True
            souls[sid]["candidate"] = False
    perm_souls = {}
    for sid, v in souls.items():                               # 魂 ID を世界で一意の文字列に
        key = sid if isinstance(sid, str) else f"soul-S{season}-P{sid}"
        v = dict(v)
        v["lives"] = [x if isinstance(x, str) else f"S{season}-P{x}" for x in v.get("lives", [])]
        perm_souls[key] = v
    for g in s.religion.gods:                                  # 神は死なない（信者は全員亡くなったので休眠）
        if g["state"] == "活動":
            g["state"] = "休眠"
            g["history"].append((f"S{season}", "信者が絶えて休眠した（世界の終わり）"))
        if g.get("hero") is not None and not isinstance(g["hero"], str):
            g["hero"] = f"S{season}-P{g['hero']}"
    history = {"season": season, "cause": s.endtimes.cause, "events": [dict(e, id=f"S{season}-E{i}") for i, e in enumerate(s.events)],
               "battles": s.combat.history, "achievements": s.combat.achievements, "inventions": s.tech.first,
               "nations": [{k: v for k, v in n.items() if k not in ("pv", "last", "fin_last")} for n in s.nations.list],
               "heroes": {f"S{season}-P{k}": v for k, v in L.heroes.items()}, "titles": L.title_log,
               "endtimes": s.endtimes.summary(), "population_end": int(s.alive[: s.n].sum()),
               "survivors": [f"S{season}-P{i}" for i in range(s.n) if s.alive[i]],   # 上限で止めた時の生存者（記録する。引き継がない）
               "deaths": {"寿命": s.stats["deaths_age"], "餓死": s.stats["deaths_starve"], "病死": s.tech.stats["deaths_disease"],
                          "戦死": s.nations.stats["deaths_war"], "魔物": s.monsters.stats["deaths_monster"],
                          "災害": s.endtimes.stats["deaths_disaster"], "終焉の飢え": s.endtimes.stats["deaths_end_starve"]}}
    return {"version": 1, "season": season, "seed": s.seed,
            "world": {"terrain": w.terrain.copy(), "elev": w.elev.copy(), "fuji": w.fuji, "food_cap_end": w.food_cap.copy(),
                      "wood": w.wood.copy(), "wood_cap": w.wood_cap.copy(),
                      "land_ratio": float(w.walkable.mean())},
            "mana": s.magic.mana.copy(), "mana_cap": s.magic.cap.copy(), "deposits": [dict(d) for d in s.magic.deposits],
            "animals": s.ecology.pop.copy(), "extinct": dict(s.ecology.extinct),
            "monsters": s.monsters.list, "dungeons": s.dungeons.list, "items": items, "gods": s.religion.gods,
            "souls": perm_souls, "ruins": ruins, "roads": list(getattr(s, "old_roads", [])) + roads,
            "history": list(getattr(s, "past", [])) + [history],
            "ledger": {"items_kept": kept, "items_decayed": decayed}}


def apply_legacy(sim, lg: dict):
    """新しいシーズンの世界に、引き継いだものを置く。知的種族の人口は 0・原始時代（国・会社・通貨・知識はない）。"""
    s, w = sim, sim.world
    W = lg["world"]
    w.terrain = W["terrain"].copy()
    w.elev = W["elev"].copy()
    w.fuji = tuple(W["fuji"])
    from .config import PARAMS, TERRAINS
    w.walkable = w.terrain != T["海洋"]
    cap = np.array([PARAMS["food_cap"][n] for n in TERRAINS], np.float32)[w.terrain]
    reg = np.array([PARAMS["food_regen"][n] for n in TERRAINS], np.float32)[w.terrain]
    w.food_cap, w.regen = cap, reg                              # 食料の生産は自然に戻る（自然回復として記録）
    w.base_food_cap, w.base_regen = cap.copy(), reg.copy()
    s.season_ledger = {"food_cap_recovered": float(cap.sum()) - float(np.where(w.walkable, W["food_cap_end"], 0).sum())}   # 灰が流れ、自然に戻った量
    w.food = cap * 0.6
    w.cost = np.array([PARAMS["move_cost"][n] for n in TERRAINS], np.float32)[w.terrain]
    w.wood, w.wood_cap = W["wood"].copy(), W["wood_cap"].copy()
    w.owner = np.full_like(w.owner, -1)
    from .sim import land_components
    s.comp = land_components(w.walkable)
    fx, fy = w.fuji
    s.fuji_comp = s.comp[fy, fx]
    s.reach = np.argwhere(s.comp == s.fuji_comp)
    s.explored = np.zeros_like(w.walkable)
    # 魔力: 残りを引き継ぎ、シーズンの間の自然回復は記録する（容量は超えない）
    M = s.magic
    M.cap = np.where(w.walkable, lg["mana_cap"], 0.0)
    M.mana = np.minimum(M.cap, lg["mana"])
    rec = float((M.cap * 0.5 - M.mana).clip(min=0).sum())
    M.mana = np.maximum(M.mana, M.cap * 0.5)                     # 間の時代に容量の半分まで戻る
    M.initial = float(M.mana.sum())
    s.season_ledger["mana_interlude_regen"] = rec
    M.deposits = [dict(d) for d in lg["deposits"]]              # 鉱脈は残り量のまま（無条件に復活しない）
    M.ore_initial = float(sum(d["amount"] for d in M.deposits))
    E = s.ecology
    E.pop = lg["animals"].copy()
    E.initial = E.pop.sum(axis=(1, 2)).copy()
    E.extinct = dict(lg["extinct"])
    Mo = s.monsters
    Mo.list = lg["monsters"]
    alive = sum(1 for m in Mo.list if m["alive"])
    Mo.stats.update(spawned=alive, bred=0, died=0, from_dungeon=0)    # 引き継いだ生きている魔物を始まりの数に
    for m in Mo.list:
        m["comp"] = int(s.comp[m["y"], m["x"]]) if 0 <= m["y"] < w.h else -1
        if m["alive"] and not w.walkable[m["y"], m["x"]]:
            Mo.die(m["id"], "地形の変化で住む場所を失った")
            Mo.stats["spawned"] += 0
    D = s.dungeons
    D.list = lg["dungeons"]
    D.stats["dungeon_monsters"] = sum(fl["monsters"] for d in D.list for fl in d["floors"])
    D.stats["ore_total"] = sum(fl["ore"] for d in D.list for fl in d["floors"])
    D.stats["stone_total"] = sum(fl["stone"] for d in D.list for fl in d["floors"])
    Eq = s.equipment
    Eq.items = lg["items"]
    Eq.stats["made"] = sum(1 for it in Eq.items if it["alive"])
    Eq.stats["broken"] = 0
    R = s.religion
    R.gods = lg["gods"]
    R.stats["prayer_total"] = sum(g["faith"] for g in R.gods)     # 引き継いだ信仰の量を始まりに
    s.legends.souls_perm = lg["souls"]
    s.ruins = lg["ruins"]
    s.old_roads = lg["roads"]
    s.past = lg["history"]


# ======================= 新しいシーズンでの継承の発見と転生 =======================

class Inheritance:
    """遺跡の発見・解読・破壊・信仰対象化、遺物の発見、古い神の再信仰、英雄の転生（富士出生の枠の中だけ）。"""

    def __init__(self, sim):
        self.sim = sim
        self.stats = {"ruins_found": 0, "decoded": 0, "knowledge_regained": 0, "ruins_scavenged": 0, "ruins_revered": 0,
                      "relics_found": 0, "reincarnated": 0, "awakened": 0, "old_gods_revived": 0, "deified_two_lives": 0}
        self.assigned: set[str] = set()
        self.on_fuji_birth_p = 0.02

    def on_fuji_birth(self, i):
        """富士山の出生の時、転生を待つ魂がいれば、まれにその魂として生まれる（出生の数は増えない）。"""
        s = self.sim
        souls = getattr(s.legends, "souls_perm", {})
        cand = [k for k, v in souls.items() if v.get("candidate") and not v.get("deified") and k not in self.assigned]
        if not cand or s.rng.random() > self.on_fuji_birth_p:   # 富士出生のうち、まれに転生（暫定 2%）
            return
        k = cand[int(s.rng.integers(len(cand)))]
        v = souls[k]
        self.assigned.add(k)                                    # 同じシーズンで同じ魂が 2 回生まれることはない
        v["lives"].append(f"S{s.season}-P{i}")
        s.soul_of[i] = k
        if v.get("ranks") is not None:
            s.ranks[i] = v["ranks"]                             # 前世の才能（＝成長率）を引き継ぐ。能力・経験は 0 から
        self.stats["reincarnated"] += 1
        s.event(f"{i} は前世の英雄の魂（{k}）を宿して生まれた", person=int(i))

    def step(self):
        s = self.sim
        self._awaken()
        self._ruins()
        self._old_gods()

    def _awaken(self):
        """前世の記憶の目覚め: 大人になり、戦いで功績を挙げるか、前世の遺物に触れると、前世の能力の 3 割が戻る（累積の上乗せはしない）。"""
        s = self.sim
        for i, k in list(s.soul_of.items()):
            if k in s.awakened or not s.alive[i] or not s.adults(np.array([i]))[0]:
                continue
            v = s.legends.souls_perm[k]
            if s.kills[i] >= 3 or s.weapon[i] >= 0 and s.equipment.items[int(s.weapon[i])].get("past_owner_soul") == k:
                past = v.get("exp")
                if past is not None:
                    s.exp[i] = np.maximum(s.exp[i], past * 0.3)   # 現世の経験と比べて大きい方（足し算で強くしない）
                    s.gain(np.array([i]), 0, 0.0)
                s.awakened.add(k)
                self.stats["awakened"] += 1
                s.event(f"{i} が前世の記憶に目覚めた（{k}）", person=int(i))

    def _ruins(self):
        """集落の土地に古い遺跡があれば: 見つける → 文字を知れば少しずつ解読（知識の再発見）、知らなければ
        石材として壊す・恐れて祀る（信仰の対象）・放っておく。遺跡の装備は見つけた集落の武器庫へ。"""
        s = self.sim
        from .tech import BIT, has
        for r in s.ruins:
            if r.get("fate") == "壊された":
                continue
            for st in s.settle.list:
                if not st["alive"] or abs(st["x"] - r["x"]) + abs(st["y"] - r["y"]) > st.get("radius", 6):
                    continue
                if r["found_by"] is None:
                    r["found_by"] = f"S{s.season}-{st['name']}"
                    self.stats["ruins_found"] += 1
                    s.event(f"{st['name']}の人々が古い{r['kind']}の遺跡（{r['name']}・第{r['season']}期）を見つけた", settlement=st["id"])
                    self._relics(r, st)
                if has(st, 9) and r["books"] and r["state"] > 0:
                    r["decoded"] = min(1.0, r["decoded"] + 0.02 * (1 + st["research"] / 2000))
                    if r["decoded"] >= 1.0 and not r.get("read"):
                        r["read"] = True
                        new = int(r["books"]) & ~int(st.get("known", 0))
                        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & (s.job[: s.n] == 5))[0]
                        if mem.size and new:
                            ok = [k for k in range(64) if new >> k & 1]
                            from .tech import TECHS
                            ok = [k for k in ok if k in TECHS and all(has(st, q) for q in TECHS[k][2])]   # 前提を理解できる分だけ
                            for k in ok:
                                s.know[mem] |= BIT[k]
                            self.stats["knowledge_regained"] += len(ok)
                        self.stats["decoded"] += 1
                        s.event(f"{st['name']}が遺跡の古い文献を解読した（{r['name']}）", settlement=st["id"])
                elif not has(st, 9) and r.get("fate") is None and s.rng.random() < 0.01:
                    if s.rng.random() < 0.5:
                        r["fate"] = "壊された"
                        st["wood"] += r["houses"] * 0.5
                        s.settle.stats["wood_cut"] += r["houses"] * 0.5
                        self.stats["ruins_scavenged"] += 1
                        s.event(f"{st['name']}の人々は意味のわからない遺跡を壊し、石材と木材にした", settlement=st["id"])
                    else:
                        r["fate"] = "祀られた"
                        self.stats["ruins_revered"] += 1
                        s.event(f"{st['name']}の人々は古い遺跡を恐れ、祀るようになった", settlement=st["id"])
                break

    def _relics(self, r, st):
        s = self.sim
        for it in s.equipment.items:
            if it["alive"] and it["where"] == ("遺跡", r["id"]):
                it["where"] = ("s", st["id"])
                it["history"].append((f"S{s.season}", f"{st['name']}の人々が遺跡で見つけた"))
                self.stats["relics_found"] += 1
                if it.get("name"):
                    s.event(f"{st['name']}が遺跡で伝説の{it['kind']}「{it['name']}」を見つけた", settlement=st["id"], item=it["id"])

    def _old_gods(self):
        """古い神を祀った遺跡のそばの人々が、休眠した古い神を再び信じることがある（強制はしない）。"""
        s = self.sim
        sleeping = [g for g in s.religion.gods if g["state"] == "休眠"]
        if not sleeping:
            return
        for r in s.ruins:
            if r.get("fate") != "祀られた" or s.rng.random() > 0.02:
                continue
            g = sleeping[int(s.rng.integers(len(sleeping)))]
            st = next((x for x in s.settle.list if x["alive"] and abs(x["x"] - r["x"]) + abs(x["y"] - r["y"]) <= 8), None)
            if st is None:
                continue
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & (s.faith[: s.n] < 0))[0]
            take = mem[s.rng.random(mem.size) < 0.1]
            if take.size:
                s.faith[take] = g["id"]
                self.stats["old_gods_revived"] += 1
                s.event(f"{st['name']}の人々が遺跡に眠る古い神（{g['name']}）を信じ始めた", settlement=st["id"])

    def summary(self):
        return dict(self.stats)
