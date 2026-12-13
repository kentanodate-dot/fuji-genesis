"""部分準備金制度（GPT_DECISION:013-RESERVE、2026-12-13 プロデューサー承認 B）。Finance に混ぜて使う。値はすべて暫定。

- 準備資産: 発行者（銀行・商会）の手元にある、換金できるお金（集落の貨幣・国の通貨・共通通貨。自分や他人の券は入れない）
- 流通債務: 出した券の残り（裏付けの記録 = 流通量。検算あり）
- 準備率 = 準備資産 ÷ 流通債務。最低 20%（MIN_RESERVE）
- 単位: 券の額面は「発行者の通貨 1 単位」。流通債務・準備資産・救済の必要額・払い戻し・銀行の損はすべて額面（発行者の通貨）で数える。
  券の市場の価値（下落・暴落）は表示と持ち主の評価だけに使い、準備率の計算には使わない（下落で準備率がよく見える循環をなくす）
- 払い戻しは額面で、取り付けでは持ち主全員に按分（先に来た人だけが得をしない）
- 準備率が最低を下回ると: 新しい発行を止める・信用が下がる・券の価値が下がる（準備率に応じて。最低で 1 割）
  信用が 0.5 を下回ると取り付け（持ち主が一斉に払い戻しを求める）。払い戻せない分は持ち主の損（銀行なら貸倒れ → 取り付けの連鎖）
  取り付けで払い戻しきれなければ破綻（銀行は破綻、商会は倒産）
- 国の金融規制: 自国や近くで券の破綻・取り付けを見た国が導入する。規制のある国の発行者は、準備率を下回るまでは使えない
  （銀行の貸出・商会の仕入れを、準備率を保てる額までに抑える）
- 国の任意の救済: 取り付けの前に、余裕のある国庫が確率で最低の準備率まで融資する（借りとして記録。財源は国庫の実際のお金）
お金は口座どうしでしか動かさない（無からお金を作らない）。強制のイベントはない。
"""
from __future__ import annotations

MIN_RESERVE = 0.2         # 最低準備率（暫定）
RUN_CREDIT = 0.5          # 信用がこれ未満で取り付け
CRASH_FLOOR = 0.1         # 券の価値の下限（元の 1 割）
RESERVE_DROP = 0.1        # 準備率が最低を下回るたびに信用が下がる
RESERVE_GAIN = 0.02       # 最低を保っていると少しずつ戻る
RESCUE_P = 0.5            # 救済する確率（任意）
RESCUE_SHARE = 0.3        # 救済は国庫の 3 割まで
REG_SPREAD_P = 0.5        # 近くの国が規制を真似る確率
REG_RANGE = 3             # 規制を真似る近さ（外交の相手の近い国）


class ReserveMixin:
    # ---------- 準備資産・流通債務 ----------
    def convertible(self, cur) -> bool:
        """換金できるお金: 集落の貨幣・国の通貨・共通通貨（銀行券・商会券などの私的な券は入れない）。"""
        return self.sim.economy.cur[cur]["issuer"][0] not in ("b", "c")

    def reserve_assets(self, acc) -> float:
        """換金できる手元のお金を、発行者の通貨（額面の単位）で数える。券の市場の価値は使わない。"""
        e, o = self.sim.economy, acc[1]
        if o.get("note_cur") is None:
            return 0.0
        base = o["cur"]
        return float(sum(amt * e.fx(c, base) for c, amt in o["wallet"].items() if amt > 1e-12 and c != o["note_cur"] and self.convertible(c)))

    def reserve_ratio(self, acc) -> float:
        liab = acc[1].get("backing", 0.0)
        return float("inf") if liab <= 1e-9 else self.reserve_assets(acc) / liab

    def issuer_nation(self, acc):
        s = self.sim
        o = acc[1]
        nid = o["nation"] if acc[0] == "b" else s.settle.list[o["home"]].get("nation", -1)
        return s.nations.list[nid] if nid is not None and nid >= 0 else None

    def regulated(self, acc) -> bool:
        n = self.issuer_nation(acc)
        return bool(n and n["alive"] and n.get("fin_reg")) and acc[1].get("note_cur") is not None and acc[1].get("backing", 0.0) > 1e-9

    def spendable(self, acc, cur) -> float:
        """規制のある国の発行者が使ってよい額（準備率を最低に保てるまで）。規制がなければ手元の全部。"""
        e = self.sim.economy
        have = e.bal(acc, cur)
        if not self.regulated(acc) or not self.convertible(cur):
            return have
        o = acc[1]
        spare = (self.reserve_assets(acc) - MIN_RESERVE * o["backing"]) * e.fx(o["cur"], cur)   # 額面の単位 → 使う通貨
        return max(0.0, min(have, spare))

    # ---------- 払い戻し（一部・全部） ----------
    def _pay_par(self, issuer, holder, amount_base) -> float:
        """額面（発行者の通貨）で amount_base を払う。発行者の通貨から先に、足りなければ他の換金できるお金を為替で。払った額（額面）を返す。"""
        e, o = self.sim.economy, issuer[1]
        base, got = o["cur"], 0.0
        for cur in sorted(o["wallet"], key=lambda c: c != base):
            if got >= amount_base - 1e-12 or cur == o["note_cur"] or not self.convertible(cur):
                continue
            want_ccy = (amount_base - got) * e.fx(base, cur)
            got += e.pay(issuer, holder, cur, min(e.bal(issuer, cur), want_ccy)) * e.fx(cur, base)
        return got

    def redeem_part(self, issuer, holder, h, share=1.0) -> float:
        """持ち主の券 h を回収し、額面の share の割合を払う（取り付けの按分）。足りない分は持ち主の損（銀行なら貸倒れとして記録）。"""
        e, o = self.sim.economy, issuer[1]
        nc = o["note_cur"]
        h = min(h, e.bal(holder, nc))
        if h <= 1e-9:
            return 0.0
        e.burn(nc, holder, h)                                    # 流通債務は burn で減る（economy._note_liability）
        got = self._pay_par(issuer, holder, h * share)
        lost = max(0.0, h - got)
        self.stats["note_redeemed"] += got
        self.stats["note_lost"] += lost
        if lost > 1e-9 and holder[0] == "b":                    # 連鎖: 持っていた銀行の損（銀行の通貨に直す）→ 取り付けの判定
            holder[1]["losses"].append((self.sim.t, lost * e.fx(o["cur"], holder[1]["cur"])))
            self.stats["chain_bank_losses"] = self.stats.get("chain_bank_losses", 0) + 1
            holder[1].setdefault("note_loss_t", []).append(self.sim.t)
        return got

    def redeem_everyone(self, issuer) -> float:
        """持ち主全員の券を、準備資産の範囲で按分して払い戻す。払った額（額面）を返す。"""
        e, o = self.sim.economy, issuer[1]
        nc = o["note_cur"]
        holders = [(h, e.bal(h, nc)) for h in self.note_holders() if h[1] is not o and e.bal(h, nc) > 1e-9]
        claims = sum(v for _, v in holders)
        if claims <= 1e-9:
            return 0.0
        share = min(1.0, self.reserve_assets(issuer) / claims)
        return sum(self.redeem_part(issuer, h, v, share) for h, v in holders)

    # ---------- 毎回（6 回ごと）の判定 ----------
    def reserve_step(self, acc):
        """準備率を見て、発行の停止・信用・券の価値・救済・取り付け・破綻を決める（自然に起きるもの。強制しない）。"""
        s, e, o = self.sim, self.sim.economy, acc[1]
        nc = o.get("note_cur")
        if nc is None or not o["alive"]:
            return
        base = e.cur[o["cur"]]["index"]                         # 券の額面の価値（発行者の通貨と同じ）
        if o.get("backing", 0.0) <= 1e-9:
            e.cur[nc]["index"] = base
            o["note_halt"] = False
            return
        r = self.reserve_ratio(acc)
        o["reserve_ratio"] = round(r, 4)
        spec = (acc[0], o["id"])
        if r >= MIN_RESERVE:
            if o.get("note_halt"):
                s.event(f"{o['name']}の券の準備率が戻り、発行を再開した", **self._place(acc))
            o["note_halt"] = False
            self._credit(spec, RESERVE_GAIN)
            e.cur[nc]["index"] = base
            return
        if not o.get("note_halt"):
            o["note_halt"] = True
            self.stats["note_halts"] = self.stats.get("note_halts", 0) + 1
            s.event(f"{o['name']}の券の準備率が{int(MIN_RESERVE * 100)}%を下回り、新しい発行を止めた（準備率 {r:.0%}）", **self._place(acc))
        self._credit(spec, -RESERVE_DROP)
        e.cur[nc]["index"] = base * max(CRASH_FLOOR, r / MIN_RESERVE)   # 券の価値が下がる（暴落）
        if e.cur[nc]["index"] < 0.5 * base and not o.get("crashed"):
            o["crashed"] = True
            self.stats["note_crashes"] = self.stats.get("note_crashes", 0) + 1
            s.event(f"{e.cur[nc]['name']}の価値が暴落した（準備率 {r:.0%}）", **self._place(acc))
        if self.score(spec) >= RUN_CREDIT:
            return
        if self._rescue(acc):
            return
        self._run(acc)

    def _place(self, acc):
        o = acc[1]
        return {"nation": o["nation"]} if acc[0] == "b" else {"settlement": o["home"]}

    def _rescue(self, acc) -> bool:
        """国の任意の救済: 余裕のある国庫が、最低の準備率まで融資する（借りとして記録）。"""
        s, e, o = self.sim, self.sim.economy, acc[1]
        n = self.issuer_nation(acc)
        if n is None or not n["alive"] or n.get("cur") is None or n.get("fiscal") == "緊縮" or s.rng.random() > RESCUE_P:
            return False
        if n.get("bankrupt_t", -1e18) > s.t - 30 * 600:
            return False                                           # 破産したばかりの国は救えない
        cur = n["cur"]
        short = (MIN_RESERVE * 1.001 * o["backing"] - self.reserve_assets(acc)) * e.fx(o["cur"], cur)   # 額面の単位 → 国の通貨（丸めで下回らないよう少しだけ多く）
        v = e.pay(("t", n), acc, cur, min(short, e.bal(("t", n), cur) * RESCUE_SHARE))
        if v <= 1e-9:
            return False
        if v < short - 1e-9:
            self.stats["rescue_short"] = self.stats.get("rescue_short", 0) + 1   # 国庫が足りず、最低の準備率まで戻せなかった
        self.owe("救済融資", (acc[0], o["id"]), ("t", n["id"]), cur, v)
        self.stats["rescues"] = self.stats.get("rescues", 0) + 1
        self.stats["rescue_paid"] = self.stats.get("rescue_paid", 0.0) + v
        s.event(f"{n['name']}が{o['name']}を救済した（融資 {v:.1f}）", nation=n["id"])
        return self.reserve_ratio(acc) >= MIN_RESERVE - 1e-9

    def _run(self, acc):
        """取り付け: 持ち主が一斉に払い戻しを求める。準備資産が尽きても債務が残れば破綻。"""
        s, e, F, o = self.sim, self.sim.economy, self.sim.economy.firms, acc[1]
        nc = o["note_cur"]
        self.stats["note_runs"] = self.stats.get("note_runs", 0) + 1
        s.event(f"{o['name']}の券に取り付け騒ぎが起きた", **self._place(acc))
        lost0 = self.stats["note_lost"]
        self.redeem_everyone(acc)                                  # 持ち主全員に按分
        if self.stats["note_lost"] - lost0 > 1e-9:                # 払い戻しきれなかった（持ち主に損を出した）→ 破綻
            self.stats["note_failures"] = self.stats.get("note_failures", 0) + 1
            n = self.issuer_nation(acc)
            if acc[0] == "b":
                F._fail(o, "券の取り付けで払い戻せず")
            else:
                F._close(o, "券の取り付けで払い戻せず", bankrupt=True)
            self._adopt_regulation(n)
        elif self.issuer_nation(acc) is not None:
            self._adopt_regulation(self.issuer_nation(acc), quiet_neighbors=True)

    def _adopt_regulation(self, n, quiet_neighbors=False):
        """券の破綻・取り付けを見た国が金融規制を入れる。近くの国も確率で真似る。"""
        s = self.sim
        if n is None or not n["alive"]:
            return
        targets = [n] + ([] if quiet_neighbors else [m for m in s.nations.neighbors(n)[:REG_RANGE] if s.rng.random() < REG_SPREAD_P])
        for m in targets:
            if m["alive"] and not m.get("fin_reg"):
                m["fin_reg"] = True
                m["fin_reg_t"] = s.t
                self.stats["regulations"] = self.stats.get("regulations", 0) + 1
                s.event(f"{m['name']}が金融規制を始めた（券を出す銀行・商会に準備率{int(MIN_RESERVE * 100)}%を守らせる）", nation=m["id"])
