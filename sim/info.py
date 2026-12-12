"""情報伝達（SPEC 確定 A〜I: 口伝・手紙/伝令/郵便・新聞・通信魔法/無線・誤解と変質・情報統制・デマ・未知の発見・通信網）。

世界の実状態（事件）と、集落・国が手に入れた情報を分ける。集落は届いていない情報を知ることはできない。
- 情報: 重要度 2 以上の事件（観測した事実）から作る。起きた場所のいちばん近い集落が目撃して知る（正確さ 1）
- 口伝: 情報を持つ集落から、陸続きで近い（40 マス以内）集落へ、旅人が少しずつ伝える（道路があれば伝わりやすい）。
  伝わるたびに正確さが下がる（言葉が違えばもっと下がる）。正確さが 0.5 を下回った情報は「噂」として扱う（事実と区別）
- 商人・荷: 物流の荷が着いた集落は、送った集落の最近の情報を知り、その集落（と国）を発見する
- 手紙・伝令・郵便（文字＋舗装道路）: 同じ国の中で伝わりやすくなる
- 新聞（印刷）: 同じ国の中で、新聞のある集落には毎回届く
- 無線（電信）: 同じ国と条約のある国に、すぐ届く。通信魔法（魔導通信）: 持っている集落どうしで、世界中にすぐ届く
- 通信網（計算機）: 持っている集落どうしで、すべての情報が正確なまま届く（インターネット相当）
- 情報統制: 力の強い政治（権力 0.7 以上・発言 0.3 以下）の国は、自国の悪い知らせ（戦い・災害・終焉）を国の外へ出しにくくする
- デマ・偽情報: まれに、知っている他国についての根拠のない噂が生まれる（事実ではないと記録。公開の歴史では噂と明記）
- 発見: 知らない集落・国の情報が届くと発見する。国は知っている国とだけ外交・戦争をする
値（距離・確率・正確さの下がり方）は暫定（SPEC で「調整項目」）。
"""
from __future__ import annotations

import numpy as np

T_SCRIPT, T_ROADS, T_PRINT, T_TELEGRAPH, T_COMPUTER, T_MAGICCOMM = 9, 8, 32, 39, 40, 41
WORD_DIST = 40
WORD_P = 0.15
ROAD_BONUS = 1.5
WORD_ACC = 0.9
LANG_ACC = 0.85
RUMOR_ACC = 0.5
WITNESS_DIST = 30                # 事件を目撃できるのは、この距離の中の集落だけ（遠い海の上などは誰も知らない）
POST_P = 0.5
KEEP = 300                       # 集落が覚えている情報の数（古いものから忘れる。歴史の記録は消さない）
FAKE_P = 0.001
BAD_TYPES = {"戦闘", "終焉"}


class Info:
    def __init__(self, sim):
        self.sim = sim
        self.items: list[dict] = []
        self.seen_events = 0
        self.stats = {"items": 0, "rumors": 0, "fakes": 0, "word": 0, "trade": 0, "post": 0, "press": 0, "radio": 0, "magic": 0,
                      "net": 0, "censored": 0, "discovered_settlements": 0, "discovered_nations": 0}

    # ---------- 知っていること ----------
    def kb(self, st) -> dict:
        return st.setdefault("info", {})

    def knows_st(self, st, other_id) -> bool:
        return other_id == st["id"] or other_id in st.setdefault("known_st", set())

    def nation_knows(self, a, b) -> bool:
        """国 a が国 b を知っているか（a のどこかの集落が b の集落を知っている）。片方向（b が a を知っているとは限らない）。"""
        s = self.sim
        k = a.setdefault("known_nations", set())
        if b["id"] in k:
            return True
        bs = set(b["settlements"])
        for sid in a["settlements"]:
            if sid < len(s.settle.list) and bs & s.settle.list[sid].setdefault("known_st", set()):
                k.add(b["id"])
                self.stats["discovered_nations"] += 1
                return True
        return False

    def envoy(self, a, b) -> bool:
        """外交の知らせ: a が b を知っていて、b がまだ a を知らない時、使者が b の首都に a のことを伝える（接触）。"""
        s = self.sim
        ca, cb = s.nations.capital(a), s.nations.capital(b)
        if ca is None or cb is None:
            return False
        self._discover(cb, ca)
        self.stats["envoys"] = self.stats.get("envoys", 0) + 1
        s.event(f"{a['name']}の使者が{b['name']}に着いた", nation=a["id"])
        return self.nation_knows(b, a)

    def _discover(self, st, other):
        ks = st.setdefault("known_st", set())
        if other["id"] != st["id"] and other["id"] not in ks:
            ks.add(other["id"])
            self.stats["discovered_settlements"] += 1

    def _learn(self, st, iid, acc, via) -> bool:
        kb = self.kb(st)
        old = kb.get(iid)
        if old is not None and old["acc"] >= acc:
            return False
        kb[iid] = {"t": self.sim.t, "acc": round(float(acc), 4), "via": via}
        if len(kb) > KEEP:
            for k in sorted(kb, key=lambda k: kb[k]["t"])[: len(kb) - KEEP]:
                del kb[k]
        it = self.items[int(iid.rsplit("IN", 1)[1])]
        if acc >= RUMOR_ACC and it["truth"] and it.get("st") is not None and it["st"] < len(self.sim.settle.list):
            self._discover(st, self.sim.settle.list[it["st"]])   # 噂・デマでは発見しない（真実と同じに扱わない）
        return True

    def credible(self, st, iid) -> bool:
        """集落 st にとって、その情報を確かなこととして扱えるか（噂ではない）。真偽は集落には分からない。"""
        rec = self.kb(st).get(iid)
        return rec is not None and rec["acc"] >= RUMOR_ACC

    # ---------- 毎回 ----------
    def step(self):
        self._new_items()
        sts = [st for st in self.sim.settle.list if st["alive"]]
        if not sts:
            return
        self._word(sts)
        self._nation_channels(sts)
        self._global_channels(sts)
        self._fakes(sts)

    def _new_items(self):
        s = self.sim
        ev = s.events[self.seen_events:]
        self.seen_events = len(s.events)
        if not ev:
            return
        sts = [st for st in s.settle.list if st["alive"]]
        if not sts:
            return
        xy = np.array([[st["x"], st["y"]] for st in sts])
        for e in ev:
            if e.get("level", 1) < 2 or "x" not in e:
                continue
            dd = np.abs(xy[:, 0] - e["x"]) + np.abs(xy[:, 1] - e["y"])
            k = int(np.argmin(dd))
            near = sts[k]
            seen = dd[k] <= WITNESS_DIST                          # 近くに集落がなければ、誰も目撃していない
            nid = near.get("nation", -1)
            it = {"id": f"S{s.season}-IN{len(self.items)}", "event": e["id"], "t": e["t"], "type": e["type"], "level": e["level"],
                  "text": e["text"], "truth": True, "st": near["id"], "nation": nid if nid >= 0 else None, "x": e["x"], "y": e["y"]}
            self.items.append(it)
            self.stats["items"] += 1
            if seen:
                self._learn(near, it["id"], 1.0, "目撃")
            else:
                self.stats["unwitnessed"] = self.stats.get("unwitnessed", 0) + 1

    def _censored(self, it, src, dst) -> bool:
        """情報統制: 力の強い政治の国は、自国の悪い知らせを国の外へ出しにくい。"""
        if it["type"] not in BAD_TYPES or it["nation"] is None:
            return False
        if src.get("nation", -1) != it["nation"] or dst.get("nation", -1) == it["nation"]:
            return False
        n = self.sim.nations.list[it["nation"]]
        g = n.get("gov", {})
        if n["alive"] and g.get("power", 0) >= 0.7 and g.get("voice", 1) <= 0.3 and self.sim.rng.random() < 0.8:
            self.stats["censored"] += 1
            return True
        return False

    def _pass(self, src, dst, acc_mult, via, stat) -> int:
        n = 0
        for iid, rec in list(self.kb(src).items()):
            it = self.items[int(iid.rsplit("IN", 1)[1])]
            if self._censored(it, src, dst):
                continue
            acc = rec["acc"] * acc_mult
            if src.get("lang") is not None and dst.get("lang") is not None and src["lang"] != dst["lang"] and acc_mult < 1:
                acc *= LANG_ACC                                   # 言葉が違うと誤解が増える
            if self._learn(dst, iid, acc, via):
                n += 1
                if acc < RUMOR_ACC and rec["acc"] >= RUMOR_ACC:
                    self.stats["rumors"] += 1                     # ここで噂に変わった
        if n:
            self.stats[stat] += n
            self._discover(dst, src)
        return n

    def _word(self, sts):
        """口伝: 陸続きで近い集落へ、旅人が伝える（道路があれば伝わりやすい）。"""
        s = self.sim
        roads = s.economy.log.roads
        xy = np.array([[st["x"], st["y"]] for st in sts])
        comp = np.array([s.comp[st["y"], st["x"]] for st in sts])
        for i, a in enumerate(sts):
            if not self.kb(a):
                continue
            d = np.abs(xy[:, 0] - a["x"]) + np.abs(xy[:, 1] - a["y"])
            for j in np.nonzero((d <= WORD_DIST) & (comp == comp[i]) & (d > 0))[0]:
                b = sts[int(j)]
                p = WORD_P * (ROAD_BONUS if (min(a["id"], b["id"]), max(a["id"], b["id"])) in roads else 1.0)
                if a.get("livestock", 0.0) >= 5:
                    p *= 1.3                                      # 騎乗の使者（家畜のいる集落）は早く伝える
                if s.rng.random() < p:
                    self._pass(a, b, WORD_ACC, "口伝", "word")

    def on_trade(self, src, dst):
        """物流の荷が着いた: 送った集落の最近の情報が届き、その集落を発見する。"""
        if src is None or dst is None or src is dst:
            return
        self._discover(dst, src)
        self._discover(src, dst)
        self._pass(src, dst, 0.95, "商人", "trade")

    def _nation_channels(self, sts):
        from .tech import has
        s = self.sim
        by_n: dict[int, list] = {}
        for st in sts:
            if st.get("nation", -1) >= 0:
                by_n.setdefault(st["nation"], []).append(st)
        for nid, group in by_n.items():
            if len(group) < 2:
                continue
            pool = {}
            for st in group:                                       # 国の中で知られている情報（いちばん正確なもの）
                for iid, rec in self.kb(st).items():
                    if iid not in pool or pool[iid]["acc"] < rec["acc"]:
                        pool[iid] = rec
            for st in group:
                if has(st, T_TELEGRAPH):
                    mult, via, stat = 1.0, "無線", "radio"
                elif has(st, T_PRINT):
                    mult, via, stat = 0.99, "新聞", "press"
                elif has(st, T_SCRIPT) and has(st, T_ROADS) and s.rng.random() < POST_P:
                    mult, via, stat = 0.98, "郵便", "post"
                else:
                    continue
                n = 0
                for iid, rec in pool.items():
                    n += self._learn(st, iid, rec["acc"] * mult, via)
                self.stats[stat] += n
                for o in group:
                    self._discover(st, o)

    def _global_channels(self, sts):
        """通信魔法（魔導通信）・通信網（計算機）: 持っている集落どうしで世界中にすぐ届く。"""
        from .tech import has
        for bit, via, stat, mult in ((T_COMPUTER, "通信網", "net", 1.0), (T_MAGICCOMM, "通信魔法", "magic", 0.98)):
            group = [st for st in sts if has(st, bit)]
            if len(group) < 2:
                continue
            pool = {}
            for st in group:
                for iid, rec in self.kb(st).items():
                    if iid not in pool or pool[iid]["acc"] < rec["acc"]:
                        pool[iid] = rec
            for st in group:
                n = 0
                for iid, rec in pool.items():
                    it = self.items[int(iid.rsplit("IN", 1)[1])]
                    src = self.sim.settle.list[it["st"]] if it.get("st") is not None else st
                    if self._censored(it, src, st):
                        continue
                    n += self._learn(st, iid, rec["acc"] * mult, via)
                self.stats[stat] += n
                for o in group:
                    self._discover(st, o)

    def _fakes(self, sts):
        """デマ・偽情報: 知っている他国についての根拠のない噂が、まれに生まれる（事実ではないと記録）。"""
        s = self.sim
        for st in sts:
            if s.rng.random() >= FAKE_P:
                continue
            others = [n for n in s.nations.list if n["alive"] and n["id"] != st.get("nation", -1)
                      and set(n["settlements"]) & st.setdefault("known_st", set())]
            if not others:
                continue
            n = others[int(s.rng.integers(len(others)))]
            text = f"{n['name']}が攻めてくるという噂"
            it = {"id": f"S{s.season}-IN{len(self.items)}", "event": None, "t": s.t, "type": "噂", "level": 2, "text": text,
                  "truth": False, "st": st["id"], "nation": n["id"], "x": st["x"], "y": st["y"]}
            self.items.append(it)
            self.stats["fakes"] += 1
            self._learn(st, it["id"], 0.4, "噂")

    def summary(self) -> dict:
        st = self.stats
        return {"情報": st["items"], "噂に変わった": st["rumors"], "デマ": st["fakes"], "口伝": st["word"], "商人": st["trade"],
                "郵便": st["post"], "新聞": st["press"], "無線": st["radio"], "通信魔法": st["magic"], "通信網": st["net"],
                "統制": st["censored"], "発見した集落": st["discovered_settlements"], "発見した国": st["discovered_nations"]}
