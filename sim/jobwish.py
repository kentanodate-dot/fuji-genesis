"""視聴者の職業希望の受付と就職（GPT_TASK:046-ADD）。コマンドの登録は sim/jobcmd.py。

状態は 5 つ: 受付（記録した）・就職待ち（理由つき）・就職完了・変更不可（理由つき）・準備中（未実装の職業）。
- 条件を満たさない間は、待つだけ（強制成人・無償の技能・無条件の職業変更はしない）。条件がそろった時に、集落の職の割り振りより先に就職させる
- 同じ状態・同じ理由の連投は、新しい事件を出さない（荒らし・連投の防止）。職業の希望は 1 人 1 つ（後の希望が前の待ちを置き換える）
"""
from __future__ import annotations

import numpy as np

from . import growth as G
from .crafts import REQ_TECH, crowded, ensure, job_cap
from .jobcmd import JOBS

JOB_ID = {"遺跡調査員": G.J_RUINS, "鍛冶師": G.J_SMITH, "錬金術師": G.J_ALCH, "魔道具師": G.J_ARTIF, "医師": G.J_DOCTOR, "歴史家": G.J_HIST,
          "建築家": G.J_ARCH, "芸術家": G.J_ARTIST, "魔物使い": G.J_TAMER, "教師": G.J_TEACHER, "吟遊詩人": G.J_BARD, "音楽家": G.J_MUSIC}       # impl=True の職業だけ。足す時は jobcmd.JOBS と同時に
MSG_GAP_T = 60                                              # 同じ人の同じ通知は世界の時刻で 60 に 1 回


def _wishes(s) -> dict:
    return s.__dict__.setdefault("job_wish", {})             # {人物 ID: {"job", "reason", "name"}}（就職待ち）


def check(s, i: int, job: str) -> tuple[str, str]:
    """("ok"|"wait"|"deny", 理由)。wait は条件がそろえば就ける。deny はこの人は今なれない。"""
    i = int(i)
    if int(s.job[i]) == JOB_ID[job]:
        return "deny", f"すでに{job}"
    if job == "鍛冶師" and i in s.legends.heroes:
        return "deny", "英雄になった人は鍛冶師になれない（鍛冶師のあいだは英雄にならない決まり）"
    if not bool(s.adults(np.array([i]))[0]):
        return "wait", "大人になるまで待つ"
    h = int(s.settle.home[i])
    if job != "遺跡調査員" and h < 0:
        return "wait", "働き先の集落に住むまで待つ"
    if job in REQ_TECH and h >= 0:                                    # 049: 実機能のある職は、集落の技術・定員・資材を満たす時だけ
        st = s.settle.list[h]
        ok, why = ensure(s).tech_ok(st, job)
        if not ok:
            return "wait", why
        n = int(((s.settle.home[: s.n] == h) & s.alive[: s.n] & (s.job[: s.n] == JOB_ID[job])).sum())
        if n >= job_cap(st) or crowded(s, st):
            return "wait", "この集落の同じ職の枠が空くまで待つ"
    return "ok", ""


def _notify(s, i, name, job, status, reason="", force=False) -> None:
    last = s.__dict__.setdefault("job_msg_t", {})
    key = (int(i), job, status, reason)
    if not force and s.t - last.get(key, -10**9) < MSG_GAP_T:
        return
    last[key] = s.t
    tail = f"（{reason}）" if reason else ""
    text = {"受付": f"「{name}」さんが{job}を希望した", "就職待ち": f"「{name}」さんが{job}を希望した・就職待ち{tail}",
            "就職完了": f"「{name}」さんが{job}になった（{JOBS[job]['effect']}）", "変更不可": f"「{name}」さんの{job}の希望は今は受けられない{tail}",
            "準備中": f"「{name}」さんが{job}を希望した（準備中{tail}）"}[status]
    s.event(text, level=1, type="職業希望", person=int(i), name=name, job=job, status=status, reason=reason or None)


def request(s, i: int, name: str, job: str) -> str:
    """職業の希望を受け付け、条件がそろっていればその場で就職。返すのは最終の状態。"""
    if not JOBS[job]["impl"]:
        _notify(s, i, name, job, "準備中", "この職業はまだ導入されていない")
        return "準備中"
    verdict, why = check(s, i, job)
    if verdict == "deny":
        _wishes(s).pop(int(i), None)
        _notify(s, i, name, job, "変更不可", why)
        return "変更不可"
    if verdict == "wait":
        prev = _wishes(s).get(int(i))
        _wishes(s)[int(i)] = {"job": job, "reason": why, "name": name}
        if not (prev and prev["job"] == job and prev["reason"] == why):
            _notify(s, i, name, job, "就職待ち", why, force=True)
        return "就職待ち"
    _take(s, i, name, job)
    return "就職完了"


def _take(s, i: int, name: str, job: str) -> None:
    s.job[int(i)] = JOB_ID[job]
    if job != "遺跡調査員":
        ensure(s).hire(int(i), JOB_ID[job], "コメントの希望")
    _wishes(s).pop(int(i), None)
    _notify(s, i, name, job, "就職完了", force=True)


def step(s) -> None:
    """就職待ちの人の条件を調べる（毎 tick）。条件がそろえば就職（集落の職の割り振りは遺跡調査員・鍛冶師を動かさない）。"""
    w = _wishes(s)
    for i in list(w):
        rec = w[i]
        if not s.alive[i]:
            del w[i]                                        # 亡くなったら希望は持ち越さない（転生後はまたコマンドで）
            continue
        verdict, why = check(s, i, rec["job"])
        if verdict == "ok":
            _take(s, i, rec["name"], rec["job"])
        elif verdict == "deny":
            del w[i]
            _notify(s, i, rec["name"], rec["job"], "変更不可", why)
        elif why != rec["reason"]:
            rec["reason"] = why
            _notify(s, i, rec["name"], rec["job"], "就職待ち", why, force=True)
