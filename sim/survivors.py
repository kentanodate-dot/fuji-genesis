"""終焉の生存者の名簿・命名・次の期の確定転生（GPT_DECISION:011-END-SURVIVOR、プロデューサー追加承認 2026-12-12）。

ユーザー原文:「シーズン終焉時に生き残ったやつは、個体データを登録して視聴者に名前をつけれるようにする。次回必ずどこかで転生させる」
既存のルールは変えない: 全滅まで進む・強制的に死なせない・次の期は人口 0 から・富士出生 1 分 1 体・個体を生きたまま持ち越さない。
- 判定（暫定の実装詳細。設定 JUDGE_AFTER_END_H で変えられる）: 終焉期間に入って 3 時間の時点で生きている知的個体の全員。
  それより前に全滅したら、全滅の直前まで生きていた個体（同じ時に最後まで生きた者は全員）。人数の上限で外さない。判定の後も自然な全滅まで続ける
- 名簿: 永続の魂 ID・前世の個体 ID・種族・名前（表示名）・年齢・職業・才能・能力・功績・所属・判定の時の状態。亡くなった時の死因と最後の記録も残す
- 命名: 任意。ゲームの中の個体の表示名だけ（視聴者の個人情報は扱わない）。受付は set_name（後続の視聴者参加でコメントからつなぐ）。
  空・長すぎ・使えない文字・他の生存者と同じ名前・同じ人からの連投（同じ魂に 3 回まで）は受け付けない。すべて記録（監査）。
  名前を待ってゲームを止めない。転生の時に名前がなければ既定の名前で生まれ、後で付いた名前は「後から付いた名」として記録する（歴史は書き換えない）
- 確定転生: 次の期の富士出生の枠に予約し、決まった間隔（出生の 8 割までに均等に）で必ず 1 魂 1 回生まれさせる（くじ引きにしない）。
  出生の数は変えない。種族と場所は富士出生のまま。才能（成長率）だけ前世から（既存の転生と同じ。功績の水増しや累積の強化はしない）。
  英雄の転生の候補と重なれば確定転生だけにする（二重にしない）。神格化された魂は確定転生にせず「競合（判断待ち）」として記録する。
  予約が出生の枠に入りきらなければ、入りきらない数を記録して報告する（出生を増やす・候補を削る・先送りはしない）
"""
from __future__ import annotations

import re
import unicodedata

import numpy as np

JUDGE_AFTER_END_H = 3.0          # 終焉期間に入ってからの判定の時（プロデューサーが別の時点を指定したら変える）
NAME_MAX = 16
NAME_TRIES = 3
SLOT_SPAN = 0.8                  # 予約は出生の 8 割までに均等に置く
BAD_NAME = re.compile(r"[<>{}\[\]\\/@#$%^&*=|`~\x00-\x1f]|https?:|www\.")
INVISIBLE = re.compile("[\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]")
NG_WORDS = ("死ね", "殺す", "ころす", "しね", "fuck", "shit")      # 不適切な名前（暫定の一覧。運営が足せる）
OVERRIDE = "運営"


def life_name(sim, i: int) -> str:
    """この生涯の名前（生成済みの名前・視聴者が付けた名前をそのまま使う）。"""
    from .names import name as _nm
    return _nm(sim, int(i))


def shown_name(r: dict) -> str:
    """名簿の表示名（046-A）: 来世の命名 → この生涯の名前 → 旧版の既定名。番号だけの表示にしない。"""
    return r.get("name") or r.get("birth_name") or r.get("default_name") or r.get("person") or "（名前不明）"


def normalize(name: str) -> str:
    return unicodedata.normalize("NFKC", name or "").strip()


def check_name(roster: list[dict], audit: list[dict], soul: str, name: str, by: str):
    """命名の確認（期をまたいでも同じ規則）。(受け付けるか, 理由, 正規化した名前)。"""
    r = next((x for x in roster if x["soul"] == soul), None)
    nm = normalize(name)
    if r is None:
        return False, "名簿にない魂", nm
    if not nm:
        return False, "空の名前", nm
    if INVISIBLE.search(name or ""):
        return False, "見えない文字", nm
    if len(nm) > NAME_MAX:
        return False, f"{NAME_MAX} 文字まで", nm
    if BAD_NAME.search(nm):
        return False, "使えない文字・リンク", nm
    if any(w in nm.lower() for w in NG_WORDS):
        return False, "不適切な名前", nm
    if any(normalize(x.get("name") or "") == nm and x["soul"] != soul for x in roster):
        return False, "ほかの生存者と同じ名前", nm
    if r.get("name") and by != OVERRIDE:
        return False, "すでに名前がある（上書きは運営だけ）", nm
    tries = sum(1 for a in audit if a["soul"] == soul and a["by"] == by)
    if tries >= NAME_TRIES:
        return False, "同じ人からの連投", nm
    return True, "受け付けた", nm


class Survivors:
    def __init__(self, sim):
        self.sim = sim
        self.judged = False
        self.judge_t = None
        self.rule = None
        self.roster: list[dict] = []
        self.audit: list[dict] = []

    # ---------- 判定 ----------
    def step(self):
        s, E = self.sim, self.sim.endtimes
        if self.judged:
            return
        end = E.season_s()
        if E.phase == "終焉期間" and s.t >= end + JUDGE_AFTER_END_H * 3600:
            ids = np.nonzero(s.alive[: s.n])[0]
            self._judge(ids, f"終焉期間 {JUDGE_AFTER_END_H:g} 時間の時点で生きていた")
        elif E.phase == "全滅":
            dt = s.died_t[: s.n]
            last = int(dt.max()) if s.n else -1
            ids = np.nonzero(dt == last)[0] if last >= 0 else np.zeros(0, int)
            self._judge(ids, "その前に全滅したので、最後まで生きていた")

    def _judge(self, ids, rule):
        from .season import soul_key
        from .species import SPECIES
        s = self.sim
        self.judged = True
        self.judge_t = s.t
        self.rule = rule
        for i in ids.tolist():
            h = int(s.settle.home[i])
            st = s.settle.list[h] if h >= 0 else None
            titles = [t["title"] for t in getattr(s.fantasy, "titles", []) if t["person"] == i]
            life = life_name(s, i)
            self.roster.append({
                "soul": soul_key(s, i), "person": f"S{s.season}-P{i}", "local": int(i), "species": SPECIES[int(s.species[i])]["name"],
                "name": None, "birth_name": life, "life_name": life,     # name = 来世の命名欄。birth_name = この生涯の名前（046-A: 命名で書き換えない）
                "default_name": f"名もなき生存者（S{s.season}-P{i}）", "season": int(s.season), "age": round(float(s.age[i]) / 360, 1),
                "job": int(s.job[i]), "ranks": s.ranks[i].tolist(), "ability": [round(float(x), 1) for x in s.ability[i]],
                "deeds": {"kills": int(s.kills[i]), "hero": i in s.legends.heroes, "titles": titles},
                "settlement": f"S{s.season}-ST{h}" if st else None, "nation": f"S{s.season}-N{st['nation']}" if st and st.get("nation", -1) >= 0 else None,
                "state": {"alive": bool(s.alive[i]), "hp": round(float(s.hp[i]), 1), "x": int(s.x[i]), "y": int(s.y[i]), "t": int(s.t)},
                "death": None, "conflict": None})
        s.event(f"終焉の生存者が決まった（{len(self.roster)} 人・{rule}）", level=3)

    def finalize(self):
        """全滅の後: 生存者の死亡の記録（死因・時刻）を名簿に入れる。"""
        from .sim import DEATH
        s = self.sim
        if not self.judged:
            self.step()
        for r in self.roster:
            i = r["local"]
            r["death"] = {"t": int(s.died_t[i]), "cause": DEATH[int(s.cause[i])]} if not s.alive[i] else None

    # ---------- 命名（受付と監査） ----------
    def set_name(self, soul: str, name: str, by: str = "運営") -> tuple[bool, str]:
        ok, why, nm = check_name(self.roster, self.audit, soul, name, by)
        self.audit.append({"t": int(self.sim.t), "soul": soul, "name": nm, "by": by, "ok": ok, "why": why})
        if ok:
            r = next(x for x in self.roster if x["soul"] == soul)
            r["name"] = nm
            r["named_by"] = name_kind(by)                       # 命名元（視聴者・運営）。実況は名前の由来を作らずこれを見る
        return ok, why

    def records(self):
        return [{"kind": "end_survivor", "judge_t": self.judge_t, "rule": self.rule, **{k: v for k, v in r.items() if k != "local"}}
                for r in self.roster]


def name_kind(by: str) -> str:
    """命名した人の種類（個人は残さない）: 視聴者（ひまりのコメントの HMAC の識別子）か運営か。"""
    return "視聴者" if str(by).startswith("viewer-") else "運営"


def reserve(souls: dict, roster: list[dict], births: int) -> dict:
    """次の期の確定転生の予約: 富士出生の何番目に生まれるかを決める（くじ引きにしない）。
    魂が見つからない名簿は黙って飛ばさず missing に記録する。8 割の枠に入らなければ全出生の枠で入るかを確かめ、
    それでも入らない数は short（判断待ち）。神格化と重なる魂は conflicts（判断待ち）。"""
    keys, missing, conflicts = [], [], []
    for r in roster:
        v = souls.get(r["soul"])
        if v is None:
            missing.append(r["soul"])
            r["conflict"] = "魂の記録が見つからない（判断待ち）"
            continue
        if v.get("deified"):
            r["conflict"] = "神格化と確定転生の競合（判断待ち）"
            v["guaranteed_conflict"] = True
            conflicts.append(r["soul"])
            continue
        v["guaranteed"] = True
        v["candidate"] = False                                   # 英雄の転生の候補と二重にしない
        keys.append(r["soul"])
    span = SLOT_SPAN
    cap = int(births * span)
    if len(keys) > cap:                                      # 8 割で入らなければ、全出生の枠で入るかを確かめる
        span, cap = 1.0, births
    slots = {}
    n = min(len(keys), cap)
    for k, key in enumerate(keys[:cap]):
        slots[int((k + 1) * cap / (n + 1))] = key
    return {"slots": slots, "short": max(0, len(keys) - cap), "count": len(keys), "span": span, "missing": missing, "conflicts": conflicts}


def repair_display_names(sim, src) -> int:
    """再開の時（046-A）: 旧版の既定名（名もなき生存者）で生まれた転生者の「今の表示名」を、前世の名前へ直す。
    前世の名前は博物館と同じ規則（名簿の birth_name か、同じ期・同じ人物 ID の歴史）で、魂 ID が一致するものだけ。原本（歴史・事件）は変えない。"""
    import re
    from pathlib import Path
    rx = re.compile(r"^名もなき生存者（S\d+-P\d+）$")
    bad = [i for i, nm in getattr(sim, "display_names", {}).items() if rx.match(nm or "")]
    if not bad:
        return 0
    from museum.build import _life_names
    src = Path(src)
    seasons = sorted(int(p.stem.split("_S")[1]) for p in src.glob("history_S*.jsonl") if int(p.stem.split("_S")[1]) < sim.season)
    life = _life_names(src, seasons)
    n = 0
    for i in bad:
        lf = life.get(sim.soul_of.get(int(i)))
        if lf:
            sim.display_names[i] = lf["name"]
            n += 1
    return n
