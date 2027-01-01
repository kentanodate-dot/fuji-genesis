"""ひまりの演出家（MUSE_TASK:010 第 1 段階）: 事件の格付けと、それに合わせた話し方・感情・表情、予告と回収、沈黙の長さ。

- 格付け S: 戦争・建国・完全攻略・英雄の死・大災害・重要度 3 / A: 結婚・出産・コメント参加者の誕生と死・昇進・英雄・参戦
  B: 冒険・発見・仕事・国の出来事 / C: 日常
- 重い場面（死・戦争・大災害）は「真剣」: ふざけず、気持ちを短く。それ以外は「お茶目」: 勝手に解釈して言い切る（人格の核）
- 予告と回収: 戦争（宣戦 → 講和・属国）とダンジョン（隊が入る → 完全攻略）を「気になっていること」として覚え、結果の事件で答え合わせ
  （実際の事件の文だけ。未来は決めつけない。期限を過ぎたら黙って打ち切り）
"""
from __future__ import annotations

import re

S_RX = re.compile(r"宣戦|戦争が始まった|が建国された|完全に攻略された|英雄.*亡くな|滅亡|噴火|大災害|津波|疫病|飢饉|終焉")
A_RX = re.compile(r"英雄と認められた|世界で初めて")
HEAVY_RX = re.compile(r"亡くな|死|戦争|宣戦|攻め|滅亡|噴火|災害|津波|疫病|飢饉|終焉|戦死|全滅")
WAR_RX = re.compile(r"([ァ-ヴー]{1,8}国)が([ァ-ヴー]{1,8}国)に宣戦")
PEACE_RX = re.compile(r"講和|属国|不可侵|停戦")
NATION_RX = re.compile(r"[ァ-ヴー]{1,8}国")
DG_ENTER_RX = re.compile(r"が(.+?)の\d+階に入った")
DG_CLEAR_RX = re.compile(r"(.+?)が.+?に完全に攻略された")
THREAD_TTL = 7200                       # 世界の時刻でこれより古い「気になっていること」は打ち切る（約 20 年）

EMO_FACE = {"喜び": "happy", "悲しみ": "sad", "怒り": "angry", "驚き": "surprised", "不安": "thinking", "期待": "happy"}


def grade(e: dict) -> str:
    t, txt = e.get("type"), e.get("text", "")
    if S_RX.search(txt) or e.get("level", 1) >= 3:
        return "S"
    if A_RX.search(txt) or t in ("結婚", "出産", "訃報", "昇進", "参戦") or (t == "出生" and e.get("name_source") == "コメント"):
        return "A"
    if t in ("国家", "技術", "ダンジョン", "パーティー", "ダンジョン戦闘", "伝説", "宗教", "海", "地下", "就職", "転職", "遺跡調査", "職業希望", "職業", "偉人"):
        return "B"
    return "C"


def mood(e: dict) -> str:
    return "真剣" if HEAVY_RX.search(e.get("text", "")) or e.get("type") == "訃報" else "お茶目"


def emotion(e: dict) -> str:
    txt, t = e.get("text", ""), e.get("type")
    if t == "訃報" or re.search(r"亡くな|戦死|全滅|滅亡", txt):
        return "悲しみ"
    if re.search(r"宣戦|攻め|クーデター", txt):
        return "怒り" if "クーデター" in txt else "不安"
    if re.search(r"噴火|災害|津波|疫病|飢饉|終焉", txt):
        return "驚き"
    if t in ("結婚", "出産") or re.search(r"建国|完全に攻略|英雄と認められた|世界で初めて|生まれ", txt):
        return "喜び"
    if t in ("パーティー", "ダンジョン戦闘", "参戦"):
        return "期待"
    return "驚き" if grade(e) == "S" else "喜び"


def instruction(e: dict) -> str:
    """生成の指示（人格の文に加える 1 行）。"""
    g, m = grade(e), mood(e)
    if m == "真剣":
        return "重い出来事。解釈でふざけず、ひまりの気持ち（" + emotion(e) + "）を短くまっすぐ 1 文で。"
    length = "1〜2 文" if g == "S" else "1 文"
    return f"自分なりに勝手に解釈して言い切って、お茶目に {length}で（気持ち: {emotion(e)}）。"


class Threads:
    """予告と回収: 気になっていること（戦争の行方・ダンジョン攻略の行方）を覚え、結果の事件で答え合わせの一言を返す。"""

    def __init__(self, state: dict | None = None):
        self.open: list[dict] = list((state or {}).get("open", []))
        self.closed_n = int((state or {}).get("closed_n", 0))

    def dump(self) -> dict:
        return {"open": self.open[-20:], "closed_n": self.closed_n}

    def track(self, e: dict) -> str | None:
        """この事件で 気になること を開く／閉じる。プロンプトに足す 1 行（無ければ None）。"""
        txt, t = e.get("text", ""), int(e.get("t", 0))
        self.open = [x for x in self.open if t - x["t"] <= THREAD_TTL]          # 古いものは黙って打ち切る
        m = WAR_RX.search(txt)
        if m:
            key = "|".join(sorted(m.groups()))
            if not any(x["key"] == key for x in self.open):
                self.open.append({"kind": "戦争", "key": key, "t": t, "about": f"{m.group(1)}と{m.group(2)}のけんか"})
                return f"気になること: {m.group(1)}と{m.group(2)}のけんかがどうなるか（結果はまだ分からない。決めつけないで期待か心配を言って）"
            return None
        if PEACE_RX.search(txt):
            names = set(NATION_RX.findall(txt))
            for x in list(self.open):
                if x["kind"] == "戦争" and set(x["key"].split("|")) <= names:
                    self.open.remove(x)
                    self.closed_n += 1
                    return f"答え合わせ: 前に気にしていた「{x['about']}」に結果が出た。ほっとした気持ちを言って"
            return None
        m = DG_ENTER_RX.search(txt)
        if m and e.get("type") == "パーティー":
            key = m.group(1)
            if not any(x["key"] == key for x in self.open):
                self.open.append({"kind": "ダンジョン", "key": key, "t": t, "about": f"{key}の攻略"})
                return f"気になること: {key}をいちばん奥まで行けるか（まだ分からない。期待を言って）"
            return None
        m = DG_CLEAR_RX.search(txt)
        if m:
            for x in list(self.open):
                if x["kind"] == "ダンジョン" and x["key"] == m.group(1):
                    self.open.remove(x)
                    self.closed_n += 1
                    return f"答え合わせ: 前に気にしていた「{x['about']}」が成功した。うれしい気持ちを言って"
        return None


def quiet_after(last_grade: str | None, since_s: float) -> float:
    """静かな時の話題（ambient）を出すまでの秒数。大きな出来事の直後は余韻を残し、何もない時は少し早めに。"""
    if last_grade == "S" and since_s < 180:
        return 100.0
    if last_grade == "A" and since_s < 120:
        return 80.0
    return 60.0
