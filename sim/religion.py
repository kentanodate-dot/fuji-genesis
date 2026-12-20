"""信仰と神（Issue #10、SPEC: 神・宗教・信仰選択・神の存続）。

- 信仰の芽生え: 集落が危機（魔物の襲撃・流行病）を経験したり、豊作が続いたりすると、まれに信仰が生まれる。
  その集落の一部が信者になり、神が生まれる（豊穣・癒し・戦・魔力 の司るもの）。英雄の神格化でも生まれる
- 信仰の量（有限）: 信者 1 人が 10 分ごとに 0.1 を祈りとして届ける。2 つの神を信じる人は 0.05 ずつに分ける（合計は同じ）。
  同じ神を 2 重に信じることはない。加護に使うと減る。量は「祈りの合計 ＋ 英雄神になった時に崇敬から移った量 − 使った量」
- 力の減衰: 加護の効きは今の信者の数に比例して弱まる（信者 20 人で満額）。信者 0 なら休眠して加護は止まる
- 加護: 神は信者のいる集落に、信仰の量を使って加護を与える（豊穣: 収穫 +10%、癒し: 病気の死亡 −20%、戦: 信者の攻撃 +10%）
- 信者: 1 人に主な信仰と 2 つ目の信仰（複数信仰）。信仰を持たない人もいる（無宗教）。加護を受けた集落の神に改宗することがある
- 休眠と復活: 信者がいなくなった神は休眠する（消えない）。再び信じられれば復活する
- 国教: 国民の 3 割以上が信じる神を国教にする。国教と違う神の信者が多いと不満が増える（反発）。国教が違う国同士は信用が下がる
  （代理戦争の土台。神どうしは直接戦わない・死なない・転生しない）
- 神格化: 英雄への人々の崇敬（legend.py の別の帳簿）が十分なら、亡くなった英雄が神になる。英雄本人の信仰は関係ない。
  崇敬していた人々はその神の 2 つ目の信仰になる（自分で崇敬していた人だけ。強制はしない）
検算: 信仰の量「祈りの合計 − 加護に使った量 = 全部の神の信仰の量」
"""
from __future__ import annotations

import numpy as np

DOMAINS = ["豊穣", "癒し", "戦", "魔力"]
BLESS_COST = 5.0
PRAYER = 0.1


class Religion:
    def __init__(self, sim):
        self.sim = sim
        self.gods: list[dict] = []
        self.stats = {"gods_born": 0, "deified": 0, "dormant": 0, "revived": 0, "conversions": 0, "blessings": 0,
                      "prayer_total": 0.0, "spent_total": 0.0, "state_religions": 0, "from_cult": 0.0}

    def new_god(self, domain, origin, name=None):
        s = self.sim
        g = {"id": len(self.gods), "name": name or f"{domain}の神{len(self.gods) + 1}", "domain": domain, "origin": origin,
             "faith": 0.0, "state": "活動", "t": s.t, "history": [(s.t, f"{origin}から生まれた")]}
        self.gods.append(g)
        self.stats["gods_born"] += 1
        return g

    def step(self):
        s = self.sim
        self._emerge()
        self._convert()
        self._pray_and_bless()
        self._state_religion()
        self._dormancy()

    # ---------- 芽生え ----------
    def _emerge(self):
        s = self.sim
        for st in s.settle.list:
            if not st["alive"] or st.get("faith_born") or st.get("members", 0) < 20:
                continue
            raided = st.get("raided_t", -1e9) > s.t - 6 * 600
            sick = st.get("med_mult", 1.0) >= 0.99 and s.tech.stats.get("infections", 0) > 0 and s.rng.random() < 0.3
            plenty = st["store"] > 3 * st.get("target", 1e9)
            domain = "戦" if raided else ("癒し" if sick else ("豊穣" if plenty else None))
            if domain is None:
                y0, y1, x0, x1 = s.magic.area(st)
                if float(s.magic.mana[y0:y1, x0:x1].mean()) > 15:
                    domain = "魔力"
            if domain is None or s.rng.random() > 0.01:
                continue
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & (s.faith[: s.n] < 0))[0]
            near = self._nearby_god(st)
            if near is not None:                                   # 近くで信じられている神が伝わってくる（布教）
                take = mem[s.rng.random(mem.size) < 0.2]
                s.faith[take] = near
                st["faith_born"] = True
                self.stats["missions"] = self.stats.get("missions", 0) + 1
                continue
            if s.rng.random() > 0.3:                               # 新しい神が生まれるのはさらにまれ
                continue
            g = self.new_god(domain, f"{st['name']}の人々の祈り")
            take = mem[s.rng.random(mem.size) < 0.3]
            s.faith[take] = g["id"]
            st["faith_born"] = True
            s.event(f"{st['name']}で{g['name']}への信仰が生まれた（信者 {take.size} 人）", settlement=st["id"])

    def _nearby_god(self, st):
        s = self.sim
        best, bn = None, 0
        for o in s.settle.list:
            if o is st or not o["alive"] or abs(o["x"] - st["x"]) + abs(o["y"] - st["y"]) > 40:
                continue
            mem = np.nonzero((s.settle.home[: s.n] == o["id"]) & s.alive[: s.n] & (s.faith[: s.n] >= 0))[0]
            if mem.size > bn:
                best, bn = int(np.bincount(s.faith[mem]).argmax()), mem.size
        return best

    def deify(self, hero, cult, why=""):
        """亡くなった英雄が神になる（英雄神）。崇敬の量がそのまま神の信仰の量に移る。崇敬していた人々が信者になる。"""
        s = self.sim
        g = self.new_god("戦", f"英雄 {hero} の神格化（{why}）", name=f"英雄神{hero}")
        g["hero"] = hero
        g["faith"] += cult
        self.stats["from_cult"] += cult
        self.stats["deified"] += 1
        fol = np.nonzero(s.alive[: s.n] & (s.revere[: s.n] == hero))[0]
        main_none = fol[s.faith[fol] < 0]
        s.faith[main_none] = g["id"]                           # 信仰のなかった崇敬者は主な信仰に
        rest = fol[(s.faith[fol] >= 0) & (s.faith[fol] != g["id"]) & (s.faith2[fol] < 0)]
        s.faith2[rest] = g["id"]                               # すでに信仰のある崇敬者は 2 つ目に
        s.revere[fol] = -1
        s.event(f"英雄{s.nm(hero)}が神になった（{g['name']}・{why}）", person=hero)

    # ---------- 信者 ----------
    def believers(self, gid):
        s = self.sim
        a = s.alive[: s.n]
        return int(((s.faith[: s.n] == gid) & a).sum() + ((s.faith2[: s.n] == gid) & a).sum())

    def _convert(self):
        """その集落で多く信じられている神を、まだ信仰のない人が少しずつ信じる（好奇心の強い人は無宗教のままでいやすい）。"""
        s = self.sim
        for st in s.settle.list:
            if not st["alive"]:
                continue
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]
            f = s.faith[mem]
            if (f >= 0).sum() == 0:
                continue
            top = int(np.bincount(f[f >= 0]).argmax())
            if self.gods[top]["state"] != "活動" and s.rng.random() > 0.05:
                continue
            free = mem[(f < 0) & (s.rng.random(mem.size) < 0.02 * (1.2 - s.curiosity[mem]))]
            s.faith[free] = top
            other = mem[(f >= 0) & (f != top) & (s.faith2[mem] < 0) & (s.rng.random(mem.size) < 0.01)]   # 同じ神を 2 重にしない
            s.faith2[other] = top                                  # 2 つ目の信仰（複数信仰）
            self.stats["conversions"] += int(free.size + other.size)

    def _pray_and_bless(self):
        s = self.sim
        for st in s.settle.list:
            st["bless_harvest"], st["bless_heal"], st["bless_war"] = 1.0, 1.0, False
        a = s.alive[: s.n]
        f1, f2 = s.faith[: s.n], s.faith2[: s.n]
        two = a & (f1 >= 0) & (f2 >= 0) & (f2 != f1)
        one = a & (f1 >= 0) & ~two
        share = np.zeros(len(self.gods))                          # 1 人の祈りは 0.1。2 つの神なら 0.05 ずつ
        if len(self.gods):
            np.add.at(share, f1[one], PRAYER)
            np.add.at(share, f1[two], PRAYER / 2)
            np.add.at(share, f2[two], PRAYER / 2)
            only2 = a & (f1 < 0) & (f2 >= 0)
            np.add.at(share, f2[only2], PRAYER)
        for g in self.gods:
            n = self.believers(g["id"])
            got = float(share[g["id"]])
            g["faith"] += got
            self.stats["prayer_total"] += got
            g["power"] = min(1.0, n / 20)                           # 信者の数で力が弱まる
            if g["state"] != "活動" or g["faith"] < BLESS_COST or n == 0:
                continue
            for st in s.settle.list:                                 # 信者のいる集落に加護（量があるだけ）
                if not st["alive"] or g["faith"] < BLESS_COST:
                    continue
                mem = (s.settle.home[: s.n] == st["id"]) & s.alive[: s.n]
                if not (mem & ((s.faith[: s.n] == g["id"]) | (s.faith2[: s.n] == g["id"]))).any():
                    continue
                g["faith"] -= BLESS_COST
                self.stats["spent_total"] += BLESS_COST
                self.stats["blessings"] += 1
                p = g["power"]
                if g["domain"] == "豊穣":
                    st["bless_harvest"] = max(st["bless_harvest"], 1 + 0.1 * p)
                elif g["domain"] == "癒し":
                    st["bless_heal"] = min(st["bless_heal"], 1 - 0.2 * p)
                elif g["domain"] == "戦":
                    st["bless_war"] = True
                else:
                    st["bless_harvest"] = max(st["bless_harvest"], 1 + 0.05 * p)

    def _dormancy(self):
        s = self.sim
        for g in self.gods:
            n = self.believers(g["id"])
            if g["state"] == "活動" and n == 0:
                g["state"] = "休眠"
                g["history"].append((s.t, "信者がいなくなり休眠した"))
                self.stats["dormant"] += 1
                s.event(f"{g['name']}が休眠した（信者がいない）")
            elif g["state"] == "休眠" and n > 0:
                g["state"] = "活動"
                g["history"].append((s.t, "再び信じられて復活した"))
                self.stats["revived"] += 1
                s.event(f"{g['name']}が復活した（信者 {n} 人）")

    # ---------- 国教 ----------
    def _state_religion(self):
        s = self.sim
        for n in s.nations.list:
            if not n["alive"]:
                continue
            mem = s.nations.members(n)
            f = s.faith[mem]
            if mem.size == 0 or (f >= 0).sum() == 0:
                continue
            top = int(np.bincount(f[f >= 0]).argmax())
            share = float((f == top).mean())
            if share >= 0.3 and n.get("state_god") != top:
                n["state_god"] = top
                self.stats["state_religions"] += 1
                s.event(f"{n['name']}が{self.gods[top]['name']}を国教にした", nation=n["id"])
            sg = n.get("state_god")
            if sg is not None:
                other = float(((f >= 0) & (f != sg)).mean())
                n["unrest"] = min(1.0, n["unrest"] + 0.02 * other)     # 国教と違う信仰の人が多いと反発
        for k in list(s.nations.active):                              # 国教の違う国同士は信用が下がる（代理戦争の土台）
            a, b = s.nations.list[k[0]], s.nations.list[k[1]]
            if a.get("state_god") is not None and b.get("state_god") is not None and a["state_god"] != b["state_god"]:
                s.nations.rel[k]["trust"] = max(-1.0, s.nations.rel[k]["trust"] - 0.01)

    def audit(self) -> dict:
        L = self.sim.legends
        return {"faith": (self.stats["prayer_total"] + self.stats["from_cult"] - self.stats["spent_total"]) - sum(g["faith"] for g in self.gods),
                "cult": (L.stats["cult_total"] - L.stats["cult_to_god"]) - sum(L.cult.values()),
                "faith_dup": float(((self.sim.faith[: self.sim.n] >= 0) & (self.sim.faith[: self.sim.n] == self.sim.faith2[: self.sim.n])).sum())}

    def summary(self) -> dict:
        return {"神": [(g["name"], g["state"], self.believers(g["id"])) for g in self.gods][:10], "加護": self.stats["blessings"],
                "改宗": self.stats["conversions"], "休眠": self.stats["dormant"], "復活": self.stats["revived"],
                "神格化": self.stats["deified"], "国教": self.stats["state_religions"]}
