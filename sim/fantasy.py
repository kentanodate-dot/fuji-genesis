"""勇者と魔王の対決・魔王軍・ドラゴンの自律行動・魔物の文明化・称号（SPEC: 勇者・魔王／魔物の成長・文明化／歴史的称号。値は暫定）。

既存の条件は変えない: 勇者・魔王はそれぞれ世界に最大 1 人（legend の枠）。どちらも必ず現れるわけではなく、強制的に敵対させない。
- 魔王軍: 魔王がいる間、魔王の近く（40 マス・同じ陸地）の魔物が軍に加わる。軍の魔物は魔王のそばへ集まり、襲撃の荒さが 1.5 倍
- 対決: 勇者が自分で挑むかを決める。勇者の国（集落）が魔王軍に襲われた・勇者が十分に強い（戦いの段階 4 以上）・勇敢なら、
  仲間（同じ集落の冒険者と狩人、最大 10 人）と魔王と側近（最大 10 体）に挑む（個体戦闘）。勝ち負けは戦いで決まる。記録する
- ドラゴン: 縄張り（巣）を持ち、魔力の濃い所で眠り（魔力を少し吸う）、空腹になると縄張りの家畜・動物を狙い、
  まれに近くの集落の倉を襲う（食料を奪う。記録）。財宝（集落から奪った物の量）をため込む
- 魔物の文明化: 知性を得た魔物（legend）が 5 体以上近くにいると「魔物の集落」を作る（巣・長・人数・歴史）。
  集落の魔物は寄り集まって暮らし、人と協定を結んだ群れ（legend の協定）は人を襲わない
- 称号: 功績から歴史的称号を与える（剣聖: 個体戦闘で 30 体以上を倒した人／大賢者: 研究の能力 80 以上の発明者／
  竜殺し: ドラゴンを倒した人／海の覇者: 3 回以上の航海から生きて帰った船乗り）。一度与えた称号は消えない（記録）
"""
from __future__ import annotations

import numpy as np

from . import growth as G

ARMY_DIST = 40
ARMY_AGGR = 1.5
BRAVE_LV = 4
DRAGON_RAID_P = 0.02


class Fantasy:
    def __init__(self, sim):
        self.sim = sim
        self.rng = np.random.default_rng(sim.seed * 23 + 11 + 1000 * sim.season)
        self.titles: list[dict] = []
        self.monster_towns: list[dict] = []
        self.stats = {"army": 0, "duels": 0, "brave_wins": 0, "demon_wins": 0, "dragon_raids": 0, "dragon_hoard": 0.0, "dragon_sleep": 0,
                      "monster_towns": 0, "titles": 0}

    def on_enchant(self, m):
        """付与を 3 回した術者は「付与師」と呼ばれる（職業の配列は変えず、称号として記録）。"""
        self.enchants = getattr(self, "enchants", {})
        self.enchants[m] = self.enchants.get(m, 0) + 1
        if self.enchants[m] == 3:
            self._give(m, "付与師", "3 つの装備に魔法を付与した")

    def _sacred(self):
        """神器: 神格化された英雄が持っていた伝説の装備は神器になる（攻撃・防御 1.2 倍。記録）。"""
        s = self.sim
        heroes = {g.get("hero") for g in s.religion.gods if g.get("hero") is not None}
        if not heroes:
            return
        for it in s.equipment.items:
            if it.get("sacred") or it["q"] < 4 or not it["alive"]:
                continue
            owners = {int(h[1].split()[0]) for h in it["history"] if isinstance(h[1], str) and h[1].split()[0].isdigit()}
            if owners & heroes:
                it["sacred"] = True
                it["history"].append((s.t, "神格化された英雄の持ち物として神器になった"))
                self.stats["sacred"] = self.stats.get("sacred", 0) + 1
                s.event(f"伝説の{it['kind']}「{it['name']}」が神器になった", item=it["id"], level=3)

    def step(self):
        self._sacred()
        self._army()
        self._duel()
        self._dragons()
        self._monster_towns()
        self._titles()

    # ---------- 魔王軍 ----------
    def _army(self):
        s = self.sim
        M = s.monsters
        dl = s.legends.slots.get("魔王")
        alive = M.alive_list()
        if dl is None or not M.list[dl]["alive"]:
            for m in alive:
                m.pop("army", None)
            return
        lord = M.list[dl]
        n = 0
        for m in alive:
            if m["id"] == dl or m.get("sea"):
                continue
            near = abs(m["x"] - lord["x"]) + abs(m["y"] - lord["y"]) <= ARMY_DIST and m.get("comp") == lord.get("comp")
            if near and not m.get("pacts"):
                if m.get("army") != dl:
                    m["army"] = dl
                    m["history"].append((s.t, f"魔王 #{dl} の軍に加わった"))
                n += 1
                if self.rng.random() < 0.3:                       # 魔王のそばへ集まる
                    m["x"] += int(np.sign(lord["x"] - m["x"]))
                    m["y"] += int(np.sign(lord["y"] - m["y"]))
                    if not s.world.walkable[m["y"], m["x"]]:
                        m["x"] -= int(np.sign(lord["x"] - m["x"]))
                        m["y"] -= int(np.sign(lord["y"] - m["y"]))
        self.stats["army"] = n

    def aggr_mult(self, m) -> float:
        return ARMY_AGGR if m.get("army") is not None else 1.0

    # ---------- 勇者と魔王の対決 ----------
    def _duel(self):
        s = self.sim
        b, dl = s.legends.slots.get("勇者"), s.legends.slots.get("魔王")
        if b is None or dl is None or not s.alive[b] or not s.monsters.list[dl]["alive"]:
            return
        lord = s.monsters.list[dl]
        h = s.settle.home[b]
        if h < 0 or s.aboard[b] or s.ug[b] > 0:
            return
        st = s.settle.list[int(h)]
        hit = st.get("army_raided", -1) >= s.t - 3600              # 魔王軍に襲われた（1 時間以内）
        strong = G.level_of(s.exp[b, G.F_COMBAT]) >= BRAVE_LV
        same = s.comp[st["y"], st["x"]] == lord.get("comp")
        if not (hit and strong and same and s.bravery[b] > 0.5) or self.rng.random() > 0.2:
            return
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & (s.hp[: s.n] >= 50))[0]
        allies = mem[(s.job[mem] == G.J_ADVENTURER) | (s.job[mem] == G.J_HUNTER)]
        allies = allies[allies != b][:10]
        party = [s.combat.person(int(b), st)] + [s.combat.person(int(i), st) for i in allies]
        guard = [m for m in s.monsters.alive_list() if m.get("army") == dl][:10]
        foes = [s.combat.monster(lord)] + [s.combat.monster(m) for m in guard]
        res = s.combat.battle(party, foes, (lord["x"], lord["y"]), "monster", names=(f"勇者 {b} の一行", f"魔王 #{dl} の軍"))
        self.stats["duels"] += 1
        win = res["winner"] == f"勇者 {b} の一行"
        self.stats["brave_wins" if win else "demon_wins"] += 1
        s.event(f"勇者{s.nm(b)}が魔王 #{dl} に挑んだ: {'勇者の勝ち' if win else ('魔王の勝ち' if res['winner'] != '引き分け' else '引き分け')}",
                person=int(b), monster=dl, level=3)

    def on_raid(self, m, st):
        """魔物の襲撃（monsters から）: 魔王軍なら集落に記録する（勇者が挑む理由になる）。"""
        if m.get("army") is not None:
            st["army_raided"] = self.sim.t

    # ---------- ドラゴン ----------
    def _dragons(self):
        s = self.sim
        for m in s.monsters.alive_list():
            if m["kind"] != "ドラゴン":
                continue
            if "lair" not in m:
                m["lair"] = (m["x"], m["y"])
                m["hoard"] = 0.0
                m["history"].append((s.t, f"({m['x']}, {m['y']}) を巣にした"))
            lx, ly = m["lair"]
            if not m.get("hungry"):                               # 満ちていれば巣で眠り、魔力を少し吸う
                a = (max(0, ly - 3), ly + 4, max(0, lx - 3), lx + 4)
                here = float(s.magic.mana[a[0]:a[1], a[2]:a[3]].sum())
                take = min(here * 0.01, 5.0)
                if take > 0:
                    s.magic.mana[a[0]:a[1], a[2]:a[3]] *= 1 - take / max(here, 1e-9)
                    s.magic.stats["mana_used"] += take
                    s.monsters.stats["mana_eaten"] = s.monsters.stats.get("mana_eaten", 0.0) + 0.0
                    self.stats["dragon_sleep"] += 1
                m["x"], m["y"] = lx, ly
                continue
            near = [st for st in s.settle.list if st["alive"] and abs(st["x"] - lx) + abs(st["y"] - ly) <= 30 and st["store"] > 5]
            if near and self.rng.random() < DRAGON_RAID_P:        # 空腹: まれに近くの集落の倉を襲う
                st = near[int(self.rng.integers(len(near)))]
                got = min(st["store"], 20.0)
                st["store"] -= got
                s.settle.stats["spoiled"] = s.settle.stats.get("spoiled", 0.0) + got   # 倉から失われた食料（収支）
                m["hoard"] += got
                m["hungry"] = False
                self.stats["dragon_raids"] += 1
                self.stats["dragon_hoard"] += got
                s.event(f"ドラゴン #{m['id']} が{st['name']}の倉を襲った（食料 {got:.0f}）", settlement=st["id"], monster=m["id"], level=2)

    # ---------- 魔物の文明化 ----------
    def _monster_towns(self):
        s = self.sim
        smart = [m for m in s.monsters.alive_list() if m.get("intelligent") and not m.get("town") and not m.get("sea")]
        for m in smart:
            group = [x for x in smart if not x.get("town") and abs(x["x"] - m["x"]) + abs(x["y"] - m["y"]) <= 20]
            if len(group) < 5:
                continue
            t = {"id": f"S{s.season}-MT{len(self.monster_towns)}", "name": f"{m['kind']}の里", "x": m["x"], "y": m["y"], "chief": m["id"],
                 "members": [x["id"] for x in group], "t": s.t, "history": [(s.t, "知性を得た魔物たちが集まって里を作った")]}
            self.monster_towns.append(t)
            for x in group:
                x["town"] = t["id"]
            self.stats["monster_towns"] += 1
            s.event(f"知性を得た魔物たちが「{t['name']}」を作った（{len(group)} 体）", monster=m["id"], level=2)
        for t in self.monster_towns:
            alive = [i for i in t["members"] if s.monsters.list[i]["alive"]]
            t["members"] = alive
            for i in alive:                                       # 里の魔物は寄り集まって暮らす
                x = s.monsters.list[i]
                if abs(x["x"] - t["x"]) + abs(x["y"] - t["y"]) > 10 and self.rng.random() < 0.5:
                    nx, ny = x["x"] + int(np.sign(t["x"] - x["x"])), x["y"] + int(np.sign(t["y"] - x["y"]))
                    if s.world.walkable[ny, nx]:
                        x["x"], x["y"] = nx, ny

    # ---------- 称号 ----------
    def _give(self, who, title, why):
        s = self.sim
        key = (int(who), title)
        if any((t["person"], t["title"]) == key for t in self.titles):
            return
        self.titles.append({"person": int(who), "title": title, "t": s.t, "why": why})
        self.stats["titles"] += 1
        s.event(f"{s.nm(who)} が「{title}」と呼ばれるようになった（{why}）", person=int(who), level=2)

    def _titles(self):
        s = self.sim
        n = s.n
        a = np.nonzero(s.alive[:n])[0]
        if a.size == 0:
            return
        for i in a[s.kills[a] >= 30]:
            self._give(i, "剣聖", f"{int(s.kills[i])} 体を倒した")
        firsts = {v["person"] for v in s.tech.first.values()}
        for i in a[(s.ability[a, G.F_RESEARCH] >= 80)]:
            if int(i) in firsts:
                self._give(i, "大賢者", "世界で初めての発明をした")
        for m in s.monsters.list:
            if m["kind"] == "ドラゴン" and not m["alive"] and m.get("died") and m["died"][2] is not None:
                k = m["died"][2]
                if isinstance(k, (tuple, list)) and k[0] == "p" and 0 <= k[1] < n and s.alive[k[1]]:
                    self._give(k[1], "竜殺し", f"ドラゴン #{m['id']} を倒した")
        sailors = getattr(s.ocean, "sailor_returns", {})
        for i, c in sailors.items():
            if c >= 3 and i < n and s.alive[i]:
                self._give(i, "海の覇者", f"{c} 回の航海から生きて帰った")

    def records(self):
        N = self.sim.season
        return ([{"kind": "title", "person": f"S{N}-P{t['person']}", "title": t["title"], "t": t["t"], "why": t["why"]} for t in self.titles]
                + [{"kind": "monster_town", "id": t["id"], "name": t["name"], "x": t["x"], "y": t["y"], "chief": f"M{t['chief']}",
                    "members": [f"M{i}" for i in t["members"]], "t": t["t"], "history": t["history"]} for t in self.monster_towns])

    def summary(self) -> dict:
        st = self.stats
        return {"魔王軍": st["army"], "勇者と魔王の対決": st["duels"], "勇者の勝ち": st["brave_wins"], "ドラゴンの襲撃": st["dragon_raids"],
                "魔物の里": st["monster_towns"], "称号": st["titles"]}
