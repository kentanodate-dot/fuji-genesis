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
# GPT_TASK:038-A: 期ごとの最初の 2 つ（地下型 F・5 階、塔型 E・8 階）。集落の近くで魔力の多い場所から選ぶ（土地の魔力を実際に使う）
FIRST = [{"kind": "地下", "rank": "F", "floors": 5, "cost": 300.0}, {"kind": "塔", "rank": "E", "floors": 8, "cost": 500.0}]
FIRST_CHECK_T = 60               # 判定の間隔（世界の時刻 60 = 現実 約 1 分）
FIRST_GAP_T = 300                # 最初の 2 つの間は少なくとも 現実 約 5 分
NEAR_MIN, NEAR_MAX = 10, 60      # 集落からの距離（マス）
RALLY_R = 120                    # 参加者を集める範囲（集合場所のギルドから・マス）
REST_T = 30                      # 同じ参加者の連続の出撃の間（世界の時刻 30 ≒ 現実 30 秒）
APART = 20                       # 他のダンジョンからの距離（マス）


def st_near(s, st, d) -> bool:
    """集落とダンジョンが同じ陸続きで 60 マス以内か。"""
    return s.comp[st["y"], st["x"]] == d["comp"] and abs(d["x"] - st["x"]) + abs(d["y"] - st["y"]) <= 60


class Dungeons:
    def __init__(self, sim):
        self.sim = sim
        self.list: list[dict] = []
        self.stats = {"formed": 0, "explorations": 0, "floors_cleared": 0, "cleared": 0, "retreats": 0, "rewards": 0.0,
                      "overflow": 0, "materialized": 0, "loot_ore": 0.0, "loot_stone": 0.0, "loot_items": 0, "disputes": 0,
                      "guilds": 0, "form_mana": 0.0, "dungeon_monsters": 0, "ore_total": 0.0, "stone_total": 0.0}

    def step(self):
        self._form_first()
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

    def _form_first(self):
        """期の最初の 2 つ（地下 → 塔）。集落の近く（10〜60 マス・同じ陸続き・歩ける）で、局所の魔力（半径 8 の合計）がコストの 2 倍以上の
        いちばん多い場所。海・富士山の近く・集落の中心・他のダンジョンの近くは除く。見つからなければ理由を数えて延期（魔力は作らない）。"""
        s = self.sim
        if s.t - self.__dict__.get("first_checked", -10**9) < FIRST_CHECK_T:
            return
        self.first_checked = s.t
        made = [d for d in self.list if d.get("season") == s.season and d.get("first")]
        if len(made) >= len(FIRST) or (made and s.t - made[-1]["t"] < FIRST_GAP_T):
            return
        spec = FIRST[len(made)]
        sts = [st for st in s.settle.list if st["alive"]]
        why = self.__dict__.setdefault("first_why", {})
        if not sts:
            why["集落がない"] = why.get("集落がない", 0) + 1
            return
        mag, w = s.magic, s.world
        from numpy.lib.stride_tricks import sliding_window_view
        local = sliding_window_view(np.pad(mag.mana, FORM_R), (2 * FORM_R + 1, 2 * FORM_R + 1)).sum(axis=(2, 3))
        fx, fy = w.fuji
        best = None
        sts.sort(key=lambda st: -st.get("econ", 0))                     # 通貨のある集落（ギルドができる）の近くを先に
        for st in sts[:15]:
            for yy in range(max(0, st["y"] - NEAR_MAX), min(w.h, st["y"] + NEAR_MAX + 1), 2):
                for xx in range(max(0, st["x"] - NEAR_MAX), min(w.w, st["x"] + NEAR_MAX + 1), 2):
                    dd = abs(xx - st["x"]) + abs(yy - st["y"])
                    if not (NEAR_MIN <= dd <= NEAR_MAX) or not w.walkable[yy, xx] or s.comp[yy, xx] != s.comp[st["y"], st["x"]]:
                        continue
                    if abs(xx - fx) + abs(yy - fy) < 15 or any(abs(xx - q["x"]) + abs(yy - q["y"]) < 4 for q in sts):
                        continue
                    if any(abs(xx - d["x"]) + abs(yy - d["y"]) < APART for d in self.list):
                        continue
                    v = float(local[yy, xx]) + (500.0 if st.get("econ", 0) >= 2 else 0.0)
                    if local[yy, xx] >= spec["cost"] * 2 and (best is None or v > best[0]):
                        best = (v, xx, yy, st)
        if best is None:
            why["条件に合う場所がない"] = why.get("条件に合う場所がない", 0) + 1
            return
        _, x, y, st = best
        d = self.create(x, y, depth=spec["floors"], cost=spec["cost"], kind=spec["kind"], rank=spec["rank"], near=st["name"])
        if d:
            d["first"] = True

    def create_near_guild(self, kind="地下", rank="F", floors=5, cost=300.0):
        """運営の依頼でダンジョンを作る（テスト用・12/21 プロデューサー指示）。ギルドのある集落の近く（10〜60 マス）で、局所の魔力が
        コストの 2 倍以上のいちばん多い場所。土地の魔力を実際に使う（作れなければ None と理由）。"""
        s, w = self.sim, self.sim.world
        from numpy.lib.stride_tricks import sliding_window_view
        local = sliding_window_view(np.pad(s.magic.mana, FORM_R), (2 * FORM_R + 1, 2 * FORM_R + 1)).sum(axis=(2, 3))
        sts = [st for st in s.settle.list if st["alive"] and st.get("guild")] or [st for st in s.settle.list if st["alive"]]
        fx, fy = w.fuji
        best = None
        for st in sts:
            for yy in range(max(0, st["y"] - NEAR_MAX), min(w.h, st["y"] + NEAR_MAX + 1), 2):
                for xx in range(max(0, st["x"] - NEAR_MAX), min(w.w, st["x"] + NEAR_MAX + 1), 2):
                    dd = abs(xx - st["x"]) + abs(yy - st["y"])
                    if not (NEAR_MIN <= dd <= NEAR_MAX) or not w.walkable[yy, xx] or s.comp[yy, xx] != s.comp[st["y"], st["x"]]:
                        continue
                    if abs(xx - fx) + abs(yy - fy) < 15 or any(abs(xx - d["x"]) + abs(yy - d["y"]) < APART for d in self.list):
                        continue
                    if local[yy, xx] >= cost * 2 and (best is None or local[yy, xx] > best[0]):
                        best = (float(local[yy, xx]), xx, yy, st)
        if best is None:
            return None, "条件に合う場所がない（魔力・距離）"
        _, x, y, st = best
        d = self.create(x, y, depth=floors, cost=cost, kind=kind, rank=rank, near=st["name"])
        return d, None if d else "魔力が足りない"

    def create(self, x, y, depth=None, cost=FORM_MANA, kind="地下", rank=None, near=None):
        """(x, y) にダンジョンを作る（範囲の魔力が足りる時だけ。土地の魔力を使う）。kind は 地下（入口）か 塔（地上）。"""
        s, mag = self.sim, self.sim.magic
        a = (max(0, y - FORM_R), y + FORM_R + 1, max(0, x - FORM_R), x + FORM_R + 1)
        here = float(mag.mana[a[0]:a[1], a[2]:a[3]].sum())
        if here < cost * 2 or not s.world.walkable[y, x]:
            return None
        mag.mana[a[0]:a[1], a[2]:a[3]] *= 1 - cost / here             # 土地の魔力を使ってできる（負にならない）
        mag.stats["mana_used"] += cost
        self.stats["form_mana"] += cost
        depth = depth or int(s.rng.integers(3, 9))
        first = rank in ("F", "E")
        floors = []
        for f in range(depth):
            mk = FLOOR_KIND[min(len(FLOOR_KIND) - 1, f // 2 if first else f)]   # F/E 級はゆっくり強くなる
            floors.append({"kind": mk, "monsters": int(s.rng.integers(1, 4)) if first else int(s.rng.integers(2, 6)), "ore": float(s.rng.integers(5, 20)) * (1 + f * 0.3),
                           "stone": float(s.rng.integers(1, 5)) * (1 + f * 0.5), "items": []})
        if kind == "塔" and first:                                    # 塔は装備・魔石が多め（在庫は作る時に 1 回だけ）
            for fl in floors:
                fl["ore"] *= 0.5
                fl["stone"] *= 1.5
        name = (f"{near}の地下迷宮" if kind == "地下" else f"{near}の塔") if near else f"{len(self.list) + 1}番目の迷宮"
        base, k = name, 2
        while any(d["name"] == name for d in self.list):                # 名前が重なる時は「第2」「第3」…
            name, k = f"{base}（第{k}）", k + 1
        d = {"id": len(self.list), "name": name, "kind": kind, "rank": rank or "F", "season": s.season, "x": x, "y": y, "comp": int(s.comp[y, x]),
             "floors": floors, "cleared": 0, "alive": True, "t": s.t, "last_visit": s.t, "owner": None,
             "history": [(s.t, f"深さ {depth} 階で生まれた（{kind}・{rank or 'F'} 級）")]}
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
        s.event(f"{d['name']}が魔力の濃い土地にできた（{kind}・{rank or 'F'} 級・{depth} 階）", level=3, dungeon=d["id"], x=int(x), y=int(y))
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
        for d in self.list:                                      # ダンジョンの近くにギルドが無ければ、いちばん近い集落に作る（12/20 プロデューサー指示）
            if not d["alive"] or any(st["alive"] and st.get("guild") and st_near(s, st, d) for st in s.settle.list):
                continue
            cand = [st for st in s.settle.list if st["alive"] and st_near(s, st, d)
                    and np.count_nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & s.adults(np.arange(s.n))) >= 8]
            if not cand:
                continue
            st = min(cand, key=lambda q: abs(q["x"] - d["x"]) + abs(q["y"] - d["y"]))
            st["guild"] = True
            self.stats["guilds"] += 1
            s.event(f"{st['name']}に冒険者ギルドができた（{d['name']}の近く）", settlement=st["id"], level=2)
            self._recruit(st)

    def _recruit(self, st):
        s = self.sim
        mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & s.adults(np.arange(s.n)))[0]
        cur = mem[s.job[mem] == G.J_ADVENTURER]
        want = max(0, mem.size // 15 - cur.size)
        free = mem[np.isin(s.job[mem], (G.J_HUNTER, G.J_GATHER)) & (s.bravery[mem] > 0.6)]
        for i in free[:want]:
            s.job[i] = G.J_ADVENTURER
        self.stats["recruited"] = self.stats.get("recruited", 0) + int(min(want, free.size))

    # ---------- 視聴者の参加（038-B） ----------
    def guild_near(self, i):
        """その人が通えるギルドの集落（同じ陸続き・60 マス以内・近くにダンジョンがある）。無ければ None。"""
        s = self.sim
        for st in s.settle.list:
            if st["alive"] and st.get("guild") and s.comp[st["y"], st["x"]] == s.comp[s.y[i], s.x[i]] \
                    and abs(int(s.x[i]) - st["x"]) + abs(int(s.y[i]) - st["y"]) <= 60:
                return st
        return None

    def not_ready(self, i) -> str | None:
        """参加の希望者がまだ出られない理由（成人・HP・空腹・ギルド・休み）。出られるなら None。条件は免除しない。"""
        s = self.sim
        if not s.alive[i]:
            return "亡くなっている"
        if not s.adults(np.array([i]))[0]:
            return "成人待ち"
        if s.hp[i] < 60:
            return "HP 不足（60 以上が必要）"
        if s.hunger[i] >= 70:
            return "空腹"
        if not any(d["alive"] for d in self.list):
            return "ダンジョンがまだない"
        if self.guild_near(i) is None:
            return "近くに冒険者ギルドがない"
        if s.t - self.__dict__.setdefault("rest", {}).get(int(i), -10**9) < REST_T:
            return "休み中"
        return None

    def wishers(self, st):
        """そのギルドから出られる参加の希望者（職つき）。参加者はなるべく同じ隊にまとめる（12/21 プロデューサー指示）:
        準備のできた参加者のうち、同じ陸続きの人をいちばん多く集められるギルド（集合場所）だけが参加者を連れて出る。出るときは冒険者の職に就く。"""
        s = self.sim
        ready = [int(i) for i in getattr(s, "viewer_role", {}) if self.not_ready(i) is None]
        if not ready:
            return []
        guilds = [q for q in s.settle.list if q["alive"] and q.get("guild")
                  and any(d["alive"] and st_near(s, q, d) for d in self.list)]        # 集合場所は、近く（60 マス）に攻略中のダンジョンがあるギルドだけ
        def gather(q):
            return [i for i in ready if s.comp[s.y[i], s.x[i]] == s.comp[q["y"], q["x"]] and abs(int(s.x[i]) - q["x"]) + abs(int(s.y[i]) - q["y"]) <= RALLY_R]
        rally = max(guilds, key=lambda q: (len(gather(q)), -q["id"]), default=None)
        return gather(st)[:4] if rally is st else []

    def _roles(self, party, people):
        """職の効果（ダンジョンの戦闘だけ・本体の普通の戦闘は変えない）。実際の装備・魔力を使う。"""
        s = self.sim
        roles = getattr(s, "viewer_role", {})
        for i, c in zip(party, people):
            r = roles.get(int(i))
            if not r:
                continue
            c["role"] = r
            if r == "剣士" and not c["mage"] and not c.get("bow"):
                c["atk"] *= 1.15
            elif r == "盾役":
                c["def"] *= 1.2
                c["atk"] *= 0.9
            elif r == "魔法使い" and s.mana[i] >= 5:
                s.mana[i] -= 5
                c["mage"], c["range"], c["atk"] = True, 5, c["atk"] * 1.15
            elif r == "弓使い" and c.get("bow"):
                c["range"] = max(c["range"], 4)
            elif r == "盗賊":
                c["def"] *= 1.1

    def _heal(self, party):
        """治癒師の回復（戦いの後・魔力 5 で HP 15・1 回の戦いで最大 2 回・HP 100 を超えない）。"""
        s = self.sim
        for h in party:
            if getattr(s, "viewer_role", {}).get(int(h)) != "治癒師" or not s.alive[h]:
                continue
            for _ in range(2):
                hurt = [int(j) for j in party if s.alive[j] and s.hp[j] < 100]
                if not hurt or s.mana[h] < 5:
                    break
                j = min(hurt, key=lambda j: s.hp[j])
                s.mana[h] -= 5
                s.hp[j] = min(100.0, float(s.hp[j]) + 15)
                self.stats["heals"] = self.stats.get("heals", 0) + 1

    # ---------- 探索 ----------
    def _explore(self):
        s = self.sim
        for st in s.settle.list:
            if not st["alive"] or not st.get("guild") or s.rng.random() > 0.3:
                continue
            if not s.finance.guild_open(st):                     # ギルドも依頼主もお金がなければ依頼を出さない
                continue
            ds = [d for d in self.list if d["alive"] and d["comp"] == s.comp[st["y"], st["x"]]
                  and abs(d["x"] - st["x"]) + abs(d["y"] - st["y"]) <= 60]
            if not ds:
                continue
            mem = np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & (s.job[: s.n] == G.J_ADVENTURER) & (s.hp[: s.n] >= 60))[0]
            wish = self.wishers(st)                              # 参加の希望者を先に（最大 4・残りを冒険者で埋める）
            for i in wish:
                s.job[i] = G.J_ADVENTURER
            mem = np.array([i for i in mem if int(i) not in wish], dtype=np.int64)
            if mem.size == 0 and not wish:
                continue
            fill = mem[np.argsort(-s.ability[mem, G.F_COMBAT])[: 4 - len(wish)]] if mem.size else np.array([], np.int64)
            party = np.array(wish + [int(i) for i in fill], dtype=np.int64)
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
        self._roles(party, people)
        vp = [int(i) for i in party if int(i) in getattr(s, "viewer_role", {})]
        if vp:                                                    # 参加者の隊が階に入った（ひまり・画面）
            names = "・".join(s.nm(i) for i in vp)
            s.event(f"「{names}」さんのパーティー（{len(party)} 人）が{d['name']}の{f + 1}階に入った", level=2, type="パーティー",
                    person=vp[0], dungeon=d["id"], floor=f + 1, floors=len(d["floors"]), members=[[s.nm(int(i)), getattr(s, "viewer_role", {}).get(int(i), "冒険者")] for i in party],
                    x=int(d["x"]), y=int(d["y"]))
            for i in vp:
                self.__dict__.setdefault("rest", {})[i] = s.t
        boss = f + 1 == len(d["floors"]) or f + 1 == 5
        tr = {} if (vp or boss or self.stats["explorations"] % 3 == 0) else None   # リプレイの記録: 参加者・ボスの階・探索 3 回に 1 回（038-C・数を抑える）
        r = C.battle(people, [C.monster(m) for m in mons], (d["x"], d["y"]), "hunt", names=(f"{st['name']}の冒険者", f"{d['name']}{f + 1}階"), trace=tr)
        if tr is not None:
            res = "勝ち" if r["winner"] == 0 else ("負け（撤退）" if r["winner"] == 1 else "引き分け（撤退）")
            for u in tr["units"]:
                if u["ref"][0] == "p":
                    i_ = int(u["ref"][1:])
                    u["hp1"] = round(float(s.hp[i_]), 1) if s.alive[i_] else 0.0
            who = f"「{'・'.join(s.nm(i) for i in vp)}」さんの隊" if vp else f"{st['name']}の冒険者の隊"
            s.event(f"{d['name']}の{f + 1}階の戦い（{who}{'・ボスの階' if boss else ''}）: {res}", level=2, type="ダンジョン戦闘",
                    person=(vp or [int(party[0])])[0], dungeon=d["id"], floor=f + 1, viewer=bool(vp), boss=boss,
                    floors=len(d["floors"]), result=res, rounds=int(r["rec"].get("rounds", 0)), units=tr["units"], hits=tr["hits"], x=int(d["x"]), y=int(d["y"]))
        self._heal(party)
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
        """依頼の報酬: 依頼主（ギルドの集落の市場）が実際のお金で払う（食料 units 単位分）。ギルドの会計は finance.guild_reward。"""
        if st.get("econ", 0) < 2 or not surv:
            return
        self.stats["rewards"] += self.sim.finance.guild_reward(st, surv, units * st["price"]["food"])   # 依頼主 → ギルド（手数料）→ 冒険者

    def _rank(self, i, pts):
        s = self.sim
        s.adv_pts[i] += pts
        r = min(len(RANKS) - 1, int(np.sqrt(s.adv_pts[i] / 3)))
        if r > s.adv_rank[i]:
            s.adv_rank[i] = r
            if r >= 4:
                s.event(f"冒険者{s.nm(i)}が{RANKS[r]}ランクになった", person=int(i))

    def _overflow(self, d):
        """長く誰も入らず、魔物が多いダンジョンから魔物があふれ出る。"""
        if d.get("first") and self.sim.t - d["t"] < 3600:          # 最初の F/E 級は生まれてから 現実 約 60 分は流出しない（038）
            return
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
