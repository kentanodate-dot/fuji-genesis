"""職業の実機能（MUSE_TASK:049）: 錬金術師・魔道具師・医師・歴史家・建築家・芸術家・魔物使い・教師。

- 10 分ごと（CHECK_TICKS）に、集落の職人が実際の資材（木材・鉱石・魔力・食料）を使って働き、結果を記録 book に残す。結果は事件にも出る
- 鍛冶師（045・sim/equipment.py）と遺跡調査員（041・sim/season.py）の形に合わせる: 職業ごとの腕の段階（見習い〜名）・永続の作り手の記録・名前つきの作品
- 資材の検算: 木材は settle.stats["wood_used"]・鉱石は magic.use_ore・魔力は magic.spend・食料は stats["shared"]・道具は economy.stats["tools_made"] に記録（sim/economy.py の検算に合う）
- 記録 book は期をまたいで残す（偉人・師弟・名家・世界遺産などは sim/renown.py）。現物（作品・建物）は遺跡のルールに従う
"""
from __future__ import annotations

import numpy as np

from . import growth as G
from .tech import has

PRO_JOBS = {G.J_SMITH: "鍛冶師", G.J_ALCH: "錬金術師", G.J_ARTIF: "魔道具師", G.J_DOCTOR: "医師", G.J_HIST: "歴史家", G.J_ARCH: "建築家",
            G.J_ARTIST: "芸術家", G.J_TAMER: "魔物使い", G.J_TEACHER: "教師", G.J_BARD: "吟遊詩人", G.J_MUSIC: "音楽家"}
NEW_JOBS = (G.J_ALCH, G.J_ARTIF, G.J_DOCTOR, G.J_HIST, G.J_ARCH, G.J_ARTIST, G.J_TAMER, G.J_TEACHER, G.J_BARD, G.J_MUSIC)
FIELD = {G.J_SMITH: G.F_PROD, G.J_ALCH: G.F_RESEARCH, G.J_ARTIF: G.F_MAGIC, G.J_DOCTOR: G.F_RESEARCH, G.J_HIST: G.F_RESEARCH,
         G.J_ARCH: G.F_PROD, G.J_ARTIST: G.F_PROD, G.J_TAMER: G.F_COMBAT, G.J_TEACHER: G.F_EDU, G.J_BARD: G.F_EDU, G.J_MUSIC: G.F_PROD}
REQ_TECH = {"錬金術師": (4, "薬草学"), "魔道具師": (16, "魔法理論"), "医師": (4, "薬草学"), "歴史家": (9, "文字"), "建築家": (11, "石材加工"),
            "芸術家": None, "魔物使い": (20, "牧畜"), "教師": (9, "文字"), "吟遊詩人": None, "音楽家": None}
STEP_K = [0, 6, 25, 70]                                   # 腕の段階（成果の点数）。見習い・一人前・熟練・名
TITLE_FMT = {"医師": ["見習い医師", "医師", "熟練医師", "名医"], "教師": ["見習い教師", "教師", "熟練教師", "名教師"]}
JOB_CAP_MIN = 2                                           # 1 つの集落に置ける同じ職の上限 = 2 + 人口 / 15
NAME_A = list("暁朧蒼霞翠紅白黒金銀碧雪風月星灯凪")
NAME_B = list("露光影雲花波峰野海空")
ART_KINDS = {"楽曲": None, "文学": 9, "彫刻": 11, "絵画": 9}   # 種類: 必要な技術（None は不要）
ART_CAP = 12                                              # 1 人の芸術家が 1 期に残せる作品（むやみに増やさない）
TAMEABLE = {"スライム": 1, "ビッグスライム": 3, "魔狼": 2, "大魔狼": 6}   # 魔物の種類: 必要な腕（従魔の最低レベル）
TAME_JOB = {"スライム": "清掃", "ビッグスライム": "清掃", "魔狼": "番", "大魔狼": "番・騎乗"}
LANDMARKS = {  # 種類: (必要な技術, 木材, 鉱石, 工数, 最低人口)
    "神殿": (9, 30.0, 0.0, 20, 15), "図書館": (10, 40.0, 0.0, 30, 20), "闘技場": (11, 50.0, 0.0, 40, 30), "城": (13, 60.0, 20.0, 60, 40)}
POTION_CAP = 12
DEVICE_KINDS = {"灯火": (15, "暮らしを明るくする"), "護符": (17, "傷を早く治す")}   # 種類: (必要な技術, 効き)
DEVICE_DUR = 40


def new_book() -> dict:
    return {"pros": {}, "works": [], "recipes": [], "landmarks": [], "tames": [], "chronicles": [], "greats": [], "mentors": [], "schools": [],
            "families": {}, "orders": [], "ledger": [], "lessons": {}}


def book(s) -> dict:
    b = s.__dict__.get("book")
    if b is None:
        b = s.book = new_book()
    for k, v in new_book().items():
        b.setdefault(k, v)
    return b


def ensure(s) -> "Crafts":
    c = s.__dict__.get("crafts")
    if c is None:
        c = s.crafts = Crafts(s)
    return c


def run_safely(s) -> None:
    """049 の毎回の処理。ここで例外が出ても世界と配信を止めない（原因は標準エラーに出し、回数を数える）。"""
    import sys
    import traceback
    try:
        ensure(s).step()
        from .renown import ensure as ensure_renown
        ensure_renown(s).step()
    except Exception:                                   # noqa: BLE001 — 配信を止めないための最後の砦。記録して続ける
        n = s.__dict__["crafts_errors"] = s.__dict__.get("crafts_errors", 0) + 1
        if n <= 5 or n % 100 == 0:
            print(f"[crafts] 049 の処理でエラー（{n} 回目・世界は続ける）:\n{traceback.format_exc()}", file=sys.stderr, flush=True)


def allocate_safely(s, st, workers) -> dict:
    """自律就職を実行して、就職した人（人物 ID → 職 ID）を返す。失敗しても集落の職の割り振りは続ける。"""
    import sys
    import traceback
    try:
        got = ensure(s).allocate(st, workers)
        for i, j in got.items():
            s.job[i] = j
            ensure(s).hire(i, j)
        return got
    except Exception:                                   # noqa: BLE001
        print(f"[crafts] 自律就職でエラー:\n{traceback.format_exc()}", file=sys.stderr, flush=True)
        return {}


def pid(s, i) -> str:
    return f"S{s.season}-P{int(i)}"


def title_of(job: str, k: int) -> str:
    return TITLE_FMT.get(job, [f"見習い{job}", job, f"熟練{job}", f"名{job}"])[k]


def job_cap(st) -> int:
    return JOB_CAP_MIN + int(st.get("members", 0)) // 15


def total_cap(st) -> int:
    """8 職の合計の上限: 集落の人口の 8%（最低 2）。農業・狩りなど、暮らしを支える仕事を減らしすぎない。"""
    return max(2, int(0.08 * int(st.get("members", 0))))


def crowded(s, st) -> bool:
    n = int(((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n] & (s.job[: s.n] >= G.J_ALCH) & (s.job[: s.n] <= G.J_MUSIC)).sum())
    return n >= total_cap(st)


class Crafts:
    def __init__(self, sim):
        self.sim = sim
        self.stats = {"potions": 0, "potion_fail": 0, "potion_cures": 0, "metal": 0.0, "devices": 0, "device_broken": 0, "treated": 0, "saved": 0,
                      "untreated": 0, "short": 0, "chronicles": 0, "built": 0, "works": 0, "sold": 0, "tamed": 0, "tame_fail": 0,
                      "tame_released": 0, "guard_blocks": 0, "lessons": 0, "recipes": 0, "landmarks_done": 0}

    # ---------- 記録 ----------
    def pro(self, i: int, job: int | None = None) -> dict:
        s = self.sim
        b = book(s)
        key = pid(s, i)
        r = b["pros"].get(key)
        if r is None:
            j = int(s.job[i]) if job is None else job
            h = int(s.settle.home[i])
            r = b["pros"][key] = {"pid": key, "person": int(i), "name": s.nm(i), "job": PRO_JOBS.get(j, G.JOBS[j]), "season": s.season, "score": 0.0, "acts": 0,
                                  "fail": 0, "k": 0, "title": title_of(PRO_JOBS.get(j, G.JOBS[j]), 0), "works": [], "count": {}, "t0": int(s.t),
                                  "settlement": s.settle.list[h]["name"] if h >= 0 else None, "alive": True, "master": None, "students": []}
        return r

    def credit(self, i: int, pts: float, what: str | None = None, work: str | None = None, fail: bool = False) -> dict:
        """成果を足し、腕の段階が上がれば事件にする。what は成果の種類（数える）。"""
        s = self.sim
        r = self.pro(i)
        r["score"] += pts
        r["acts"] += 1
        r["fail"] += int(fail)
        if what:
            r["count"][what] = r["count"].get(what, 0) + 1
        if work and len(r["works"]) < 30:
            r["works"].append(work)
        k = sum(1 for th in STEP_K[1:] if r["score"] >= th)
        if k > r["k"]:
            r["k"] = k
            r["title"] = title_of(r["job"], k)
            if k >= 2:
                s.event(f"{r['name']}が{r['title']}になった（成果 {r['score']:.0f}）", level=2, person=int(i))
            self._notable_student(i, r)
        return r

    def _notable_student(self, i, r):
        """教え子が熟練になったら、師匠と教師の実績にする。"""
        s = self.sim
        src = r.get("master") or r.get("teacher")
        if r["k"] < 2 or not src:
            return
        m = book(s)["pros"].get(src)
        if m is not None:
            m["count"]["notable_students"] = m["count"].get("notable_students", 0) + 1
            s.event(f"{m['name']}の教え子の{r['name']}が{r['title']}になった", level=2, person=m["person"])

    def _sync_alive(self):
        s = self.sim
        for r in book(s)["pros"].values():
            if r["season"] == s.season and r["alive"] and not s.alive[r["person"]]:
                r["alive"] = False
                r["died_t"] = int(s.t)

    def tech_ok(self, st, job: str) -> tuple[bool, str]:
        req = REQ_TECH.get(job)
        if req is None or has(st, req[0]):
            return True, ""
        return False, f"集落が{req[1]}を知るまで待つ"

    # ---------- 集落の職の割り振り（sim/settle.py から。動かさない職に手を出さず、余っている人だけから）----------
    def allocate(self, st, workers: np.ndarray) -> dict[int, int]:
        """自律就職: 集落に必要で、技術と資材がそろう時だけ少数。普通の職（なし・狩人・採集者）の人だけを選ぶ（農民・大工は減らさない）。"""
        s = self.sim
        n = int(workers.size)
        if n < 8 or s.rng.random() > 0.5:
            return {}
        jobs = s.job[workers]
        allj = s.job[self._members(st)]
        have = {j: int((allj == j).sum()) for j in NEW_JOBS}
        free = workers[np.isin(jobs, (G.J_HUNTER, G.J_GATHER))]           # 割り振りのあとに採集者・狩人になった人だけ
        if free.size == 0:
            return {}
        big = 1 if n >= 80 else 0                                    # 大きな町だけ 2 人目（全体で働き手の 5% 前後に収める）
        want = {
            G.J_ALCH: (1 + big) if has(st, 4) and n >= 20 else 0,
            G.J_ARTIF: 1 if has(st, 16) and n >= 25 else 0,
            G.J_DOCTOR: (1 + big) if has(st, 4) and n >= 20 else 0,
            G.J_HIST: 1 if has(st, 9) and n >= 25 else 0,
            G.J_ARCH: 1 if has(st, 11) and n >= 25 else 0,
            G.J_ARTIST: 1 if n >= 30 and st.get("happy", 0) > 0.5 and st.get("store", 0) > 1.5 * st.get("members", 0) else 0,
            G.J_TAMER: 1 if has(st, 20) and n >= 15 and self._tameable_near(st) else 0,
            G.J_TEACHER: 1 if (has(st, 10) and n >= 20) or (has(st, 9) and n >= 40) else 0,
            G.J_BARD: 1 if n >= 35 and st.get("happy", 0) > 0.45 and len(s.settle.list) >= 3 else 0,      # 1/2: 旅をして歌う（ほかの集落がある時）
            G.J_MUSIC: 1 if n >= 30 and st.get("store", 0) > 1.2 * st.get("members", 0) else 0}          # 1/2: 食べ物に余裕がある町で演奏
        apt = {G.J_ALCH: lambda a: s.ability[a, G.F_RESEARCH] + 2 * s.ranks[a, G.F_RESEARCH],
               G.J_ARTIF: lambda a: s.ability[a, G.F_MAGIC] + 2 * s.ranks[a, G.F_MAGIC] + (s.mana_max[a] >= 8) * 50,
               G.J_DOCTOR: lambda a: s.ability[a, G.F_RESEARCH] + 2 * s.ranks[a, G.F_RESEARCH] + s.ability[a, G.F_EDU],
               G.J_HIST: lambda a: s.ability[a, G.F_RESEARCH] + s.desire[a, 3] * 10 + 2 * s.ranks[a, G.F_RESEARCH],
               G.J_ARCH: lambda a: s.ability[a, G.F_PROD] + 2 * s.ranks[a, G.F_PROD] + s.ability[a, G.F_LEAD],
               G.J_ARTIST: lambda a: s.ability[a, G.F_PROD] + 3 * s.ranks[a, G.F_PROD] + 20 * s.social[a],
               G.J_TAMER: lambda a: s.ability[a, G.F_COMBAT] + 2 * s.ranks[a, G.F_ADAPT] + 20 * s.bravery[a],
               G.J_TEACHER: lambda a: s.ability[a, G.F_EDU] + 3 * s.ranks[a, G.F_EDU],
               G.J_BARD: lambda a: s.ability[a, G.F_EDU] + 2 * s.ranks[a, G.F_EDU] + 25 * s.social[a] + 10 * s.bravery[a],
               G.J_MUSIC: lambda a: s.ability[a, G.F_PROD] + 3 * s.ranks[a, G.F_PROD] + 15 * s.social[a]}
        out: dict[int, int] = {}
        taken = np.zeros(free.size, bool)
        room = total_cap(st) - sum(have.values())
        for j in NEW_JOBS:
            k = min(max(0, want[j] - have[j]), job_cap(st) - have[j], room - len(out))
            if k <= 0:
                continue
            score = np.where(taken, -1e9, apt[j](free).astype(np.float64))
            for x in np.argsort(-score)[:k]:
                if taken[x] or not s.adults(free[x:x + 1])[0] or int(free[x]) in s.legends.heroes and j == G.J_SMITH:
                    continue
                taken[x] = True
                out[int(free[x])] = j
        return out

    def hire(self, i: int, job: int, why: str = "集落の需要") -> None:
        """就職の記録（割り振りでもコマンドでも）。"""
        r = self.pro(i, job)
        r["job"] = PRO_JOBS[job]
        r["title"] = title_of(r["job"], r["k"])
        r.setdefault("why", why)

    # ---------- 10 分ごと ----------
    def step(self):
        s = self.sim
        self._sync_alive()
        idx = np.nonzero(s.alive[: s.n] & (s.job[: s.n] >= G.J_ALCH) & (s.job[: s.n] <= G.J_MUSIC))[0]
        by: dict[int, dict[int, list[int]]] = {}
        for i in idx:
            h = int(s.settle.home[i])
            if h >= 0 and s.settle.list[h]["alive"]:
                by.setdefault(h, {}).setdefault(int(s.job[i]), []).append(int(i))
                self.pro(int(i))
        for st in s.settle.list:
            if not st["alive"]:
                continue
            js = by.get(st["id"], {})
            self._potions(st, js.get(G.J_DOCTOR, []))
            if js.get(G.J_ALCH):
                self._alchemy(st, js[G.J_ALCH])
            if js.get(G.J_ARTIF) or st.get("devices_n"):
                self._artifice(st, js.get(G.J_ARTIF, []))
            if js.get(G.J_DOCTOR):
                self._medicine(st, js[G.J_DOCTOR])
            else:
                st["doctor_mult"] = 1.0
            if js.get(G.J_HIST):
                self._history(st, js[G.J_HIST])
            if js.get(G.J_ARCH) or any(l["settlement"] == st["id"] and l["status"] == "建設中" for l in book(s)["landmarks"]):
                self._architecture(st, js.get(G.J_ARCH, []))
            if js.get(G.J_ARTIST):
                self._art(st, js[G.J_ARTIST])
            if js.get(G.J_TAMER) or st.get("tamed_n"):
                self._taming(st, js.get(G.J_TAMER, []))
            if js.get(G.J_TEACHER):
                self._teaching(st, js[G.J_TEACHER])
            if js.get(G.J_BARD):
                self._bard(st, js[G.J_BARD])
            if js.get(G.J_MUSIC):
                self._music(st, js[G.J_MUSIC])
        self._culture()

    # ---------- 共通の資材 ----------
    def _wood(self, st, amt: float) -> bool:
        if st["wood"] < amt:
            return False
        st["wood"] -= amt
        self.sim.settle.stats["wood_used"] += amt
        return True

    def _members(self, st) -> np.ndarray:
        s = self.sim
        return np.nonzero((s.settle.home[: s.n] == st["id"]) & s.alive[: s.n])[0]

    def _skill(self, i: int) -> int:
        return int(G.level_of(self.sim.exp[i, FIELD[int(self.sim.job[i])]]))

    # ---------- 錬金術師 ----------
    def _alchemy(self, st, ids):
        """薬（ポーション）を調合する。木材 0.4（と、あれば魔力 2）を使う。腕・才能・処方で成功が決まり、失敗は資材が無駄になる。冶金を知れば鉱石から道具の金属も精錬。"""
        s, b = self.sim, book(self.sim)
        for i in ids:
            if s.rng.random() > 0.6:
                continue
            if st.get("potions", 0) >= POTION_CAP:
                break
            if not self._wood(st, 0.4):
                self.stats["short"] += 1
                continue
            lv = self._skill(i)
            mana = float(s.mana[i]) >= 2.0
            if mana:
                s.magic.spend(np.array([i]), 2.0)
            bonus = 0.08 * min(2, sum(1 for r in b["recipes"] if pid(s, i) in r["known_by"]))
            p = float(np.clip(0.42 + 0.02 * lv + 0.05 * (int(s.ranks[i, G.F_RESEARCH]) - 2) + (0.1 if mana else 0.0) + bonus, 0.1, 0.95))
            if s.rng.random() < p:
                st["potions"] = st.get("potions", 0) + 1
                st.setdefault("potion_by", []).append(pid(s, i))
                self.stats["potions"] += 1
                s.gain(np.array([i]), G.F_RESEARCH, 2.0)
                self.credit(i, 1.0, "potions")
                self._maybe_recipe(st, i)
            else:
                self.stats["potion_fail"] += 1
                s.gain(np.array([i]), G.F_RESEARCH, 0.5)
                self.credit(i, 0.2, "failed", fail=True)
            if has(st, 13) and st.get("ore", 0) >= 1 and s.rng.random() < 0.3:          # 金属の精錬: 鉱石 1 → 道具 0.5
                s.magic.use_ore(st, 1.0)
                st["tools"] = st.get("tools", 0.0) + 0.5
                s.economy.stats["tools_made"] += 0.5
                self.stats["metal"] += 0.5
                self.credit(i, 0.5, "metal")
        self._share_recipes(st, ids)

    def _maybe_recipe(self, st, i):
        """希少な処方の発見: 発見者・名前・伝承を残す。1 つの期に世界で 6 つまで。"""
        s, b = self.sim, book(self.sim)
        r = self.pro(i)
        if r["count"].get("potions", 0) < 10 or sum(1 for x in b["recipes"] if x["season"] == s.season) >= 6:
            return
        if s.rng.random() > 0.03 * (1 + int(s.ranks[i, G.F_RESEARCH]) / 3):
            return
        used = {x["name"] for x in b["recipes"]}
        for _ in range(8):
            nm = f"{s.rng.choice(NAME_A)}{s.rng.choice(NAME_B)}の霊薬"
            if nm not in used:
                break
        else:
            return
        rec = {"pid": f"S{s.season}-RC{len(b['recipes'])}", "name": nm, "season": s.season, "year": int(s.t // 360), "discoverer": pid(s, i),
               "discoverer_name": s.nm(i), "settlement": st["name"], "known_by": [pid(s, i)], "spread": [{"pid": pid(s, i), "name": s.nm(i), "t": int(s.t)}]}
        b["recipes"].append(rec)
        self.stats["recipes"] += 1
        s.event(f"錬金術師 {s.nm(i)} が希少な処方「{nm}」を見つけた（{st['name']}）", level=3, person=int(i), settlement=st["id"])

    def _share_recipes(self, st, ids):
        """処方の伝承: 同じ集落の錬金術師へ少しずつ伝わる（本人が生きて教える間）。"""
        s, b = self.sim, book(self.sim)
        for rec in b["recipes"]:
            if rec["season"] != s.season:
                continue
            holders = [p for p in rec["known_by"] if s.alive[int(p.split("-P")[1])]]
            if not holders or s.rng.random() > 0.15:
                continue
            for i in ids:
                if pid(s, i) not in rec["known_by"] and any(int(h.split("-P")[1]) in ids for h in holders):
                    rec["known_by"].append(pid(s, i))
                    rec["spread"].append({"pid": pid(s, i), "name": s.nm(i), "t": int(s.t)})
                    s.event(f"{s.nm(i)} が処方「{rec['name']}」を受け継いだ", level=2, person=int(i))
                    break

    def _potions(self, st, doctors):
        """薬の使い道: 病人に効く（1 回に 2 人まで）。医師がいれば効きが上がる。"""
        s = self.sim
        if st.get("potions", 0) < 1:
            return
        mem = self._members(st)
        sick = mem[s.sick[mem] > 0]
        for j in sick[:2]:
            if st["potions"] < 1:
                break
            st["potions"] -= 1
            by = st["potion_by"].pop(0) if st.get("potion_by") else None
            if s.rng.random() < 0.55 + (0.2 if doctors else 0.0):
                s.sick[j] = 0
                self.stats["potion_cures"] += 1
                if by and by in book(s)["pros"]:
                    book(s)["pros"][by]["count"]["cures"] = book(s)["pros"][by]["count"].get("cures", 0) + 1

    # ---------- 魔道具師 ----------
    def _artifice(self, st, ids):
        """魔力と材料（鉱石、なければ木材）で、生活・防護の道具を作る。道具は耐久があり、使うほど傷み、直せば長持ち、壊れれば記録に残る。武器の付与は付与師（sim/equipment.py）の役割。"""
        s, b = self.sim, book(self.sim)
        for i in ids:
            if s.rng.random() > 0.4 or float(s.mana[i]) < 4.0:
                continue
            kinds = [k for k, (t, _) in DEVICE_KINDS.items() if has(st, t)]
            if not kinds or sum(1 for w in b["works"] if w["cat"] == "device" and w["status"] == "現存" and w["settlement"] == st["name"]) >= 4:
                continue
            if has(st, 13) and st.get("ore", 0) >= 1:
                s.magic.use_ore(st, 1.0)
                mat = "鉱石"
            elif self._wood(st, 0.5):
                mat = "木材"
            else:
                self.stats["short"] += 1
                continue
            s.magic.spend(np.array([i]), 4.0)
            kind = str(s.rng.choice(kinds))
            owner = self._device_owner(st, kind)
            w = self._work("device", kind, i, st, value=1.0 + self._skill(i) * 0.2, lore=f"{mat}と魔力 4 で作られた。{DEVICE_KINDS[kind][1]}",
                           name=f"{s.nm(i)}の{kind}")
            w.update({"dur": float(DEVICE_DUR), "dur_max": float(DEVICE_DUR), "mat": mat, "owner": owner, "needs": "魔力を込めた術者の腕が要る"})
            s.gain(np.array([i]), G.F_MAGIC, 2.0)
            self.stats["devices"] += 1
            self.credit(i, 1.0, "devices", work=w["name"])
        st["devices_n"] = 0
        active = [w for w in b["works"] if w["cat"] == "device" and w["status"] == "現存" and w["settlement"] == st["name"] and w["season"] == s.season]
        for w in active:
            st["devices_n"] += 1
            w["dur"] -= 1.0
            maker = next((i for i in ids if pid(s, i) == w["author_pid"]), None)
            if w["dur"] < 10 and maker is not None and float(s.mana[maker]) >= 3.0:          # 作った術者が直せば長持ち
                s.magic.spend(np.array([maker]), 3.0)
                w["dur"] = min(w["dur_max"], w["dur"] + 20.0)
                w["events"].append({"t": int(s.t), "text": f"{s.nm(maker)} が直した"})
            if w["dur"] <= 0:
                w["status"] = "破損"
                w["events"].append({"t": int(s.t), "text": "壊れた"})
                self.stats["device_broken"] += 1
        lamps = sum(1 for w in active if w["name"].endswith("灯火") and w["status"] == "現存")
        if lamps:
            st["happy"] = min(1.0, st["happy"] + 0.004 * min(lamps, 3))                    # 灯火: 暮らしが少し明るくなる
        charms = [w for w in active if w["name"].endswith("護符") and w["status"] == "現存"]
        if charms:
            mem = self._members(st)
            hurt = mem[s.hp[mem] < 90]
            for j in hurt[: 3 * len(charms)]:
                s.hp[j] = min(100.0, float(s.hp[j]) + 4.0)                               # 護符: 傷の治りが早まる
            if hurt.size:
                for w in charms:
                    w["uses"] = w.get("uses", 0) + 1

    def _device_owner(self, st, kind) -> dict:
        s = self.sim
        if kind == "護符":
            mem = self._members(st)
            cand = mem[(s.job[mem] == G.J_ADVENTURER) | np.isin(mem, list(s.legends.heroes))] if mem.size else mem
            if cand.size:
                j = int(cand[np.argmin(s.hp[cand])])
                return {"kind": "人", "pid": pid(s, j), "name": s.nm(j)}
        return {"kind": "集落", "name": st["name"]}

    # ---------- 医師 ----------
    def _medicine(self, st, ids):
        """診療: 病人・けが人（1 人の医師が 2〜数人）。薬草に木材 0.2（薬があれば薬）。資材がなければ治せない。疫病が広がれば手当てで死亡率を下げる。"""
        s = self.sim
        mem = self._members(st)
        sick = mem[(s.sick[mem] > 0)]
        hurt = mem[(s.sick[mem] == 0) & (s.hp[mem] < 60)]
        st["doctor_mult"] = 0.85 ** min(len(ids), 3) if mem.size and sick.size / mem.size > 0.05 else 1.0
        patients = [int(j) for j in sick] + [int(j) for j in hurt]
        s.rng.shuffle(patients)
        if sick.size / max(1, mem.size) > 0.15 and st.get("epi_t", -10 ** 9) < s.t - 60 * 600:
            st["epi_t"] = s.t
            s.event(f"{st['name']}で病が広がり、医師たちが手当てに当たっている（病人 {sick.size}人）", level=2, settlement=st["id"], person=ids[0])
        used = 0
        for i in ids:
            lv = self._skill(i)
            for _ in range(2 + lv // 5):
                if not patients:
                    break
                j = patients.pop()
                used += 1
                potion = st.get("potions", 0) >= 1 and s.sick[j] > 0
                if potion:
                    st["potions"] -= 1
                    by = st["potion_by"].pop(0) if st.get("potion_by") else None
                    if by and by in book(s)["pros"]:
                        book(s)["pros"][by]["count"]["cures"] = book(s)["pros"][by]["count"].get("cures", 0) + 1
                elif not self._wood(st, 0.2):
                    self.stats["untreated"] += 1
                    self.credit(i, 0.0, "untreated_short", fail=True)          # 資材不足で治療できない
                    continue
                self.stats["treated"] += 1
                frac = float(s.age[j]) / max(1.0, float(s.life[j])) if float(s.life[j]) > 0 else 0.0
                p = 0.3 + 0.02 * lv + (0.1 if has(st, 5) else 0) + (0.1 if has(st, 6) else 0) + (0.25 if potion else 0) - (0.2 if frac > 0.85 else 0)
                if s.sick[j] > 0 and s.rng.random() < min(0.9, max(0.05, p)):
                    s.sick[j] = 0
                    self.stats["saved"] += 1
                    s.gain(np.array([i]), G.F_RESEARCH, 3.0)
                    self.credit(i, 1.0, "saved")
                elif s.sick[j] > 0:
                    self.credit(i, 0.1, "untreatable", fail=True)              # 手を尽くしても治せない病人
                else:
                    s.hp[j] = min(100.0, float(s.hp[j]) + 30.0)
                    self.credit(i, 0.3, "healed")

    # ---------- 歴史家 ----------
    def _history(self, st, ids):
        """実際に起きた事件（重要度 2 以上）のうち、この集落の人が知りうるもの（集落・この集落の人・国・世界的な大事件）を文献にまとめる。架空の事件は書かない。"""
        s, b = self.sim, book(self.sim)
        seen = st.setdefault("hist_t", -1)
        news = []
        for e in reversed(s.events):
            if e["t"] <= seen:
                break
            if e["level"] >= 2 and self._knows(st, e):
                news.append(e)
        st["hist_t"] = int(s.t)
        pend = st.setdefault("hist_pending", [])
        for e in reversed(news):
            pend.append({"eid": e["id"], "t": int(e["t"]), "text": e["text"]})
        del pend[:-40]
        i = ids[0]
        if len(pend) < 16 or s.t - st.get("chron_t", -10 ** 9) < 20 * 600:          # 年代記は 16 件そろい、前から 20 回（約 33 年）あいてから
            return
        st["chron_t"] = s.t
        if not self._wood(st, 0.3):
            self.stats["short"] += 1
            return
        entries = pend[:12]
        del pend[:12]
        y0, y1 = int(entries[0]["t"] // 360), int(entries[-1]["t"] // 360)
        w = self._work("chronicle", "年代記", i, st, value=float(len(entries)) * (1 + 0.1 * self._skill(i)), name=f"{st['name']}の年代記（{y0}年）" if y0 == y1 else f"{st['name']}の年代記（{y0}〜{y1}年）",
                       lore=f"{s.nm(i)}が{st['name']}の人々が知る出来事 {len(entries)} 件を記録した")
        w["entries"] = entries
        w["known_by"] = [st["name"]]
        st["chronicles"] = st.get("chronicles", 0) + 1
        st["research"] = st.get("research", 0.0) + 1.0
        self.stats["chronicles"] += 1
        s.gain(np.array([i]), G.F_RESEARCH, 3.0)
        self.credit(i, 2.0, "chronicles", work=w["name"])
        s.event(f"歴史家 {s.nm(i)} が{w['name']}をまとめた", level=2 if st["chronicles"] % 5 == 1 else 1, person=int(i), settlement=st["id"])   # 最初の 1 冊と、5 冊ごと

    def _knows(self, st, e) -> bool:
        """この集落の人が知りうる事件か（客観の歴史は博物館の events。ここは住民が知る分だけ）。"""
        s = self.sim
        if e["level"] >= 3:
            return True
        if e.get("settlement") == st["id"]:
            return True
        p = e.get("person")
        if p is not None and p < s.n and int(s.settle.home[int(p)]) == st["id"]:
            return True
        n = e.get("nation")
        return n is not None and st.get("nation", -1) == n

    # ---------- 建築家 ----------
    def _architecture(self, st, ids):
        """大きな建物（神殿・図書館・闘技場・城）を、材料・工数・人手つきで建てる。完成すると地図に現れ、大規模なものは世界遺産に認定される。"""
        s, b = self.sim, book(self.sim)
        cur = next((l for l in b["landmarks"] if l["settlement"] == st["id"] and l["status"] == "建設中" and l["season"] == s.season), None)
        mem = self._members(st)
        if cur is None:
            if not ids or len(mem) < 15 or s.rng.random() > 0.35:
                return
            done = {l["kind"] for l in b["landmarks"] if l["settlement"] == st["id"] and l["season"] == s.season}
            opts = [k for k, v in LANDMARKS.items() if k not in done and has(st, v[0]) and len(mem) >= v[4]
                    and (k != "城" or st.get("nation", -1) >= 0) and st["wood"] >= v[1] * 0.3]
            if not opts or len(done) >= 4:
                return
            kind = str(s.rng.choice(opts))
            need = LANDMARKS[kind]
            ang = (len(b["landmarks"]) * 2.4) % 6.283
            x = int(np.clip(st["x"] + round(3 * np.cos(ang)), 0, s.world.w - 1))
            y = int(np.clip(st["y"] + round(3 * np.sin(ang)), 0, s.world.h - 1))
            cur = {"pid": f"S{s.season}-L{len(b['landmarks'])}", "kind": kind, "name": f"{st['name']}の{kind}", "settlement": st["id"], "settlement_name": st["name"],
                   "nation": self._nation_name(st), "season": s.season, "x": x, "y": y, "status": "建設中", "progress": 0.0, "labor": float(need[3]),
                   "wood": 0.0, "ore": 0.0, "start_t": int(s.t), "architect_pid": pid(s, ids[0]), "architect": s.nm(ids[0]), "builders": 0, "stall": 0,
                   "wonder": False, "events": []}
            b["landmarks"].append(cur)
            s.event(f"建築家 {cur['architect']} が{st['name']}で{kind}の建設を始めた", level=2, person=int(ids[0]), settlement=st["id"])
        need = LANDMARKS[cur["kind"]]
        arch = [i for i in ids]
        builders = mem[s.job[mem] == G.J_BUILDER]
        work = sum(1.0 + 0.1 * self._skill(i) for i in arch) + 0.5 * min(6, builders.size)
        if work <= 0:
            return
        step = min(work, cur["labor"] - cur["progress"])
        frac = step / cur["labor"]
        wood, ore = need[1] * frac, need[2] * frac
        if st["wood"] < wood or (ore and st.get("ore", 0) < ore):
            cur["stall"] += 1
            self.stats["short"] += 1
            return
        self._wood(st, wood)
        if ore:
            s.magic.use_ore(st, ore)
        cur.update(progress=cur["progress"] + step, wood=cur["wood"] + wood, ore=cur["ore"] + ore, builders=max(cur["builders"], len(arch) + int(min(6, builders.size))))
        for i in arch:
            self.credit(i, 0.1, "build_steps")
        if cur["progress"] >= cur["labor"] - 1e-9:
            self._complete(st, cur, arch)

    def _nation_name(self, st):
        s = self.sim
        nid = st.get("nation", -1)
        return next((n["name"] for n in s.nations.list if n.get("id") == nid), None) if nid is not None and nid >= 0 else None

    def _complete(self, st, l, arch):
        s = self.sim
        l["status"] = "現存"
        l["done_t"] = int(s.t)
        l["years"] = max(1, int((s.t - l["start_t"]) // 360))
        l["year"] = int(s.t // 360)
        self.stats["landmarks_done"] += 1
        if st.get("nation", -1) >= 0:
            l["nation"] = self._nation_name(st)
        if l["kind"] == "図書館":
            st["library"] = True
            st["research"] = st.get("research", 0.0) + 20.0
        st["happy"] = min(1.0, st["happy"] + {"神殿": 0.03, "図書館": 0.02, "闘技場": 0.04, "城": 0.02}[l["kind"]])
        who = next((i for i in arch if pid(s, i) == l["architect_pid"]), arch[0] if arch else None)
        if who is not None:
            self.credit(who, 8.0, "landmarks", work=l["name"])
            l["architect_pid"], l["architect"] = pid(s, who), s.nm(who)
        big = l["kind"] == "城" or st.get("members", 0) >= 100 or (st.get("nation", -1) >= 0 and st.get("peak", 0) >= 150)   # 特筆すべき規模: 城・大きな町・国の大きな都
        if big:
            l["wonder"] = True
            l["name"] = f"{st['name']}の大{l['kind']}" if l["kind"] != "城" else f"{st['name']}城"
            l["cert_t"] = int(s.t)
            l["events"].append({"t": int(s.t), "text": "世界遺産に認定された"})
            s.event(f"{l['name']}が完成し、世界遺産に認定された（建築家 {l['architect']}・{l['years']}年・木材 {l['wood']:.0f}）", level=3,
                    settlement=st["id"], person=who if who is not None else None)
        else:
            s.event(f"{l['name']}が完成した（建築家 {l['architect']}）", level=2, settlement=st["id"])

    # ---------- 芸術家 ----------
    def _art(self, st, ids):
        """作品（楽曲・文学・彫刻・絵画）を創る。名前・作者・文化・時代・価値・伝承を持つデータ。1 人 1 期 12 点まで。売れれば所有者が変わり、集落の文化と幸福が少し上がる。"""
        s, b = self.sim, book(self.sim)
        for i in ids:
            r = self.pro(i)
            made = r["count"].get("works", 0)
            if made >= ART_CAP or s.rng.random() > 0.15:
                continue
            kinds = [k for k, t in ART_KINDS.items() if t is None or has(st, t)]
            kind = str(s.rng.choice(kinds))
            if kind in ("彫刻", "絵画") and not self._wood(st, 0.3):
                self.stats["short"] += 1
                continue
            lv = self._skill(i)
            val = round((1 + lv * 0.5) * (1 + 0.3 * max(0, int(s.ranks[i, G.F_PROD]) - 2)) * (1 + 0.1 * len(r["works"])), 1)
            recent = next((e for e in reversed(s.events) if e["level"] >= 2 and self._knows(st, e)), None)
            theme = f"「{recent['text'][:28]}」を題材にした" if recent and s.rng.random() < 0.4 else ""
            nm = f"{s.rng.choice(NAME_A)}{s.rng.choice(NAME_B)}の{'歌' if kind == '楽曲' else '書' if kind == '文学' else '像' if kind == '彫刻' else '絵'}"
            w = self._work("art", kind, i, st, value=val, name=nm, lore=f"{theme}{s.nm(i)}の{kind}。{st['name']}で生まれた".replace("。。", "。"))
            w["culture"] = self._nation_name(st) or st["name"]
            w["owner"] = {"kind": "作者", "pid": pid(s, i), "name": s.nm(i)}
            if recent and theme:
                w["event_ref"] = recent["id"]
            self.stats["works"] += 1
            s.gain(np.array([i]), G.F_PROD, 1.5)
            self.credit(i, val * 0.3, "works", work=nm)
            st["culture"] = st.get("culture", 0.0) + val
            if val >= 12:
                s.event(f"芸術家 {s.nm(i)} の{kind}「{nm}」が評判になった（価値 {val}）", level=2, person=int(i), settlement=st["id"])
        self._trade_art(st)

    def _trade_art(self, st):
        """作品の取引: 裕福な人が作者から買う（貨幣は人から人へ移るだけ。総量は変わらない）。"""
        s, b = self.sim, book(self.sim)
        unsold = [w for w in b["works"] if w["cat"] == "art" and w["status"] == "現存" and w["settlement"] == st["name"] and w["season"] == s.season
                  and w["owner"]["kind"] == "作者"]
        if not unsold or s.rng.random() > 0.3:
            return
        mem = self._members(st)
        rich = mem[np.argsort(-s.cash[mem])][:1] if mem.size else mem
        if rich.size == 0:
            return
        w = max(unsold, key=lambda x: x["value"])
        buyer, seller = int(rich[0]), int(w["author_pid"].split("-P")[1])
        price = float(min(w["value"] * 2.0, s.cash[buyer] * 0.5))
        if buyer == seller or price < 1.0 or not s.alive[seller] or s.cur[buyer] != s.cur[seller]:   # 通貨が同じ人どうしだけ（通貨ごとの検算を崩さない）
            return
        s.cash[buyer] -= price
        s.cash[seller] += price
        w["owner"] = {"kind": "人", "pid": pid(s, buyer), "name": s.nm(buyer)}
        w["events"].append({"t": int(s.t), "text": f"{s.nm(buyer)} が{price:.1f}で買った"})
        book(s)["ledger"].append({"t": int(s.t), "season": s.season, "kind": "作品", "ref": w["pid"], "from": pid(s, buyer), "to": pid(s, seller), "amount": round(price, 2)})
        self.stats["sold"] += 1

    def _culture(self):
        s = self.sim
        for st in s.settle.list:
            c = st.get("culture", 0.0)
            if st["alive"] and c > 0:
                st["happy"] = min(1.0, st["happy"] + min(0.006, c * 0.0002))               # 文化の名声: 幸福が少し上がる（上限あり）

    # ---------- 吟遊詩人（1/2）----------
    def _bard(self, st, ids):
        """近くのほかの集落を回って、実際の出来事や英雄の歌を歌う（作品として残る・1 人 1 期 12 曲まで）。聞いた集落の幸福が少し上がり、
        英雄の歌は英雄の名声（崇敬の量）をわずかに広める。事実だけを歌う（作らない）。"""
        s = self.sim
        for i in ids:
            r = self.pro(i)
            if r["count"].get("songs", 0) >= ART_CAP or s.rng.random() > 0.12:
                continue
            near = [x for x in s.settle.list if x["alive"] and x["id"] != st["id"] and abs(x["x"] - st["x"]) + abs(x["y"] - st["y"]) <= 60]
            if not near:
                continue
            to = near[int(s.rng.integers(0, len(near)))]
            heroes = list(s.legends.heroes)                           # 生きている英雄も、亡くなった英雄も歌う
            ev = next((e for e in reversed(s.events) if e["level"] >= 2 and self._knows(st, e) and e.get("type") not in ("出生", "職業")), None)
            hero = int(heroes[int(s.rng.integers(0, len(heroes)))]) if heroes and s.rng.random() < 0.4 else None
            if hero is not None:
                title, lore = f"英雄{s.nm(hero)}の歌", f"英雄 {s.nm(hero)} をたたえる歌。吟遊詩人 {s.nm(i)} が{to['name']}で歌った"
                self.sim.legends.cult[hero] = self.sim.legends.cult.get(hero, 0.0) + 0.5
            elif ev:
                title, lore = f"{s.rng.choice(NAME_A)}{s.rng.choice(NAME_B)}の叙事詩", f"「{ev['text'][:30]}」を歌った叙事詩。吟遊詩人 {s.nm(i)} が{to['name']}で歌った"
            else:
                continue
            val = round(1 + self._skill(i) * 0.5 + 0.5 * max(0, int(s.ranks[i, G.F_EDU]) - 2), 1)
            w = self._work("music", "歌", i, st, value=val, name=title, lore=lore)
            w["owner"] = {"kind": "作者", "pid": pid(s, i), "name": s.nm(i)}
            if ev and hero is None:
                w["event_ref"] = ev["id"]
            to["happy"] = min(1.0, to["happy"] + 0.01)
            self.stats["songs"] = self.stats.get("songs", 0) + 1
            s.gain(np.array([i]), G.F_EDU, 1.5)
            self.credit(i, val * 0.3, "songs", work=title)
            if val >= 4 or hero is not None:
                s.event(f"吟遊詩人 {s.nm(i)} が{to['name']}で「{title}」を歌った", level=2, person=int(i), settlement=to["id"])

    # ---------- 音楽家（1/2）----------
    def _music(self, st, ids):
        """自分の集落で楽曲を作り、演奏会を開く（1 人 1 期 12 曲まで・楽器に木材 0.2）。集落の幸福と文化が上がる。2 人以上なら合奏で少し高く。"""
        s = self.sim
        band = len(ids)
        for i in ids:
            r = self.pro(i)
            if r["count"].get("pieces", 0) >= ART_CAP or s.rng.random() > 0.12:
                continue
            if not self._wood(st, 0.2):
                self.stats["short"] += 1
                continue
            lv = self._skill(i)
            val = round((1.5 + lv * 0.6) * (1 + 0.3 * max(0, int(s.ranks[i, G.F_PROD]) - 2)) * (1.2 if band >= 2 else 1.0), 1)
            nm = f"{s.rng.choice(NAME_A)}{s.rng.choice(NAME_B)}の{s.rng.choice(['調べ', '舞曲', '夜想曲', '祭りの曲', '子守歌'])}"
            w = self._work("music", "楽曲", i, st, value=val, name=nm, lore=f"音楽家 {s.nm(i)} が{st['name']}で作った曲" + ("。仲間と合奏した" if band >= 2 else ""))
            w["owner"] = {"kind": "作者", "pid": pid(s, i), "name": s.nm(i)}
            st["happy"] = min(1.0, st["happy"] + 0.008)
            st["culture"] = st.get("culture", 0.0) + val
            self.stats["pieces"] = self.stats.get("pieces", 0) + 1
            s.gain(np.array([i]), G.F_PROD, 1.5)
            self.credit(i, val * 0.3, "pieces", work=nm)
            if val >= 10:
                s.event(f"音楽家 {s.nm(i)} の「{nm}」が{st['name']}の演奏会で評判になった（価値 {val}）", level=2, person=int(i), settlement=st["id"])

    # ---------- 魔物使い ----------
    def _tameable_near(self, st) -> bool:
        return any(m["alive"] and m["kind"] in TAMEABLE and not m.get("tamed") and not m.get("intelligent")
                   and abs(m["x"] - st["x"]) + abs(m["y"] - st["y"]) <= 15 for m in self.sim.monsters.list)

    def _taming(self, st, ids):
        """調教: 相性・腕・魔物の危険度で成功が決まる。失敗すれば噛まれ、まれに命を落とす。従魔は餌（食料 0.3）を食べ、信頼が増える。餌がなければ信頼が減り、野生へ戻る。"""
        s, b = self.sim, book(self.sim)
        mine = [t for t in b["tames"] if t["season"] == s.season and t["status"] == "従魔" and t["settlement"] == st["name"]]
        for t in mine:                                                     # 維持
            m = s.monsters.list[t["monster"]]
            tamer = int(t["tamer_pid"].split("-P")[1])
            if not m["alive"]:
                t.update(status="死んだ", end_t=int(s.t))
                t["events"].append({"t": int(s.t), "text": "従魔が死んだ"})
                s.event(f"{t['tamer']}の従魔（{t['kind']}）が死んだ", level=2, person=tamer, monster=t["monster"])
                continue
            if not s.alive[tamer] or int(s.job[tamer]) != G.J_TAMER:
                self._release(t, m, "持ち主がいなくなり野生へ戻った")
                continue
            m["x"], m["y"] = int(np.clip(st["x"] + (t["monster"] % 3) - 1, 0, s.world.w - 1)), int(st["y"])
            if st["store"] >= 0.3:
                st["store"] -= 0.3
                s.settle.stats["shared"] += 0.3
                t["trust"] = min(10, t["trust"] + 1)
                t["fed"] += 1
            else:
                t["trust"] -= 1
                if t["trust"] < -3:
                    self._release(t, m, "餌がなく野生へ戻った")
                    continue
            t["work_n"] = t.get("work_n", 0) + 1
            self.credit(tamer, 0.15, "trainings")
        mine = [t for t in mine if t["status"] == "従魔"]
        st["tamed_n"] = len(mine)
        st["guards"] = sum(1 for t in mine if t["kind"] in ("魔狼", "大魔狼") and t["trust"] >= 3)
        st["tame_hyg"] = min(0.15, 0.05 * sum(1 for t in mine if t["kind"] in ("スライム", "ビッグスライム") and t["trust"] >= 2))
        for i in ids:
            r = self.pro(i)
            held = sum(1 for t in mine if t["tamer_pid"] == pid(s, i))
            if held >= (2 if r["k"] >= 2 else 1) or s.rng.random() > 0.4:
                continue
            lv = self._skill(i)
            cand = [m for m in s.monsters.list if m["alive"] and m["kind"] in TAMEABLE and not m.get("tamed") and not m.get("intelligent") and not m.get("special")
                    and abs(m["x"] - st["x"]) + abs(m["y"] - st["y"]) <= 15 and lv >= TAMEABLE[m["kind"]] - 1]
            if not cand:
                continue
            m = min(cand, key=lambda x: x["atk"] + x["def"])
            danger = (m["atk"] + m["def"]) / 10.0
            p = float(np.clip(0.15 + 0.03 * lv + 0.06 * (int(s.ranks[i, G.F_ADAPT]) - 2) + 0.1 * float(s.bravery[i]) - 0.04 * danger, 0.05, 0.85))
            s.gain(np.array([i]), G.F_COMBAT, 1.0)
            if s.rng.random() < p:
                m["tamed"] = pid(s, i)
                t = {"pid": f"S{s.season}-T{len(b['tames'])}", "season": s.season, "monster": int(m["id"]), "kind": m["kind"], "tamer_pid": pid(s, i),
                     "tamer": s.nm(i), "settlement": st["name"], "t": int(s.t), "year": int(s.t // 360), "trust": 1, "fed": 0, "status": "従魔",
                     "job": TAME_JOB[m["kind"]], "events": [{"t": int(s.t), "text": f"{s.nm(i)} が手なずけた（成功率 {p:.0%}）"}]}
                b["tames"].append(t)
                self.stats["tamed"] += 1
                self.credit(i, 3.0, "tamed", work=f"{m['kind']}")
                s.event(f"魔物使い {s.nm(i)} が{m['kind']}を従魔にした（{t['job']}）", level=2, person=int(i), monster=int(m["id"]), settlement=st["id"])
            else:
                self.stats["tame_fail"] += 1
                self.credit(i, 0.3, "tame_fail", fail=True)
                s.hp[i] = max(1.0, float(s.hp[i]) - 0.2 * float(m["atk"]))
                if s.rng.random() < 0.01 * danger and s.hp[i] <= 5.0:
                    s.alive[i] = False
                    s.mark_dead(np.array([i]), 5)
                    s.event(f"魔物使い {s.nm(i)} が{m['kind']}を手なずけようとして命を落とした", level=2, person=int(i))

    def _release(self, t, m, why):
        s = self.sim
        m["tamed"] = None
        t.update(status="解放", end_t=int(s.t))
        t["events"].append({"t": int(s.t), "text": why})
        self.stats["tame_released"] += 1
        s.event(f"{t['tamer']}の従魔（{t['kind']}）は{why}", level=1, monster=t["monster"])

    def guard_blocks(self, st, m) -> bool:
        """従魔の番が襲撃を退ける（信頼のある魔狼 1 頭につき 3 割・最大 6 割）。"""
        s = self.sim
        g = st.get("guards", 0)
        if g <= 0 or s.rng.random() >= min(0.6, 0.3 * g):
            return False
        self.stats["guard_blocks"] += 1
        t = next((x for x in book(s)["tames"] if x["season"] == s.season and x["status"] == "従魔" and x["settlement"] == st["name"] and x["kind"] in ("魔狼", "大魔狼")), None)
        if t:
            t["work_n"] = t.get("work_n", 0) + 1
            t.setdefault("blocks", 0)
            t["blocks"] += 1
            t["events"].append({"t": int(s.t), "text": f"{m['kind']}の襲撃を退けた"})
            s.event(f"{t['tamer']}の従魔（{t['kind']}）が{st['name']}への{m['kind']}の襲撃を退けた", level=2, settlement=st["id"], monster=t["monster"])
            self.credit(int(t["tamer_pid"].split("-P")[1]), 2.0, "guards")
        return True

    # ---------- 教師 ----------
    def _teaching(self, st, ids):
        """授業: 子どもと、伸びしろのある大人に教える。伸びは生徒自身の才能で決まり、技能は与えない。学校・図書館があれば効きが上がる。教え子の成長を記録。"""
        s, b = self.sim, book(self.sim)
        mem = self._members(st)
        ok = mem[(s.hunger[mem] < 60) & ~np.isin(mem, ids)]
        if ok.size == 0:
            return
        kids = ok[~s.adults(ok)]
        grown = ok[s.adults(ok)]
        pool = list(kids) + [j for j in grown[np.argsort(s.exp[grown].sum(axis=1))][:3]]
        for i in ids:
            lv = self._skill(i)
            n = 3 + lv // 4
            field = int(np.argmax(s.ability[i, [G.F_RESEARCH, G.F_PROD, G.F_EDU]]))
            fld = (G.F_RESEARCH, G.F_PROD, G.F_EDU)[field]
            eff = min(2.0, 0.5 + float(s.ability[i, G.F_EDU]) / 40) * (1.5 if st.get("school_built") else 1.0) * (1.2 if st.get("library") else 1.0)
            if not pool:
                break
            picked = [pool.pop(int(s.rng.integers(len(pool)))) for _ in range(min(n, len(pool)))]
            lessons = b["lessons"].setdefault(pid(s, i), {})
            for j in picked:
                j = int(j)
                s.gain(np.array([j]), fld, eff)
                lessons[pid(s, j)] = lessons.get(pid(s, j), 0.0) + eff
                self.stats["lessons"] += 1
                if pid(s, j) not in self.pro(i)["students"]:
                    self.pro(i)["students"].append(pid(s, j))
                if int(s.job[j]) in PRO_JOBS:
                    self.pro(j)["teacher"] = self.pro(j).get("teacher") or pid(s, i)
            s.gain(np.array([i]), G.F_EDU, 1.0 + 0.2 * len(picked))
            self.credit(i, 0.2 * len(picked), "lessons")

    # ---------- 期の終わり ----------
    def season_end(self):
        """期の終わり: 進行中の建築は途絶え、従魔は野生へ、生きている記録を閉じる。現物（作品・建物・道具）は遺跡のルールで残る。"""
        s, b = self.sim, book(self.sim)
        for t in b["tames"]:
            if t["season"] == s.season and t["status"] == "従魔":
                t.update(status="期の終わり", end_t=int(s.t))
        for l in b["landmarks"]:
            if l["season"] != s.season:
                continue
            if l["status"] == "建設中":
                l["status"] = "未完で終わった"
            elif l["status"] == "現存":
                l["status"] = "遺跡に眠る"
                l["events"].append({"t": f"S{s.season}の終わり", "text": "期の終わりに住人が絶え、遺跡になった"})
        for w in b["works"]:
            if w["season"] != s.season or w["status"] != "現存":
                continue
            st = next((x for x in s.settle.list if x["name"] == w["settlement"]), None)
            physical = w["cat"] in ("art", "chronicle", "device") and w["kind"] != "楽曲"
            if physical and st is not None and s.rng.random() < 0.5:
                w["status"] = "遺跡に眠る"
                w["ruin"] = f"S{s.season}-R{st['id']}"
                w["events"].append({"t": f"S{s.season}の終わり", "text": "持ち主が絶え、遺跡に残された"})
            else:
                w["status"] = "失われた" if physical else "伝承だけが残る"
                w["events"].append({"t": f"S{s.season}の終わり", "text": "期の終わりに失われた" if physical else "楽曲は形を残さず、名だけが伝わった"})
        for r in b["pros"].values():
            if r["season"] == s.season and r["alive"] and not s.alive[r["person"]]:
                r["alive"] = False

    def on_relic_found(self, ruin, st):
        """新しい期で遺跡が見つかった時: そこに眠っていた作品・道具・文献を再発見する（一度だけ・二重所有なし）。"""
        s, b = self.sim, book(self.sim)
        for w in b["works"]:
            if w["status"] == "遺跡に眠る" and w.get("ruin") == ruin["id"]:
                w["status"] = "再発見"
                w["found_by"] = {"settlement": st["name"], "season": s.season, "t": int(s.t)}
                w["owner"] = {"kind": "集落", "name": st["name"]}
                w["events"].append({"t": int(s.t), "text": f"第{s.season}期の{st['name']}の人々が遺跡で見つけた"})
                s.event(f"{st['name']}が遺跡で{w['kind']}「{w['name']}」（第{w['season']}期・作者 {w['author']}）を見つけた", level=2, settlement=st["id"])
        for l in b["landmarks"]:
            if l["status"] == "遺跡に眠る" and l["season"] < s.season and (l["x"], l["y"]) and abs(l["x"] - ruin["x"]) + abs(l["y"] - ruin["y"]) <= 8 and not l.get("found"):
                l["found"] = {"settlement": st["name"], "season": s.season, "t": int(s.t)}
                s.event(f"{st['name']}の人々が、第{l['season']}期の{l['name']}の遺構を見つけた" + ("（かつての世界遺産）" if l["wonder"] else ""),
                        level=3 if l["wonder"] else 2, settlement=st["id"])

    # ---------- 作品の共通の入れ物 ----------
    def _work(self, cat, kind, i, st, value, name, lore) -> dict:
        s, b = self.sim, book(self.sim)
        w = {"pid": f"S{s.season}-W{len(b['works'])}", "cat": cat, "kind": kind, "name": name, "author_pid": pid(s, i), "author": s.nm(i), "season": s.season,
             "year": int(s.t // 360), "t": int(s.t), "settlement": st["name"], "culture": self._nation_name(st) or st["name"], "value": round(float(value), 1),
             "lore": lore, "owner": {"kind": "集落", "name": st["name"]}, "status": "現存", "events": []}
        b["works"].append(w)
        return w

    # ---------- 検算・概況 ----------
    def summary(self) -> dict:
        b = book(self.sim)
        return dict(self.stats, pros=len(b["pros"]), works=len(b["works"]), landmarks=len(b["landmarks"]), tames=len(b["tames"]), recipes=len(b["recipes"]))
