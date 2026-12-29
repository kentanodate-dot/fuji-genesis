"""ひまりの長期記憶（MUSE_TASK:011）: 事件台帳と人物カルテ（SQLite）。実際の記録だけを保存し、発話の時に関係する記憶を原則 1 つ返す。

- 事件台帳: events.jsonl から、重要度 2 以上と、戦争・建国・攻略・英雄・参加者の出来事（ID・期・時刻・種類・文・固有名詞）
- 人物カルテ: participants.json（参加者の代・年齢・死因・職業・配偶者・子と子孫・称号・前世）
- 検索はキーワードと ID だけ（ベクトル検索・外部 API は使わない）。記録に無いことは返さない
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

KEEP = re.compile(r"宣戦|講和|建国|完全に攻略|英雄|滅亡|属国|独立|クーデター|噴火|災害|疫病|飢饉|世界で初めて")
NAMES = re.compile(r"[ァ-ヴー]{1,8}国|集落\d+")                      # 国（カタカナの名前＋国）・集落の名前（文の中の固有名詞）
QUOTED = re.compile(r"「(.+?)」")


class Memory:
    def __init__(self, db: Path, live: Path):
        self.live = Path(live)
        self.db = sqlite3.connect(str(db))
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, season INT, t INT, type TEXT, level INT, text TEXT, names TEXT, person TEXT);
            CREATE INDEX IF NOT EXISTS ev_t ON events(season, t);
            CREATE TABLE IF NOT EXISTS people (id TEXT PRIMARY KEY, name TEXT, gen INT, alive INT, card TEXT, prev TEXT, updated INT);
            CREATE INDEX IF NOT EXISTS people_name ON people(name);
            CREATE TABLE IF NOT EXISTS experience (concept TEXT PRIMARY KEY, n INT, last_wall REAL, last_text TEXT);
            CREATE TABLE IF NOT EXISTS taught (concept TEXT, text TEXT, who TEXT, wall REAL);
        """)

    # ---------- 取り込み ----------
    def _meta(self, k, default=None):
        r = self.db.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return r[0] if r else default

    def _set(self, k, v):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (k, str(v)))

    @staticmethod
    def keep(e: dict) -> bool:
        txt = e.get("text", "")
        return (e.get("level", 1) >= 2 or bool(KEEP.search(txt)) or e.get("type") in ("訃報", "結婚", "出産", "参戦")
                or (e.get("type") == "出生" and e.get("name_source") == "コメント"))

    def ingest(self) -> int:
        """events.jsonl の続きと participants.json を取り込む（何件足したかを返す）。"""
        n = 0
        p = self.live / "events.jsonl"
        if p.exists():
            pos = int(self._meta("events_pos", 0))
            size = p.stat().st_size
            if size < pos:
                pos = 0
            with open(p, "rb") as f:
                f.seek(pos)
                chunk = f.read()
            cut = chunk.rfind(b"\n") + 1
            for ln in chunk[:cut].decode("utf-8", "replace").splitlines():
                try:
                    e = json.loads(ln)
                except ValueError:
                    continue
                if not self.keep(e):
                    continue
                names = sorted(set(NAMES.findall(e.get("text", ""))) | set(QUOTED.findall(e.get("text", ""))))
                person = e.get("person")
                self.db.execute("INSERT OR IGNORE INTO events VALUES (?,?,?,?,?,?,?,?)",
                                (e.get("id"), e.get("season", 0), int(e.get("t", 0)), e.get("type"), int(e.get("level", 1)), e.get("text", ""),
                                 "|" + "|".join(names) + "|", f"S{e.get('season', 0)}-P{person}" if person is not None and not str(person).startswith("S") else person))
                n += 1
            self._set("events_pos", pos + cut)
        pp = self.live / "participants.json"
        if pp.exists() and str(pp.stat().st_mtime) != self._meta("people_mtime"):
            try:
                d = json.loads(pp.read_text(encoding="utf-8"))
            except ValueError:
                d = {"people": []}
            for r in d.get("people", []):
                self.db.execute("INSERT OR REPLACE INTO people VALUES (?,?,?,?,?,?,?)",
                                (r["id"], r["name"], r.get("gen", 1), int(bool(r.get("alive"))), json.dumps(self._card(r), ensure_ascii=False),
                                 r.get("prev"), int(d.get("t", 0))))
                n += 1
            self._set("people_mtime", pp.stat().st_mtime)
        self.db.commit()
        return n

    @staticmethod
    def _card(r: dict) -> dict:
        lin = r.get("lineage") or {}
        return {"name": r["name"], "gen": r.get("gen", 1), "alive": r.get("alive"), "species": r.get("species"), "age": r.get("age"),
                "cause": r.get("cause"), "job": r.get("job"), "settlement": r.get("settlement"), "nation": r.get("nation"),
                "spouse": (r.get("spouse") or {}).get("name"), "children": len(r.get("children") or []), "descendants": lin.get("descendants", 0),
                "titles": r.get("titles") or [], "kills": r.get("kills", 0), "hero": r.get("hero", False)}

    # ---------- 思い出す ----------
    def person_card(self, name: str) -> dict | None:
        r = self.db.execute("SELECT card, prev FROM people WHERE name=? ORDER BY alive DESC, gen DESC LIMIT 1", (name,)).fetchone()
        if not r:
            return None
        c = json.loads(r[0])
        if r[1]:
            p = self.db.execute("SELECT card FROM people WHERE id=?", (r[1],)).fetchone()
            c["prev_life"] = json.loads(p[0]) if p else None
        return c

    def world_facts(self) -> str | None:
        """今の世界の実データの 1 行（043）: 期・人口・国の数と名前・集落の数。旧〇〇国は前の期の国で、今はない。"""
        try:
            stats = json.loads((self.live / "stats.json").read_text(encoding="utf-8"))
            state = json.loads((self.live / "state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        nats = [n.get("name") for n in stats.get("nations") or [] if n.get("name")]
        sts = [s for s in state.get("settlements") or []]
        return (f"今の世界の実データ: 第{state.get('season')}期・人口 {state.get('pop', 0)} 人・国は {len(nats)} つ" + (f"（{'・'.join(nats[:6])}）" if nats else "")
                + f"・集落 {len(sts)}。地図の「旧〇〇国」は前の期の国の遺跡で、今の国ではない")

    def place_facts(self, text: str, limit: int = 3) -> str | None:
        """コメントに出てきた国・集落の今の実データ（stats.json の国・state.json の集落）。質問への返事の材料（12/28）。"""
        try:
            stats = json.loads((self.live / "stats.json").read_text(encoding="utf-8"))
            state = json.loads((self.live / "state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        nat_name = {n.get("id"): n.get("name") for n in stats.get("nations") or []}
        people = {p.get("id"): p.get("name") for p in state.get("people") or []}
        out = []
        for n in stats.get("nations") or []:
            nm = n.get("name") or ""
            if nm and nm in text:
                m = n.get("marriage") or {}
                ld = people.get(n.get("leader"))
                out.append(f"{nm}: 人口 {n.get('pop', 0)} 人・集落 {n.get('settlements', 0)}・政治は{n.get('gov') or '不明'}"
                           + (f"・指導者は{ld}" if ld else "") + (f"・結婚の制度は{m['kind']}（配偶者は {m.get('max')} 人まで）" if m.get("kind") else ""))
        for st in sorted(state.get("settlements") or [], key=lambda x: -len(x.get("name", ""))):
            nm = st.get("name") or ""
            if nm and re.search(re.escape(nm) + r"(?!\d)", text):
                out.append(f"{nm}: 人口 {st.get('pop', 0)} 人" + (f"・{nat_name.get(st.get('nation'))}の集落" if nat_name.get(st.get("nation")) else "・どの国にも入っていない")
                           + ("・港がある" if st.get("port") else "") + ("・地下の集落" if st.get("ug") else ""))
        return "今の世界の事実: " + " ／ ".join(out[:limit]) if out else None

    def recall(self, e: dict) -> str | None:
        """この事件に関係する記憶を 1 つだけ、事実の文で返す（無ければ None）。"""
        txt, eid, t = e.get("text", ""), e.get("id"), int(e.get("t", 0))
        season = e.get("season", 0)
        for name in QUOTED.findall(txt):                         # 参加者の出来事 → その人のカルテ（転生なら前世）
            c = self.person_card(name)
            if c:
                pl = c.get("prev_life")
                if pl and not pl.get("alive"):
                    return (f"記憶: 「{name}」さんの前世（{pl['gen']}代目）は{pl.get('job') or '仕事なし'}で、"
                            f"{int(pl.get('age') or 0)}歳で亡くなった（{pl.get('cause') or '理由は不明'}）。子ども{pl['children']}人。")
                parts = [f"{c['gen']}代目", f"{int(c.get('age') or 0)}歳", c.get("job") or "仕事なし"]
                if c.get("spouse"):
                    parts.append(f"{c['spouse']}と結婚")
                if c.get("children"):
                    parts.append(f"子ども{c['children']}人")
                if c.get("descendants", 0) > c.get("children", 0):
                    parts.append(f"子孫{c['descendants']}人")
                return f"記憶: 「{name}」さんは" + "・".join(parts) + "。"
        names = sorted(set(NAMES.findall(txt)))
        if len(names) >= 2 and re.search(r"宣戦|講和|属国|不可侵|攻め", txt):  # 戦争 → 同じ 2 国の過去の事件
            a, b = names[0], names[1]
            r = self.db.execute("SELECT text FROM events WHERE season=? AND t<? AND id!=? AND names LIKE ? AND names LIKE ? ORDER BY t DESC LIMIT 1",
                                (season, t, eid, f"%|{a}|%", f"%|{b}|%")).fetchone()
            if r:
                return f"記憶: 以前、{r[0]}。"
        for nm in names:                                         # 同じ国・集落の直前の重要な事件
            r = self.db.execute("SELECT text FROM events WHERE season=? AND t<? AND id!=? AND level>=2 AND names LIKE ? ORDER BY t DESC LIMIT 1",
                                (season, t, eid, f"%|{nm}|%")).fetchone()
            if r:
                return f"記憶: {nm}では前に、{r[0]}。"
        return None

    # ---------- ひまり自身の経験（主観・010 脳）: 客観の台帳とは別。実際に話した事件だけで育つ ----------
    CONCEPTS = [("戦争", r"宣戦|戦争|攻め"), ("仲直り", r"講和|不可侵|停戦"), ("建国", r"建国"), ("結婚", r"結婚"), ("赤ちゃん", r"子ども.*生まれ|出産"),
                ("お別れ", r"亡くな|戦死"), ("生まれ変わり", r"生まれ変わ|転生"), ("ダンジョン", r"ダンジョン|迷宮|塔"), ("英雄", r"英雄"),
                ("発明", r"発明|世界で初めて"), ("神さま", r"神|信仰|教団"), ("王さま", r"指導者|王|クーデター"), ("災害", r"噴火|災害|疫病|飢饉|津波"),
                ("畑", r"農業|畑|農民|輪作|種"), ("税金", r"税"), ("騎士", r"騎士|兵士|兵が|忠義"), ("村と町", r"村になった|町になった|街になった"),
                ("選挙", r"選挙|選ばれた|合議|立候補|知事")]
    STAGES = [(0, "未経験"), (1, "知った"), (3, "経験を重ねた"), (6, "説明できる")]
    SPACING_S = 600                                          # 同じ概念は 10 分あけて見た時だけ経験が増える（経過時間だけでは育たない）

    def concept_of(self, text: str) -> str | None:
        return next((c for c, rx in self.CONCEPTS if re.search(rx, text or "")), None)

    def experience(self, concept: str) -> tuple[int, str, str | None]:
        r = self.db.execute("SELECT n, last_text FROM experience WHERE concept=?", (concept,)).fetchone()
        n = r[0] if r else 0
        stage = [name for lim, name in self.STAGES if n >= lim][-1]
        return n, stage, (r[1] if r else None)

    def observe(self, text: str, wall: float) -> None:
        """ひまりが実際に話した事件を経験として数える（同じ概念は 10 分あけて）。"""
        c = self.concept_of(text)
        if not c:
            return
        r = self.db.execute("SELECT n, last_wall FROM experience WHERE concept=?", (c,)).fetchone()
        if r and wall - r[1] < self.SPACING_S:
            return
        self.db.execute("INSERT OR REPLACE INTO experience VALUES (?,?,?,?)", (c, (r[0] if r else 0) + 1, wall, text[:60]))
        self.db.commit()

    def teach(self, concept: str, text: str, who: str, wall: float) -> None:
        """視聴者（先生）に教わったこと。確かめていない教えとして別に保存（事実の台帳は変えない）。1 概念 5 件まで。"""
        self.db.execute("INSERT INTO taught VALUES (?,?,?,?)", (concept, text[:80], who[:20], wall))
        self.db.execute("DELETE FROM taught WHERE concept=? AND rowid NOT IN (SELECT rowid FROM taught WHERE concept=? ORDER BY wall DESC LIMIT 8)",
                        (concept, concept))
        self.db.commit()

    def taught_hint(self, text: str) -> str | None:
        c = self.concept_of(text)
        if not c:
            return None
        r = self.db.execute("SELECT text, who FROM taught WHERE concept=? ORDER BY RANDOM() LIMIT 1", (c,)).fetchone()   # 教わったことのどれか 1 つ
        if not r:
            return None
        who = r[1] if r[1].endswith("さん") else r[1] + "さん"
        return f"先生（{who}）に教わったこと（確かめてはいない）: 「{r[0]}」"

    def experience_hint(self, text: str) -> tuple[str | None, int]:
        """プロンプトに足す 1 行（経験の段階）と、その概念を見た回数。"""
        c = self.concept_of(text)
        if not c:
            return None, -1
        n, stage, last = self.experience(c)
        if n == 0:
            return f"ひまりの経験: 「{c}」を見るのは初めて。何なのか自分なりに解釈して言い切って（「前にも」とは言わない）", 0
        if stage in ("知った", "経験を重ねた"):
            return f"ひまりの経験: 「{c}」は前にも見た（前に見たもの: {last}）。少し分かってきた気持ちで", n
        return f"ひまりの経験: 「{c}」はよく知っている（前に見たもの: {last}）。分かっていることとして自然に", n

    def stats(self) -> dict:
        return {"events": self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0],
                "people": self.db.execute("SELECT COUNT(*) FROM people").fetchone()[0]}
