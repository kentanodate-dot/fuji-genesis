"""常連の家の特別な仕組み（MUSE_TASK:033 補足・12/28 プロデューサー指示）。バランスには触れない（資源・食料・人口は動かさない）。

- tenten0324 さんの社（すべての期）: その期で最後に生まれた tenten0324 さんの代が住む集落に「社」を建てる。
  集落の住民・家族（配偶者・子）・所属の国が手伝う人数で建設が進み（10 分ごと）、25/50/75/100% で事件を残す。
  完成した後は、建設が始まってから生まれてその集落で育った人が、ときどき社を祀る（事件。実在の人物だけ）
- 咲夜-n2q さん（第3期だけ）: 迷宮の家に住み、狩りとダンジョンで暮らしを立てる → その代の職を「冒険者」にする（その人 1 人だけ・
  ダンジョンへの参加は今までの仕組みのまま）。第4期からは何もしない
- 状態は sim の属性（shrine）に持ち、保存（checkpoint）でそのまま残る。期が替わると作り直す
"""
from __future__ import annotations

from . import growth as G

OWNER = "tenten0324"
DUNGEON_HOME = ("咲夜-n2q", 3)
STEP_S = 600
STAGES = [(0.25, "石段を築いた"), (0.5, "楼門を建てた"), (0.75, "社殿の柱を立てた"), (1.0, "社を完成させた")]
RITE_EVERY_S = 7200


def _latest(s, name: str) -> int | None:
    vn = getattr(s, "viewer_names", {}) or {}
    ids = [int(i) for i, n in vn.items() if n == name]
    return max(ids) if ids else None


def _helpers(s, i: int, home: int) -> tuple[int, int, str | None]:
    """手伝う人数（住民＋家族の生きている人）と、所属の国の名前。"""
    n = s.n
    res = int(((s.settle.home[:n] == home) & s.alive[:n]).sum())
    fam = 0
    sp = int(s.spouse[i]) if s.spouse[i] >= 0 else -1
    if 0 <= sp < n and s.alive[sp]:
        fam += 1
    st = next((x for x in s.settle.list if x["id"] == home), None)
    nat = st.get("nation", -1) if st else -1
    nation = next((x["name"] for x in s.nations.list if x.get("id") == nat), None) if nat is not None and nat >= 0 else None
    return res, fam, nation


def step(s) -> None:
    sh = getattr(s, "shrine", None)
    if sh is None or sh.get("season") != s.season:
        sh = s.shrine = {"season": s.season, "owner": OWNER, "home": None, "start_t": None, "progress": 0.0, "stage": 0,
                         "next_t": 0, "rite_t": 0, "rites": 0, "dungeon_done": False}
    if s.t < sh["next_t"]:
        return
    sh["next_t"] = s.t + STEP_S
    _dungeon_home(s, sh)
    i = _latest(s, OWNER)
    if i is None:
        return
    home = int(s.settle.home[i])
    if sh["home"] is None:
        if home < 0 or not s.alive[i]:
            return                                              # 集落に住むまで待つ
        sh["home"], sh["start_t"] = home, s.t
    st = next((x for x in s.settle.list if x["id"] == sh["home"]), None)
    if st is None or not st.get("alive", True):
        return
    if sh["progress"] < 1.0:
        res, fam, nation = _helpers(s, i, sh["home"])
        sh["progress"] = min(1.0, sh["progress"] + 0.004 * (1 + min(res + fam * 5, 300) / 150))   # 人が多いほど速い（約 10〜20 時間で完成）
        while sh["stage"] < len(STAGES) and sh["progress"] >= STAGES[sh["stage"]][0]:
            pct, what = STAGES[sh["stage"]]
            who = f"{st['name']}の人々" + ("と家族" if fam else "") + (f"、{nation}" if nation else "")
            s.event(f"{who}が「{OWNER}さんの社」の{what}（{int(pct * 100)}%）", level=2, settlement=st["id"], x=st["x"], y=st["y"])
            sh["stage"] += 1
        return
    if s.t - sh["rite_t"] >= RITE_EVERY_S:                       # 完成後: 建設が始まってから生まれて、その集落で育った人が祀る
        n = s.n
        cand = [int(k) for k in range(n) if s.alive[k] and int(s.settle.home[k]) == sh["home"] and s.born_t[k] >= sh["start_t"]]
        if cand:
            from .names import name as pname
            k = cand[(sh["rites"] * 7919) % len(cand)]
            sh["rite_t"], sh["rites"] = s.t, sh["rites"] + 1
            s.event(f"{st['name']}で生まれ育った「{pname(s, k)}」が「{OWNER}さんの社」を祀った", settlement=st["id"], person=k, x=st["x"], y=st["y"])


def _dungeon_home(s, sh) -> None:
    name, season = DUNGEON_HOME
    if s.season != season:
        return
    i = _latest(s, name)
    if i is None or not s.alive[i]:
        return
    if int(s.job[i]) != G.J_ADVENTURER:
        s.job[i] = G.J_ADVENTURER
    if sh.get("dungeon_person") != i:                            # 事件はその代で 1 回だけ
        sh["dungeon_person"] = i
        s.event(f"「{name}」さんは迷宮の家に住み、狩りとダンジョンで暮らしを立てている", person=i, x=int(s.x[i]), y=int(s.y[i]))
