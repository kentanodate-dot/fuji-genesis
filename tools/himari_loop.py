"""ひまり（モック）を動かし続ける（統合試験・管理画面用。ローカルのみ）。
事件を観戦画面のサーバーから読み、15 秒ごとに 1 文話す。命名の依頼は本体へファイル（name_requests.jsonl）で渡す。
--clock-offset で時計をずらし、月跨ぎを起こせる（予算の月の切替の試験）。30 分ごとに模擬のコメント（命名）を 1 つ送る。"""
from __future__ import annotations

import argparse
import json
import re
import time
import unicodedata
import urllib.request
from pathlib import Path

from himari.commentator import BIRTH_EVERY, Himari, aivis_voice, openai_llm
URGENT_POLL_S, URGENT_STEPS = 1.5, 10   # 042: 普段は 15 秒に 1 言。急ぎ（コメント）は 1.5 秒ごとに確かめる


NEWYEAR_KEY = "newyear-2027"                           # 046: 年越しの挨拶（再起動しても 1 回だけ・announce が記録する）
NEWYEAR_AT = 1798729200.0                              # 2027-01-01 00:00 JST（epoch 秒）
NEWYEAR_WINDOW_S = (-20, 180)                          # 0 時の 20 秒前〜3 分後の間だけ（過ぎたら言わない）
NEWYEAR_TEXT = "あけましておめでとう！みんなのおかげで、富士創世記は新しい年を迎えたよ。今年もよろしくね"


def newyear_greeting(now: float) -> tuple[str, str] | None:
    """046: 年越しの瞬間の前後だけ (文, key)。それ以外は None（時刻の比較だけ・負荷なし）。"""
    d = now - NEWYEAR_AT
    return (NEWYEAR_TEXT, NEWYEAR_KEY) if NEWYEAR_WINDOW_S[0] <= d < NEWYEAR_WINDOW_S[1] else None


GREET_RE = re.compile(r"^!(初詣|はつもうで|あけおめ|明けおめ|あけましておめでとう|明けましておめでとう)")   # 048: 節目の挨拶のコマンド（次の節目はここに足す）
GREET_PER_AUTHOR_S, GREET_GAP_S = 600, 6               # 同じ視聴者は 10 分に 1 回・全体では 6 秒に 1 回まで（連投・荒らし対策）


def is_greeting(text: str) -> bool:
    """048: 「！初詣」「！あけおめ」（全角・半角・空白あり）。NFKC で全角を半角にし、空白を除いて見る。"""
    t = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))
    return bool(GREET_RE.match(t))


def greeting_line(name: str, people: list[dict]) -> str:
    """048: 名前を呼んで新年の挨拶。生きているキャラがいれば実データ（歳・種族・職業）で言及、いなければ通常の誕生として迎える。"""
    me = next((p for p in people if p.get("name") == name), None)
    if me and me.get("age") is not None:
        job = f"の{me['job']}" if me.get("job") else ""
        return f"「{name}」さん、あけましておめでとう！{int(me['age'])}歳の{me.get('sp', '')}{job}の{name}も、今年も長生きしてね"
    return f"「{name}」さん、あけましておめでとう！新しい年に、富士山から新しい命が生まれるよ。今年もよろしくね"


class GreetGate:
    """048: 挨拶の頻度制限。同じ視聴者（HMAC の author）は GREET_PER_AUTHOR_S に 1 回、全体は GREET_GAP_S に 1 回。"""

    def __init__(self):
        self.by_author, self.last = {}, 0.0

    def allow(self, author: str, now: float) -> bool:
        if now - self.last < GREET_GAP_S or now - self.by_author.get(author, -1e9) < GREET_PER_AUTHOR_S:
            return False
        self.last, self.by_author[author] = now, now
        return True


AMBIENT_S = 80                                         # 何も話さない時間がこれを超えたら、世界の様子を短く解説（033-4・定型・費用なし）


def _read(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


SUMMARY_SPAN = 600  # 世界の時間で約 10 分


def recent_summary(path: Path, now: float) -> str | None:
    """直近 10 分の出来事のまとめ（実際のイベントの数と、大きな出来事 1 つ）。"""
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 200_000))
            lines = f.read().decode("utf-8", "ignore").splitlines()[1:]
    except OSError:
        return None
    evs = []
    for ln in lines[-400:]:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if now - e.get("t", 0) <= SUMMARY_SPAN:
            evs.append(e)
    if not evs:
        return None
    births = sum(1 for e in evs if e.get("type") == "出生")
    big = [e for e in evs if e.get("level", 0) >= 2 and e.get("type") != "出生"]
    head = f"この10分のまとめ。生まれた人は{births}人" + (f"、大きな出来事は{len(big)}件" if big else "") + "。"
    return head + (f"いちばん新しいのは、{big[-1]['text']}。" if big else "")


def ambient(live: Path, k: int, hist: dict) -> str | None:
    """平穏な時の解説。実際の state・stats・参加者の記録だけから作る（変化が無ければ誇張しない）。話題は順番に回す。"""
    st, stats, parts = _read(live / "state.json"), _read(live / "stats.json") or {}, _read(live / "participants.json") or {}
    if not st:
        return None
    sts = sorted(st.get("settlements") or [], key=lambda x: -x.get("pop", 0))
    nations = stats.get("nations") or []
    alive = [r for r in parts.get("people", []) if r.get("alive")]
    topics = []
    prev = hist.get("pop")
    diff = "" if prev is None else (f"少し前より{st['pop'] - prev:+d}人。" if st["pop"] != prev else "人の数はあまり変わっていないね。")
    topics.append(f"今は創世{int(st['year'])}年。人口は{st['pop']}人、集落は{len(sts)}、国は{len(nations)}つだよ。{diff}")
    if sts:
        top = sts[0]
        topics.append(f"いちばん大きい集落は{top['name']}で、{top['pop']}人が暮らしてるよ。")
    if alive:
        r = alive[k % len(alive)]
        where = r.get("settlement") or "旅の途中"
        job = r.get("job") if r.get("job") and r.get("job") != "なし" else "まだ仕事なし"
        fam = f"{r['spouse']['name']}と結婚していて、" if r.get("spouse") else ""
        topics.append(f"{r['name']}さんは今、{where}にいるよ。{fam}{job}。{r.get('age', 0):.0f}歳。")
    if nations:
        n_ = max(nations, key=lambda x: x.get("pop", 0))
        topics.append(f"{n_['name']}は{n_.get('pop', 0)}人、{n_.get('settlements', 0)}つの集落をまとめる{n_.get('gov', '')}の国だよ。")
    topics.append("コメントすると、あなたの名前の人が富士山から生まれるよ。亡くなっても、また書けば生まれ変われるよ。")
    summ = recent_summary(live / "events.jsonl", st.get("t", 0))
    if summ:
        topics.append(summ)
    hist["pop"] = st["pop"]
    text = topics[k % len(topics)]
    if text == hist.get("last"):
        text = topics[(k + 1) % len(topics)]
    hist["last"] = text
    return text


class CommentTail:
    """043: シーズン別のコメントの記録（tools/comment_log.py が受け取った時に書く）の新しい行。起動の時より前の行は読まない。"""

    def __init__(self, d: Path, live: Path):
        self.d, self.live, self.f, self.pos = d, live, None, 0

    def new(self) -> list[dict]:
        try:
            season = json.loads((self.live / "state.json").read_text(encoding="utf-8")).get("season")
        except (OSError, ValueError):
            return []
        f = self.d / f"season{season}.jsonl"
        if f != self.f:
            self.f, self.pos = f, (f.stat().st_size if f.exists() else 0)
            return []
        if not f.exists() or f.stat().st_size <= self.pos:
            return []
        with open(f, "rb") as fh:
            fh.seek(self.pos)
            data = fh.read()
        self.pos += len(data)
        out = []
        for ln in data.decode("utf-8", "ignore").splitlines():
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass
        return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", required=True)
    ap.add_argument("--port", type=int, default=8830)
    ap.add_argument("--out", required=True)
    ap.add_argument("--clock-offset", type=float, default=0.0)
    ap.add_argument("--real", action="store_true", help="本番: 文章は OpenAI（FG_HIMARI_REAL=1 と鍵が必要）、声は AivisSpeech。模擬のコメントは送らない")
    a = ap.parse_args()
    live = Path(a.live)

    def rosters(season):
        p = live / f"end_roster_S{season}.json"
        return json.loads(p.read_text(encoding="utf-8"))["roster"] if p.exists() else None

    def name_fn(season, soul, name, by):
        rid = f"{season}:{soul}:{name}:{by}"
        with open(live / "name_requests.jsonl", "a", encoding="utf-8") as f:   # 本体が受け取って名簿に反映する（結果は name_results.jsonl）
            f.write(json.dumps({"id": rid, "season": season, "soul": soul, "name": name, "by": by}, ensure_ascii=False) + "\n")
        return True, "本体へ依頼した"

    world = ""
    for _ in range(30):                                # 本体の world.json（世界 ID）を待つ。話した人の永続 ID に使う
        try:
            world = json.loads((live / "world.json").read_text(encoding="utf-8"))["world"]
            break
        except (OSError, ValueError, KeyError):
            time.sleep(2)
    from himari.memory import Memory
    mem = Memory(Path(a.out) / "memory.sqlite", live)   # 長期記憶（MUSE_TASK:011）: 事件台帳と人物カルテ
    from himari.spotlight import Spotlight
    spot = Spotlight(live)
    h = Himari(Path(a.out), rosters_fn=rosters, name_fn=name_fn, clock=lambda: time.time() + a.clock_offset, world=world,
               llm=openai_llm() if a.real else None, voice=aivis_voice if a.real else None, memory=mem,
               birth_every=BIRTH_EVERY if a.real else 1)
    k = 0
    amb_k, amb_hist = 0, {}
    quick_watch = CommentTail(Path(a.out).parent / "comments", live)
    gate = GreetGate()
    while True:
        try:
            r = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{a.port}/api/events?after={h.cursor}", timeout=10).read())
            h.feed(r["events"])
        except OSError:
            pass                                       # 画面のサーバーが止まっていても続ける（再接続）
        try:
            mem.ingest()                               # 記録の続きを取り込む（軽い・失敗しても実況は続ける）
        except Exception as ex:
            print("記憶の取り込みに失敗", type(ex).__name__, flush=True)
        inbox = Path(a.out) / "himari_inbox.jsonl"      # 配信の案内（振り返り・次の枠）
        if inbox.exists():
            for ln in inbox.read_text(encoding="utf-8").splitlines():
                try:
                    m = json.loads(ln)
                    h.announce(m["text"], m["key"])
                except (ValueError, KeyError):
                    pass
        ny = newyear_greeting(time.time())
        if ny and a.real:
            h.announce(*ny)                            # 046: 年越しの挨拶（いちばん先・コメントの返事は後ろの待ち行列でそのまま話す）
        try:
            intro = spot.step()                        # 注目人物（016）: 切り替えた時はひまりが名前を呼んで紹介
            if intro and a.real:
                h.announce(intro, f"spot-{spot.cur.get('id')}-{int(time.time())}")
        except Exception as ex:
            print("注目人物の更新に失敗", type(ex).__name__, flush=True)
        last = _read(Path(a.out) / "commentary.json")
        quiet = time.time() - ((last or {}).get("line") or {}).get("t", 0)
        from himari.director import quiet_after
        wait_s = quiet_after(((last or {}).get("line") or {}).get("grade"), quiet)   # 大きな出来事の後は余韻・何もない時は早め（010 演出家）
        if a.real and not h.queue and quiet >= wait_s:      # 静かな時の解説（本番だけ）
            txt = ambient(live, amb_k, amb_hist)
            amb_k += 1
            if txt:
                h.announce(txt, f"amb-{int(time.time())}")
        h.speak()
        k += 1
        if k % 120 == 0 and not a.real:                               # 30 分ごとに模擬のコメント
            st = json.loads((live / "state.json").read_text(encoding="utf-8")) if (live / "state.json").exists() else {}
            prev = st.get("season", 1) - 1
            if prev >= 1:
                h.comment(f"mock-{k}", f"模擬の視聴者{k % 7}", f"!名前 {prev}-{1 + (k // 120) % 3} ミナト{k // 120}")
        for _ in range(URGENT_STEPS):                  # 042: 15 秒の間も 1.5 秒ごとに事件を見て、コメントで生まれた人・コメントが来たらすぐ話す
            time.sleep(URGENT_POLL_S)
            if a.real:
                for c in quick_watch.new():            # 043: コメントを受け取った直後に、短い一言（前もって作った声）
                    if is_greeting(c.get("text", "")) and c.get("kind") != "除外" and gate.allow(c.get("author", ""), time.time()):
                        try:                           # 048: 「！初詣」「！あけおめ」→ 名前を呼んで新年の挨拶（定型＋実データ・費用なし）
                            people = json.loads((live / "state.json").read_text(encoding="utf-8")).get("people") or []
                        except (OSError, ValueError):
                            people = []
                        h.announce(greeting_line(c.get("name", ""), people), f"greet-{c.get('wall')}-{c.get('author', '')[:8]}")
                        break
                    h.quick(c.get("name", ""), c.get("kind", ""))
            try:
                r = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{a.port}/api/events?after={h.cursor}", timeout=5).read())
                h.feed(r["events"])
            except OSError:
                pass
            if h.urgent():
                break
            ny = newyear_greeting(time.time())
            if ny and a.real and ny[1] not in h.announced:
                h.announce(*ny)
                break


if __name__ == "__main__":
    main()
