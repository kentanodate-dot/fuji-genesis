"""個体戦闘（Issue #2 B〜E、SPEC: 戦闘）。暫定の集団計算から、個体ごとの因果的な処理に移す。

1 回の戦いは最大 12 ラウンド。戦場は 1 本の線（位置 x）で、両軍が向かい合う。
- 隊列: 近接（剣・槍・魔物）は前、射手・魔法使いは後ろ。射程の外なら近づく（速さ 1）。射手・魔法使いは射程内なら動かない
- 攻撃: 物理 = 攻撃力（能力・レベル・装備）× ゆらぎ − 防御。魔法 = 魔力 5 を使い、攻撃力の 2 倍（属性の相性で ±30%）
- 地形: 守る側が森・山にいると受けるダメージ −20%
- 補給: 空腹（70 以上）だと攻撃 −30%
- 士気: 味方が倒れるたびに下がり、体力が 3 割を切った軍はさらに下がる。英雄（倒した数 5 以上）がいると下がりにくい。
  0.3 を切った軍は撤退（生き残りは戦場を離れる）
- けが: HP が減ったまま残り、0 以下で死亡。死亡は 1 回だけ数える（すでに死んでいる人は戦えない）
- 記録: 戦いごとに ID。誰が誰を倒したか、死者、撤退、勝敗をイベントに残す（英雄・装備の履歴の材料）
"""
from __future__ import annotations

import numpy as np

from . import growth as G
from .world import T

TRACE_MAX = 60                     # リプレイの記録の上限（1 回の戦い）
ROUNDS = 12
# 属性の相性（攻撃側 → 守る側）。火>風>土>水>火、光は魔に強い（魔物の属性 5 = 魔）
ADV = {(0, 2): 1.3, (2, 3): 1.3, (3, 1): 1.3, (1, 0): 1.3, (4, 5): 1.3}


class Combat:
    def __init__(self, sim):
        self.sim = sim
        self.battles = 0
        self.log: list[dict] = []          # 表示用（最近の 300 件）
        self.history: list[dict] = []      # 永続の記録（すべての戦い。歴史博物館で使う）
        self.achievements: list[dict] = [] # 永続の記録（誰が・どの戦いで・何を倒したか）
        self.stats = {"battles": 0, "combat_deaths_people": 0, "combat_deaths_monsters": 0, "retreats": 0, "spells": 0}

    # ---------- 戦う人の能力 ----------
    def person(self, i, st=None):
        from .tech import has
        s = self.sim
        lv = float(G.level_of(s.exp[i, G.F_COMBAT]))
        e_atk, e_def, e_rng, e_elem, kind = s.equipment.bonus(int(i))                          # 装備の効果（本人の能力とは別）
        mage = s.mana[i] >= 5 and (int(s.know[i]) >> 16 & 1)                                     # 魔法理論を知り魔力がある
        archer = kind == "弓"                                                                    # 弓を持っていれば射手
        war_bless = 1.0
        if st is not None and st.get("bless_war"):        # 戦の神の加護は信者だけに効く
            gods = s.religion.gods
            if any(0 <= int(f) < len(gods) and gods[int(f)]["domain"] == "戦" for f in (s.faith[i], s.faith2[i])):
                war_bless = 1.1
        return {"ref": ("p", int(i)), "atk": (5 + s.ability[i, G.F_COMBAT] / 10 + lv + e_atk) * war_bless,
                "def": 1 + lv * 0.3 + e_def, "range": 5 if mage else (e_rng or 1), "mage": bool(mage), "bow": bool(archer),
                "staff": kind == "杖", "elem_w": e_elem,
                "elem": int(s.affinity[i]), "hungry": bool(s.hunger[i] >= 70), "hero": int(s.kills[i]) >= 5}

    def monster(self, m):
        return {"ref": ("m", m["id"]), "atk": m["atk"], "def": m["def"], "range": m.get("range", 1), "mage": False,
                "elem": m.get("element", 5), "hungry": m.get("hungry", False), "hero": False}

    def hp(self, c):
        k, i = c["ref"]
        return float(self.sim.hp[i]) if k == "p" else self.sim.monsters.get(i)["hp"]

    def set_hp(self, c, v):
        k, i = c["ref"]
        if k == "p":
            self.sim.hp[i] = max(0.0, v)
        else:
            self.sim.monsters.get(i)["hp"] = max(0.0, v)

    def alive(self, c):
        k, i = c["ref"]
        return bool(self.sim.alive[i]) if k == "p" else self.sim.monsters.get(i)["alive"]

    # ---------- 戦い ----------
    def battle(self, a: list[dict], b: list[dict], where: tuple[int, int], cause: str, names=("A", "B"), trace: dict | None = None) -> dict:
        """a・b は person()/monster() の一覧。守る側は b。cause は死者の数え先（'war'・'monster'・'hunt'）。"""
        s = self.sim
        self.battles += 1
        bid = self.battles
        a = [c for c in a if self.alive(c)]
        b = [c for c in b if self.alive(c)]
        if not a or not b:
            return {"id": bid, "winner": None, "dead": (0, 0)}
        for side, xs in ((a, 0.0), (b, 10.0)):        # 隊列: 近接が前、射程の長い者は後ろ
            d = 1 if xs == 0.0 else -1
            for c in side:
                c["x"] = xs - d * (c["range"] - 1) * 0.6
                c["side"] = 0 if xs == 0.0 else 1
                c["start_hp"] = self.hp(c)
        if trace is not None:                                 # 観戦のリプレイ用の記録（038-C・求められた時だけ・結果は変えない）
            trace["units"] = [{"ref": f"{c['ref'][0]}{c['ref'][1]}", "side": c["side"], "hp0": round(float(self.hp(c)), 1),
                               "name": s.nm(c["ref"][1]) if c["ref"][0] == "p" else s.monsters.get(c["ref"][1])["kind"], "role": c.get("role")}
                              for c in a + b]
            trace["hits"] = []
        terr = s.world.terrain[where[1], where[0]]
        cover = 0.8 if terr in (T["森林"], T["山岳"]) else 1.0
        morale = [1.0, 1.0]
        size = [len(a), len(b)]
        dead = [0, 0]
        kills: list[tuple] = []
        out = None
        for rnd in range(ROUNDS):
            every = [c for c in a + b if self.alive(c) and not c.get("fled")]
            s.rng.shuffle(every)
            for c in every:
                if not self.alive(c) or c.get("fled"):
                    continue
                foes = [e for e in (b if c["side"] == 0 else a) if self.alive(e) and not e.get("fled")]
                if not foes:
                    break
                t = min(foes, key=lambda e: abs(e["x"] - c["x"]))
                dist = abs(t["x"] - c["x"])
                rng_ = self.reach(c)
                if dist > rng_:
                    c["x"] += np.sign(t["x"] - c["x"]) * min(1.0, dist - rng_)
                    continue
                dmg = self._hit(c, t, cover if t["side"] == 1 else 1.0)
                t["hits"] = t.get("hits", 0.0) + dmg
                hp = self.hp(t) - dmg
                self.set_hp(t, hp)
                if trace is not None and len(trace["hits"]) < TRACE_MAX:
                    trace["hits"].append([rnd + 1, f"{c['ref'][0]}{c['ref'][1]}", f"{t['ref'][0]}{t['ref'][1]}", round(float(dmg), 1),
                                          round(max(0.0, float(hp)), 1), bool(hp <= 0)])
                if hp <= 0:
                    self._die(t, c, cause, bid, where)
                    c["kills"] = c.get("kills", 0) + 1
                    dead[t["side"]] += 1
                    kills.append((c["ref"], t["ref"]))
                    morale[t["side"]] -= 1.5 / max(1, size[t["side"]]) * (0.5 if any(x["hero"] for x in (a, b)[t["side"]] if self.alive(x)) else 1.0)
            for k, side in enumerate((a, b)):
                live = [c for c in side if self.alive(c) and not c.get("fled")]
                if not live:
                    morale[k] = 0
                    continue
                if sum(self.hp(c) for c in live) < 0.3 * sum(c["start_hp"] for c in side):
                    morale[k] -= 0.1
            if min(morale) < 0.3:
                k = int(np.argmin(morale))
                for c in (a, b)[k]:
                    c["fled"] = True
                self.stats["retreats"] += 1
                out = 1 - k
                break
        if out is None:
            la = sum(1 for c in a if self.alive(c)); lb = sum(1 for c in b if self.alive(c))
            if lb == 0:
                out = 0
            elif la == 0:
                out = 1
            elif abs(morale[0] - morale[1]) > 0.15:
                out = 0 if morale[0] > morale[1] else 1
            else:
                out = None                                # 膠着（引き分け）: 占領・講和・略奪には結びつけない
        self.stats["battles"] += 1
        for c in a + b:                                   # 戦いの後: 装備が傷む（倒した数は武器に記録）
            if c["ref"][0] == "p" and s.alive[c["ref"][1]]:
                s.equipment.wear(c["ref"][1], c.get("hits", 0.0), c.get("kills", 0))
        rec = {"id": bid, "t": s.t, "where": where, "cause": cause, "sides": names, "size": size, "dead": tuple(dead),
               "winner": names[out] if out is not None else "引き分け", "kills": [(list(k), list(v)) for k, v in kills], "rounds": rnd + 1,
               "people": [[side, int(c["ref"][1]), round(float(c.get("hits", 0.0)), 1), int(c.get("kills", 0))]            # 参加した人（記録だけ。結果は変えない）
                          for side, xs in ((0, a), (1, b)) for c in xs if c["ref"][0] == "p"]}
        self.history.append(rec)
        self.log = (self.log + [rec])[-300:]
        res = f"{names[out]}の勝ち" if out is not None else "引き分け（膠着）"
        s.event(f"戦い#{bid}（{names[0]} {size[0]} 対 {names[1]} {size[1]}）: {res}、倒れた者 {dead[0]}・{dead[1]}", battle=bid)
        if out is None:
            self.stats["draws"] = self.stats.get("draws", 0) + 1
        return {"id": bid, "winner": out, "dead": tuple(dead), "rec": rec}

    def reach(self, c):
        """今の射程: 魔法使いは魔力があれば 5。切れたら弓があれば 4、なければ近づいて殴る（1）。"""
        if c["mage"] and c["ref"][0] == "p" and self.sim.mana[c["ref"][1]] < 5:
            return 4 if c.get("bow") else 1
        return c["range"]

    def _hit(self, c, t, cover):
        s = self.sim
        sup = 0.7 if c["hungry"] else 1.0
        if c["mage"] and c["ref"][0] == "p" and s.mana[c["ref"][1]] >= 5:   # 魔力があれば魔法（切れたら物理。射程は reach で切り替え）
            s.magic.spend(np.array([c["ref"][1]]), 5.0)
            self.stats["spells"] += 1
            adv = ADV.get((c["elem"], t["elem"]), 1.0)
            staff = 1.3 if c.get("staff") else 1.0
            return max(1.0, c["atk"] * 2 * adv * staff * sup * float(s.rng.uniform(0.8, 1.2))) * cover
        if c.get("elem_w") is not None:                   # 魔法を付与した武器は属性の相性が効く
            adv = ADV.get((c["elem_w"], t["elem"]), 1.0)
            return max(1.0, c["atk"] * adv * sup * float(s.rng.uniform(0.8, 1.2)) - t["def"]) * cover
        return max(1.0, c["atk"] * sup * float(s.rng.uniform(0.8, 1.2)) - t["def"]) * cover

    def _die(self, t, killer, cause, bid, where=None):
        s = self.sim
        k, i = t["ref"]
        if k == "p":
            if not s.alive[i]:
                return
            s.alive[i] = False                       # 死亡は 1 回だけ（ここでだけ数える）
            s.mark_dead(np.array([i]), 4 if cause == "war" else 5)
            if cause == "war" and killer["ref"][0] == "p":   # 戦死: 装備は勝った側の集落の戦利品
                h = int(s.settle.home[killer["ref"][1]])
                s.equipment.on_death(i, s.settle.list[h] if h >= 0 else None)
            if killer["ref"][0] == "p":
                w = s.equipment.held(int(killer["ref"][1]), "w")
                if w:
                    w["history"].append((s.t, f"戦い#{bid}で {i} を倒した"))
            self.stats["combat_deaths_people"] += 1
            if cause == "war":
                s.nations.stats["deaths_war"] += 1
            else:
                s.monsters.stats["deaths_monster"] += 1
        else:
            if not s.monsters.get(i)["alive"]:
                return                                   # すでに倒れた魔物には手柄を付けない（重複報酬の防止）
            s.monsters.die(i, f"戦い#{bid}で倒された", killer=killer["ref"])
            self.stats["combat_deaths_monsters"] += 1
        kk, ki = killer["ref"]
        self.achievements.append({"battle": bid, "t": s.t, "by": [kk, int(ki)], "victim": [k, int(i)], "cause": cause})
        if kk == "p":
            s.kills[ki] += 1
            s.gain(np.array([ki]), G.F_COMBAT, 10.0)
            if s.kills[ki] in (5, 20, 100):
                s.event(f"{ki} が戦いで {int(s.kills[ki])} 体を倒した（功績）", person=int(ki), battle=bid)
        else:
            s.monsters.get(ki)["kills"] += 1
