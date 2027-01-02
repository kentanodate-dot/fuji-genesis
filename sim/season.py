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

from . import growth as G

from .config import FIXED
from .underground import SHELTER as SHELTER_UG
from .world import T

OMEN, STRIKE = 0.8, 0.9
SURVEY_MAX = 4              # 1 つの遺跡で効く遺跡調査員の人数の上限（MUSE_TASK:041）
SURVEY_RESEARCH = 0.6       # 調査員 1 人が 1 回で集落の研究に足す量（研究者は 1 人 1 回 1 前後）
SURVEY_EXP = 1.0            # 調査員の研究の経験
SURVEY_WOOD = 0.25          # 調査員 1 人が 1 回で持ち帰る遺跡の材料
SURVEY_DECODE = 0.5         # 調査員 1 人ごとの解読の速さの上乗せ（上限まで）
CAUSES = ["富士山の大噴火", "大地震", "連鎖噴火"]
CUT_AFTER_END_H = 3.0      # 12/23 プロデューサー決定: 終焉期間に入って 3 時間で期を区切る（生存者の名簿の判定と同じ時点。残った人は名簿に残して旅を終える）
END_GRACE_H = 12.0         # 検証のための停止の上限（実運用は全滅まで続ける）。上限で止まったら移行しない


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
        sv = getattr(s, "survivors", None)
        if sv is not None:
            sv.step()                                         # 終焉の生存者の判定（3 時間の時点か、最後まで生きた者）
        if (self.phase == "終焉期間" and sv is not None and sv.judged and s.t >= L + CUT_AFTER_END_H * 3600
                and s.alive[: s.n].any()):                    # 区切り（12/23 決定）: 名簿に残った生存者を旅の終わりにして、全滅として締める
            ids = np.nonzero(s.alive[: s.n])[0]
            n_cut = int(ids.size)
            s.alive[ids] = False
            s.mark_dead(ids, 13)
            self.extinct_t = s.t
            self.phase = "全滅"
            self.stats["cut_survivors"] = n_cut
            s.event(f"終焉期間 {CUT_AFTER_END_H:g} 時間で第{s.season}期を区切った。生き延びた {n_cut} 人は名簿に残り、次の期でかならず生まれ変わる", level=3)

    def done(self):
        """シーズンの終わり = 知的種族の全滅の確認だけ（時間切れでは終わらない）。"""
        return self.phase == "全滅"

    def over_limit(self, limit_h=END_GRACE_H):
        """検証用の停止の上限を過ぎたか（過ぎても全滅でなければ、移行はしない）。"""
        return self.sim.t >= self.season_s() + limit_h * 3600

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
            p = np.full(mem.size, hit * 0.15)
            p[: s.underground.sheltered(st, mem).size] *= SHELTER_UG       # 地下都市に住む人は被害が小さい
            die = mem[s.rng.random(mem.size) < p]
            s.alive[die] = False
            s.mark_dead(die, 7)
            self.stats["deaths_disaster"] += int(die.size)
        s.underground.on_strike()                                          # 地下の落盤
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
        s.ocean.refresh()                                     # 海岸・魚の収容力・航路・港を作り直す
        if hasattr(self, "fishK0"):
            self.fishK0 = s.ocean.K.copy()

    def _collapse(self):
        """食料生産の崩壊: 災害からシーズンの終わりまでに、植物の収容力と回復がちょうど 0 になる（灰・地割れ・寒冷化）。
        終焉期間には植物は育たず、倉の食料も灰と腐敗で 1 回ごとに 2 割失われる。草食の動物も飢え、食物連鎖ごと崩れる。"""
        s, w = self.sim, self.sim.world
        if not hasattr(self, "cap0"):
            self.cap0, self.reg0, self.t0 = w.food_cap.copy(), w.regen.copy(), s.t
        L = self.season_s()
        frac = float(np.clip((s.t - self.t0) / max(1.0, L - self.t0), 0, 1))
        before = float(w.food_cap.sum())
        if not hasattr(self, "mcap0"):
            self.mcap0 = s.magic.cap.copy()
        newcap = self.mcap0 * (1 - frac)                    # 自然の魔力も枯れていく（不死族の糧もなくなる）
        over = float(np.maximum(0.0, s.magic.mana - newcap).sum())
        s.magic.cap = newcap
        s.magic.mana = np.minimum(s.magic.mana, newcap)
        s.magic.stats["mana_used"] += over
        self.stats["mana_lost"] += over
        if not hasattr(self, "fishK0"):
            self.fishK0 = s.ocean.K.copy()
        deep = s.ocean.deep                                  # 深い海（海岸から遠い）はわずかに残る（避難地）
        s.ocean.K = np.maximum(self.fishK0 * (1 - frac), np.where(deep, self.fishK0 * 0.02, 0.0))   # 海岸の近くは 0（漁で生き延びない）
        lost = np.maximum(0.0, s.ocean.fish - s.ocean.K)
        s.ocean.fish -= lost
        s.ocean.stats["fish_lost"] = s.ocean.stats.get("fish_lost", 0.0) + float(lost.sum())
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
            ids = np.nonzero(s.alive[: s.n])[0]
            near = np.zeros((E.R, E.R), bool)                    # 人のいる地域とその周り
            if ids.size:
                near[s.y[ids] // 16, s.x[ids] // 16] = True
                near = near | np.roll(near, 1, 0) | np.roll(near, -1, 0) | np.roll(near, 1, 1) | np.roll(near, -1, 1)
            for k in range(E.pop.shape[0]):                      # 人から遠い地域にわずかに残る（避難地。狩りで生き延びることはない）
                floor = np.where(near, 0.0, E.K[k] * 0.02)
                E._sub(k, np.maximum(0.0, (E.pop[k] - floor)) * 0.4 + np.where(near, E.pop[k] * 0.0, 0.0), "starved")

    def on_starve(self, n):
        if self.phase in ("崩壊", "終焉期間", "全滅"):
            self.stats["deaths_end_starve"] += int(n)

    def summary(self):
        return {"段階": self.phase, "原因": self.cause, **{k: round(v, 1) if isinstance(v, float) else v for k, v in self.stats.items()}}


# ======================= 継承 =======================

class NotExtinct(Exception):
    """全滅していないのに次のシーズンへ移ろうとした（移行しない）。"""


def finalize(sim):
    """最後の死亡のあと: 死後の英雄認定・神格化・装備の片付け・神の休眠を済ませる（保存の前に）。"""
    sim.legends.step()
    sim.equipment._orphans()
    sim.religion._dormancy()
    sv = getattr(sim, "survivors", None)
    if sv is not None:
        sv.finalize()                                         # 終焉の生存者の死亡の記録


def soul_key(sim, i):
    """人物 i の魂 ID。転生した人は前の生涯から続く魂、そうでなければこの生涯で生まれた魂。"""
    return sim.soul_of.get(i) or f"soul-S{sim.season}-P{i}"


def make_legacy(sim) -> dict:
    """シーズンの終わりに、次のシーズンへ引き継ぐもの（と、引き継がないものの記録）をまとめる。全滅していなければ作らない。"""
    s, w = sim, sim.world
    season = s.season
    if s.alive[: s.n].any() or s.endtimes.phase != "全滅":
        raise NotExtinct(f"第{season}期はまだ {int(s.alive[: s.n].sum())} 人が生きている（段階 {s.endtimes.phase}）")
    from .crafts import ensure as _ens, book as _book
    from .renown import ensure as _ensr
    _ens(s).season_end()                                       # 049: 作品・建物・従魔の期の終わり
    _ensr(s).season_end()
    ruins = list(getattr(s, "ruins", []))
    for st in s.settle.list:                                   # 集落は遺跡になる（住民はいない）
        ruins.append({"id": f"S{season}-R{st['id']}", "season": season, "name": st["name"], "x": st["x"], "y": st["y"],
                      "kind": "都市" if st.get("peak", 0) >= 150 else ("村" if st.get("peak", 0) >= 30 else "集落"),
                      "books": int(st.get("books", 0)), "houses": int(st.get("houses", 0)), "state": 0.6 if st.get("foresee") else 0.4,
                      "materials": float(st.get("houses", 0)) * 0.5, "lang": st.get("lang"),
                      "decoded": 0.0, "found_by": None, "fate": None})
    ug, ug_ruins = s.underground.legacy(season)                # 坑道は崩れて 6 割が残る。地下都市は遺跡に
    ruins.extend(ug_ruins)
    sea_end, port_ruins = s.ocean.legacy(season)                # 残った船・港（港跡は遺跡に）
    ruins.extend(port_ruins)
    ruins.extend(s.transport.legacy(season))                    # 橋・鉄道・空港の遺構（知識は渡さない）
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
                it["past_owner_soul"] = soul_key(s, wh[1])   # 持ち主の本来の魂（転生した時の目覚めのきっかけ）
            it["where"] = ("遺跡", f"S{season}-R{st_id}") if st_id is not None else ("地面",)
            it["history"].append((f"S{season}", "持ち主が絶えて残された"))
            rec = s.equipment._rec(it)                              # 045: 銘品の記録にも残す
            if rec is not None:
                rec["status"] = "遺跡に眠る" if st_id is not None else "地に残された"
                rec["events"].append({"t": f"S{season}の終わり", "text": f"第{season}期の終わりに持ち主が絶えて残された"})
            kept += 1
        else:
            it["alive"] = False
            it["where"] = ("朽ちた", f"S{season}")
            it["history"].append((f"S{season}", "シーズンの終わりに朽ちた"))
            decayed += 1
    L = s.legends
    perm_souls = {k: dict(v) for k, v in getattr(L, "souls_perm", {}).items()}   # 前の期から続く魂（そのまま持つ）
    for i, v in L.souls.items():                               # この期に生まれた魂（転生でない人）
        key = soul_key(s, i)
        if key in perm_souls:
            continue
        v = dict(v)
        v["lives"] = [f"S{season}-P{i}"]
        perm_souls[key] = v
    for c in L.reincarnation:                                  # 転生の候補（神格化した魂は除く）
        i = c["soul"]
        key = soul_key(s, i)
        v = perm_souls.setdefault(key, {"lives": [f"S{season}-P{i}"], "hero_count": 1, "deify_next": False})
        v["candidate"] = True
        v["ranks"] = s.ranks[i].copy()
        v["exp"] = s.exp[i].copy()
        v["job"] = int(s.job[i])                               # 前世の職業（目覚めの条件に使う）
        v["lang"] = int(s.lang[i])                             # 前世の言葉（古代文字を読める）
        v["lang2"] = int(s.lang2[i])
    for g in s.religion.gods:                                  # 神格化は魂 ID に結びつける
        h = g.get("hero")
        if h is not None and not isinstance(h, str):
            key = soul_key(s, h)
            perm_souls.setdefault(key, {"lives": [f"S{season}-P{h}"], "hero_count": 1})
            perm_souls[key]["deified"] = True
            perm_souls[key]["candidate"] = False
            g["hero_soul"] = key
    surv = getattr(s, "survivors", None)
    for r in (surv.roster if surv is not None else []):        # 終焉の生存者: 次の期の確定転生（才能だけ前世から）
        key = r["soul"]
        i = r["local"]
        v = perm_souls.setdefault(key, {"lives": [r["person"]], "hero_count": 0})
        v.update(survivor=f"S{season}", ranks=s.ranks[i].copy(), exp=s.exp[i].copy(), job=int(s.job[i]), lang=int(s.lang[i]),
                 lang2=int(s.lang2[i]), display_name=r["name"], default_name=r["default_name"], birth_name=r.get("birth_name"),
                 name_source=r.get("named_by") if r["name"] else None)
        if v.get("deified"):
            r["conflict"] = "神格化と確定転生の競合（判断待ち）"
    roster = surv.records() if surv is not None else []
    for g in s.religion.gods:                                  # 神は死なない（信者は全員亡くなったので休眠）
        if g["state"] == "活動":
            g["state"] = "休眠"
            g["history"].append((f"S{season}", "信者が絶えて休眠した（世界の終わり）"))
        if g.get("hero") is not None and not isinstance(g["hero"], str):
            g["hero"] = f"S{season}-P{g['hero']}"
    # 引き継ぎに入れるのは期ごとの要約だけ（全文は永続の歴史ファイル history_S{N}.jsonl。毎期の複製で容量が増えないように）
    history = {"season": season, "cause": s.endtimes.cause, "file": f"history_S{season}.jsonl", "events": len(s.events),
               "battles": len(s.combat.history), "inventions": len(s.tech.first), "nations": len(s.nations.list),
               "heroes": [f"S{season}-P{k}" for k in L.heroes],
               "endtimes": s.endtimes.summary(), "population_end": int(s.alive[: s.n].sum()),
               "survivors": [f"S{season}-P{i}" for i in range(s.n) if s.alive[i]],   # 上限で止めた時の生存者（記録する。引き継がない）
               "deaths": {"寿命": s.stats["deaths_age"], "餓死": s.stats["deaths_starve"], "病死": s.tech.stats["deaths_disease"],
                          "戦死": s.nations.stats["deaths_war"], "魔物": s.monsters.stats["deaths_monster"],
                          "災害": s.endtimes.stats["deaths_disaster"], "終焉の飢え": s.endtimes.stats["deaths_end_starve"],
                          "魔力の枯渇": s.peoples.stats["deaths_mana"], "海難": s.ocean.stats["drowned"], "落盤": s.underground.stats["deaths_cave"],
                          "殺人": s.law.stats["deaths_murder"], "刑死": s.law.stats["deaths_executed"]}}
    return {"version": 1, "season": season, "seed": s.seed,
            "crisis": {k: (list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v)
                       for k, v in getattr(s, "crisis", {}).items()},   # 大規模災害の記録（永久の地形の変更の履歴も次期へ・GPT_TASK:047）
            "world": {"terrain": w.terrain.copy(), "elev": w.elev.copy(), "fuji": w.fuji, "food_cap_end": w.food_cap.copy(),
                      "wood": w.wood.copy(), "wood_cap": w.wood_cap.copy(),
                      "land_ratio": float(w.walkable.mean())},
            "mana": s.magic.mana.copy(),
            # 魔力の容量は災害の前のもの（終焉で一時的に 0 になった容量を引き継ぐと、次の期に魔力が戻らない）。地形の変化（海）は 0
            "mana_cap": np.where(w.walkable, getattr(s.endtimes, "mcap0", s.magic.cap), 0.0), "deposits": [dict(d) for d in s.magic.deposits], "underground": ug, "sea_end": sea_end, "end_survivors": roster,
            "animals": s.ecology.pop.copy(), "extinct": dict(s.ecology.extinct),
            "monsters": s.monsters.list, "dungeons": s.dungeons.list, "items": items,
            "book": _book(s),                                          # 049: 職業・偉人・師弟・名家・作品・建物の記録は期をまたいで残す
            "meibutsu": list(s.equipment.__dict__.get("meibutsu", [])), "smiths": dict(s.equipment.__dict__.get("smiths", {})),   # 045: 銘品と鍛冶師の記録は期をまたいで残す
            "gods": s.religion.gods,
            "fish": s.ocean.fish.copy(),
            "souls": perm_souls, "ruins": ruins, "langs": s.language.langs, "fuji_w": s.peoples.next_weights(),
            "recognized": s.peoples.recognized,
            "species_seasons": list(getattr(s, "species_seasons", [])) + [{"season": season, "peak": dict(s.peoples.peak),
                                                                          "extinct": dict(s.peoples.extinct)}], "roads": list(getattr(s, "old_roads", [])) + roads,
            "history": list(getattr(s, "past", [])) + [history],
            "ledger": {"items_kept": kept, "items_decayed": decayed}}


def apply_legacy(sim, lg: dict):
    """新しいシーズンの世界に、引き継いだものを置く。知的種族の人口は 0・原始時代（国・会社・通貨・知識はない）。"""
    s, w = sim, sim.world
    W = lg["world"]
    if lg.get("crisis"):
        s.crisis = lg["crisis"]                    # 過去の期の記録・履歴・地図の版を引き継ぐ（一時の描画状態 wave は records の終了済みにだけ残らない）
        s.crisis["map_revision"] = int(s.crisis.get("map_revision", 0)) + 1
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
    rec = np.where(E.pop > 1e-6, np.maximum(0.0, E.K * 0.5 - E.pop), 0.0)   # 間の時代に、生き残った種は収容力の半分まで戻る
    E.pop = E.pop + rec
    s.season_ledger["animals_interlude"] = float(rec.sum())
    E.initial = E.pop.sum(axis=(1, 2)).copy()
    E.extinct = dict(lg["extinct"])
    Mo = s.monsters
    Mo.list = lg["monsters"]
    alive = sum(1 for m in Mo.list if m["alive"])
    Mo.stats.update(spawned=alive, bred=0, died=0, from_dungeon=0)    # 引き継いだ生きている魔物を始まりの数に
    for m in Mo.list:
        m["comp"] = int(s.comp[m["y"], m["x"]]) if 0 <= m["y"] < w.h else -1
        if m["alive"] and bool(w.walkable[m["y"], m["x"]]) == bool(m.get("sea")):   # 海の魔物は陸に、陸の魔物は海になった所では住めない
            Mo.die(m["id"], "地形の変化で住む場所を失った")
            Mo.stats["spawned"] += 0
    D = s.dungeons
    D.list = lg["dungeons"]
    D.stats["dungeon_monsters"] = sum(fl["monsters"] for d in D.list for fl in d["floors"])
    D.stats["ore_total"] = sum(fl["ore"] for d in D.list for fl in d["floors"])
    D.stats["stone_total"] = sum(fl["stone"] for d in D.list for fl in d["floors"])
    Eq = s.equipment
    Eq.items = lg["items"]
    Eq.meibutsu, Eq.smiths = list(lg.get("meibutsu", [])), dict(lg.get("smiths", {}))
    if lg.get("book"):
        s.book = lg["book"]                                     # 049
    Eq.stats["made"] = sum(1 for it in Eq.items if it["alive"])
    Eq.stats["broken"] = 0
    R = s.religion
    R.gods = lg["gods"]
    R.stats["prayer_total"] = sum(g["faith"] for g in R.gods)     # 引き継いだ信仰の量を始まりに
    s.legends.souls_perm = lg["souls"]
    from .survivors import reserve
    s.inheritance.plan = reserve(s.legends.souls_perm, lg.get("end_survivors", []), FIXED["fuji_births_per_season"])   # 確定転生の予約
    s.inheritance.roster_prev = lg.get("end_survivors", [])
    if s.inheritance.plan["short"]:
        s.event(f"終焉の生存者の確定転生が出生の枠に入りきらない（{s.inheritance.plan['short']} 魂。判断待ち）", level=3)
    s.ruins = lg["ruins"]
    if "fish" in lg:                                          # 魚は残りの数から（地形の変わった海の収容力まで）
        from .ocean import Ocean
        s.ocean = Ocean(s)
        f = np.minimum(lg["fish"], s.ocean.K)
        rec = np.where(f > 1e-6, np.maximum(0.0, s.ocean.K * 0.5 - f), 0.0)   # 間の時代に、生き残った魚は収容力の半分まで戻る
        s.ocean.fish = f + rec
        s.season_ledger["fish_interlude"] = float(rec.sum())
        s.ocean.fish_initial = float(s.ocean.fish.sum())
    if lg.get("underground"):                                 # 古い坑道（崩れた残り）。間の時代に崩れた分は記録
        s.underground.apply(lg["underground"])
        s.season_ledger["ug_interlude_collapse"] = lg["underground"].get("collapsed_interlude", 0.0)
    s.language.langs = lg.get("langs", s.language.langs)    # 言語（死語も）を引き継ぐ
    s.peoples.fuji_w = np.array(lg["fuji_w"]) if "fuji_w" in lg else s.peoples.fuji_w   # 富士出生の重み（前の期の繁栄で変わる）
    s.peoples.recognized = dict(lg.get("recognized", {}))    # 過去に認められた新種族
    s.species_seasons = lg.get("species_seasons", [])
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
        """富士山の出生の時、転生を待つ魂がいれば、まれにその魂として生まれる（出生の数は増えない）。
        終焉の生存者の魂は予約した順番の出生で必ず生まれる（GPT_DECISION:011-END-SURVIVOR）。"""
        s = self.sim
        souls = getattr(s.legends, "souls_perm", {})
        plan = getattr(self, "plan", None)
        k = plan["slots"].get(int(s.stats["fuji_births"])) if plan else None
        if k is not None and k not in self.assigned:
            return self._reborn(i, k, souls[k], guaranteed=True)
        cand = [k for k, v in souls.items() if v.get("candidate") and not v.get("deified") and not v.get("guaranteed") and k not in self.assigned]
        if not cand or s.rng.random() > self.on_fuji_birth_p:   # 富士出生のうち、まれに転生（暫定 2%）
            return
        k = cand[int(s.rng.integers(len(cand)))]
        self._reborn(i, k, souls[k], guaranteed=False)

    def _reborn(self, i, k, v, guaranteed):
        s = self.sim
        self.assigned.add(k)                                    # 同じシーズンで同じ魂が 2 回生まれることはない
        v["lives"].append(f"S{s.season}-P{i}")
        s.soul_of[i] = k
        if v.get("ranks") is not None:
            s.ranks[i] = v["ranks"]                             # 前世の才能（＝成長率）を引き継ぐ。能力・経験は 0 から
        self.stats["reincarnated"] += 1
        if guaranteed:
            late = self._late_name(k)
            name = v.get("display_name") or late or v.get("birth_name") or v.get("default_name")   # 046-A: 命名がなければ前世の名前のまま生まれる
            src = v.get("name_source") if v.get("display_name") else (self._late_source(k) if late else "既定")
            s.display_names[int(i)] = name
            s.__dict__.setdefault("name_source", {})[int(i)] = src or "運営"
            self.stats["guaranteed_born"] = self.stats.get("guaranteed_born", 0) + 1
            s.event(f"【転生速報】終焉を生き延びた魂（{k}）が「{name}」として富士山に生まれた", person=int(i), level=3)
        else:
            s.event(f"{s.nm(i)} は前世の英雄の魂（{k}）を宿して生まれた", person=int(i))

    def set_prev_name(self, soul, name, by="運営"):
        """期が変わった後も、前の期の終焉の生存者に名前を付けられる（同じ規則・監査）。
        まだ転生していなければ、その名前で生まれる。転生した後なら「後から付いた名」として記録する（歴史は書き換えない）。"""
        from .survivors import check_name
        roster = getattr(self, "roster_prev", [])
        audit = self.__dict__.setdefault("name_audit", [])
        ok, why, nm = check_name(roster, audit, soul, name, by)
        audit.append({"t": int(self.sim.t), "soul": soul, "name": nm, "by": by, "ok": ok, "why": why})
        if not ok:
            return ok, why
        from .survivors import name_kind
        r = next(x for x in roster if x["soul"] == soul)
        if soul in self.assigned:
            r["later_name"] = nm
            r["later_named_by"] = name_kind(by)
            return True, "転生の後に付いた名前として記録した"
        r["name"] = nm
        r["named_by"] = name_kind(by)
        return True, why

    def _late_source(self, k):
        for r in getattr(self, "roster_prev", []):
            if r["soul"] == k and r.get("name"):
                return r.get("named_by", "運営")
        return None

    def _late_name(self, k):
        """名簿の命名（前の期の名簿の名前）。転生の時に名前がなければ None（既定の名前で生まれる）。"""
        for r in getattr(self, "roster_prev", []):
            if r["soul"] == k and r.get("name"):
                return r["name"]
        return None

    def step(self):
        s = self.sim
        self._awaken()
        self._ruins()
        self._old_gods()

    def _awaken(self):
        """前世の記憶の目覚め: 大人になり、(1) 戦いで 3 体以上倒す、(2) 前世の遺物を持つ、(3) 前世と同じ職業でその分野のレベル 3 以上、
        のどれかで目覚める。前世の経験の 3 割まで戻る（現世の経験と比べて大きい方。累積の上乗せはしない）。発生は強制しない。
        目覚めない理由を数える（候補・大人でない・条件に届かない）。"""
        s = self.sim
        from . import growth as G
        cand = adult = 0
        for i, k in list(s.soul_of.items()):
            if k in s.awakened or not s.alive[i]:
                continue
            cand += 1
            if not s.adults(np.array([i]))[0]:
                continue
            adult += 1
            v = s.legends.souls_perm[k]
            w = int(s.weapon[i])
            relic = w >= 0 and s.equipment.items[w].get("past_owner_soul") == k
            pj = v.get("job")
            same_job = pj is not None and int(s.job[i]) == pj and pj in G.JOB_FIELD and \
                int(G.level_of(s.exp[i, G.JOB_FIELD[pj]])) >= 3
            if not (s.kills[i] >= 3 or relic or same_job):
                continue
            past = v.get("exp")
            if past is not None:
                s.exp[i] = np.maximum(s.exp[i], past * 0.3)
            s.awakened.add(k)
            self.stats["awakened"] += 1
            s.event(f"{s.nm(i)} が前世の記憶に目覚めた（{k}・{'遺物' if relic else ('同じ職業' if same_job else '戦いの功績')}）", person=int(i))
        self.stats["awaken_candidates"] = cand
        self.stats["awaken_adults"] = adult

    def near_open(self, st) -> bool:
        """集落の近くに、まだ調べ終わっていない遺跡（未発見・未解読の文献・取り出せる材料）があるか。遺跡調査員の自動の配置の目安。"""
        for r in self.sim.ruins:
            ex, ey = r.get("entrance") or (r["x"], r["y"])
            if abs(st["x"] - ex) + abs(st["y"] - ey) > st.get("radius", 6) or r.get("fate") == "崩された":
                continue
            if r.get("underground") and not (int(st.get("known", 0)) >> 12 & 1):
                continue
            if r["found_by"] is None or (r["books"] and r["decoded"] < 1.0) or r.get("materials", 0.0) > 0:
                return True
        return False

    def _survey(self, r, st, inv):
        """遺跡調査員の仕事（遺跡のある集落に住む調査員）: 研究の蓄え・材料を持ち帰り、調べ始めた時と文献を読み切った時に事件にする。"""
        s = self.sim
        n = int(min(inv.size, SURVEY_MAX))
        st["research"] += SURVEY_RESEARCH * n                      # 調べた知識が集落の研究に加わる（研究者の研究と同じ蓄え）
        s.gain(inv, G.F_RESEARCH, SURVEY_EXP)
        if r.get("materials", 0.0) > 0 and r.get("fate") != "崩された":
            take = min(r["materials"], SURVEY_WOOD * n)             # 遺跡の材料は有限（伐採とは別）。調査員は壊さず、必要な分だけ持ち帰る
            r["materials"] -= take
            st["wood"] += take
            self.stats["ruin_materials"] = self.stats.get("ruin_materials", 0.0) + take
        self.stats["surveyed"] = self.stats.get("surveyed", 0) + n
        by = r.setdefault("surveyed_by", [])
        if st["name"] not in by:
            by.append(st["name"])
            s.event(f"{st['name']}の遺跡調査員が{r['name']}を調べ始めた（{n}人）", level=2, type="遺跡調査", settlement=st["id"], person=int(inv[0]))

    def _ruins(self):
        """集落の土地に古い遺跡があれば: 見つける → 文字を知る研究者がいれば少しずつ解読し、前提を理解できる知識を取り戻す。
        解読は遺跡に残り、何度でも・後の世でも読める（一度で使い切らない）。文字がなければ、材料（有限）を取り出す・祀る・放っておく。"""
        s = self.sim
        from .tech import BIT, TECHS, has
        for r in s.ruins:
            ex, ey = r.get("entrance") or (r["x"], r["y"])       # 地下の遺跡は入口で見つける
            for st in s.settle.list:
                if not st["alive"] or abs(st["x"] - ex) + abs(st["y"] - ey) > st.get("radius", 6):
                    continue
                if r.get("underground") and not has(st, 12):
                    self.stats["ug_ruins_locked"] = self.stats.get("ug_ruins_locked", 0) + 1
                    continue                                    # 採掘を知らなければ地下には入れない
                if r["found_by"] is None:
                    r["found_by"] = f"S{s.season}-{st['name']}"
                    self.stats["ruins_found"] += 1
                    s.event(f"{st['name']}の人々が古い{r['kind']}の遺跡（{('旧' + r['nation_name'] + 'の') if r.get('nation_name') else ''}{r['name']}・第{r['season']}期）を見つけた", settlement=st["id"])
                    self._relics(r, st)
                at_home = (s.settle.home[: s.n] == st["id"]) & s.alive[: s.n]
                inv = np.nonzero(at_home & (s.job[: s.n] == G.J_RUINS))[0]       # 遺跡調査員
                if inv.size:
                    self._survey(r, st, inv)
                res = np.nonzero(at_home & (((s.job[: s.n] == 5) & ((s.know[: s.n] & BIT[9]) != 0)) | (s.job[: s.n] == G.J_RUINS)))[0]   # 文字を読める研究者・遺跡調査員
                if r["books"] and res.size:
                    speed = s.language.read_speed(r, st, res)       # 古代文字: 知らない言葉はゆっくり
                    r["decoded"] = min(1.0, r["decoded"] + 0.02 * (1 + st["research"] / 2000) * speed * (1 + SURVEY_DECODE * min(inv.size, SURVEY_MAX)))
                    if r["decoded"] >= 1.0:
                        new = int(r["books"]) & ~int(st.get("known", 0))
                        ok = [k for k in TECHS if new >> k & 1 and all(has(st, q) for q in TECHS[k][2])]   # 前提を理解できる分だけ
                        for k in ok:
                            s.know[res] |= BIT[k]
                            st["known"] = int(st.get("known", 0)) | (1 << k)
                        self.stats["knowledge_regained"] += len(ok)
                        by = r.setdefault("read_by", [])
                        if st["name"] not in by:
                            by.append(st["name"])
                            self.stats["decoded"] += 1
                            s.event(f"{st['name']}が遺跡の古い文献を解読した（{r['name']}）", settlement=st["id"])
                elif not has(st, 9) and not inv.size and r.get("fate") is None and s.rng.random() < 0.01:   # 調査員がいれば恐れて祀らない・材料にしない
                    if s.rng.random() < 0.5:
                        r["fate"] = "材料を取り出している"
                        self.stats["ruins_scavenged"] += 1
                        s.event(f"{st['name']}の人々は意味のわからない遺跡から材料を取り出し始めた", settlement=st["id"])
                    else:
                        r["fate"] = "祀られた"
                        self.stats["ruins_revered"] += 1
                        s.event(f"{st['name']}の人々は古い遺跡を恐れ、祀るようになった", settlement=st["id"])
                if r.get("fate") == "材料を取り出している" and r.get("materials", 0.0) > 0:
                    take = min(r["materials"], 1.0)              # 遺跡の材料は有限（伐採とは別に記録）
                    r["materials"] -= take
                    st["wood"] += take
                    self.stats["ruin_materials"] = self.stats.get("ruin_materials", 0.0) + take
                    if r["materials"] <= 1e-9:
                        r["fate"] = "崩された"
                break

    def _relics(self, r, st):
        s = self.sim
        from .crafts import ensure
        ensure(s).on_relic_found(r, st)                          # 049: 作品・道具・文献・建物の再発見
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
