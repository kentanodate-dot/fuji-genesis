"""世界基盤と生活のシミュレーション（描画・音声・LLM なし。高速に回せる）。

- 個体は配列（numpy）でまとめて処理する（個体ごとに LLM を使わない）
- 個体 ID は配列の番号で、一度使った番号は再利用しない（永続 ID）。配列は足りなくなったら倍に広げる（累計出生数に上限なし）
- 富士出生: 現実 1 分に 1 個体（全種族合計）。種族と最初の行き先はランダム（行き先は富士山から歩いて行ける陸地）
  富士出生は種族の成人年齢で生まれる。自然出生は 0 歳。寿命は総年齢
- 子ども（成人前）は働かず・子を作らない。親 ID（母・父）を保存する
- 同じマスで同時に食べる時は、そのマスの在庫の数だけが食べられる（食べられた者だけ空腹が減る）
"""
from __future__ import annotations

from collections import deque

import numpy as np

from .config import FIXED, PARAMS
from . import growth as G
from .species import PROVISIONAL_FUJI_WEIGHTS, SPECIES
from .world import T

NB = np.array([(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)])
YEAR = PARAMS["game_year_s"]
LIFE = np.array([s["life"] for s in SPECIES], np.float32)
ADULT = np.array([s["adult"] for s in SPECIES], np.float32)
NEED = np.array([s["food"] for s in SPECIES], np.float32)
FERT = np.array([s["fert"] for s in SPECIES], np.float32)
FERT_END = np.array([s["fert_end"] for s in SPECIES], np.float32)
INTERVAL = np.array([s["interval"] for s in SPECIES], np.float32)


def box_blur(a: np.ndarray, r: int) -> np.ndarray:
    """半径 r の平均（食べ物の「気配」）。"""
    p = np.pad(a, r, mode="constant")
    c = p.cumsum(0).cumsum(1)
    c = np.pad(c, ((1, 0), (1, 0)))
    k = 2 * r + 1
    return (c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]) / (k * k)


def land_components(walkable: np.ndarray) -> np.ndarray:
    """歩いてつながっている陸地ごとの番号（海で分断された陸には行けない）。"""
    h, w = walkable.shape
    lab = np.full((h, w), -1, np.int32)
    n = 0
    for sy, sx in zip(*np.nonzero(walkable)):
        if lab[sy, sx] >= 0:
            continue
        q = deque([(sy, sx)]); lab[sy, sx] = n
        while q:
            y, x = q.popleft()
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):  # 斜めにも歩けるので 8 方向
                yy, xx = y + dy, x + dx
                if 0 <= yy < h and 0 <= xx < w and walkable[yy, xx] and lab[yy, xx] < 0:
                    lab[yy, xx] = n; q.append((yy, xx))
        n += 1
    return lab


# 欄を広げる・足す時に -1（なし）で埋める人の欄
NEG_FIELDS = ("mother", "father", "fail_x", "fail_y", "cur", "weapon", "armor", "faith", "faith2", "revere", "died_t", "lang2",
              "friend", "rival", "spouse", "variant", "native", "revenge", "lover")
# 事件の種類（記録したモジュール）と、種類ごとの重要度の初期値（1 普通・2 大事・3 歴史的）。明示した level が優先
EVENT_TYPE = {"sim.sim": "人物", "sim.settle": "集落", "sim.nation": "国家", "sim.economy": "経済", "sim.firms": "経済", "sim.logistics": "物流",
              "sim.tech": "技術", "sim.magic": "魔法", "sim.ecology": "生態", "sim.monsters": "魔物", "sim.combat": "戦闘",
              "sim.equipment": "装備", "sim.dungeon": "ダンジョン", "sim.legend": "伝説", "sim.religion": "宗教", "sim.season": "終焉",
              "sim.peoples": "種族", "sim.language": "言語", "sim.ocean": "海", "sim.underground": "地下", "sim.transport": "交通", "sim.shrine": "宗教", "sim.giant_sheep": "魔物", "sim.crafts": "職業", "sim.renown": "偉人", "sim.crisis": "災害"}
EVENT_LEVEL = {"終焉": 3, "伝説": 3, "国家": 2, "宗教": 2, "戦闘": 2, "種族": 2}
DEATH = {0: "生きている", 1: "寿命", 2: "餓死", 3: "病死", 4: "戦死", 5: "魔物", 6: "魔法の事故", 7: "災害", 8: "魔力の枯渇", 9: "海難", 10: "落盤", 11: "殺人", 12: "刑死", 13: "終焉（区切り）"}
VIEWER_FERT_X = 3.0                                 # コメント参加者の夫婦の子のできやすさ（12/20 承認）
VIEWER_EAT_AT = 10                                  # コメント参加者が食べに行く空腹（普通の人は 30）
EXTRA_EVENT_TYPES = {"出生", "コメント", "訃報", "結婚", "出産", "就職", "転職", "昇進", "参戦", "カメラ", "ダンジョン希望", "パーティー", "ダンジョン戦闘", "求婚", "交際", "婚姻制度"}                     # モジュールに結びつかない事件の種類（富士山の出生ごと。DATA_CONTRACT 15）


class Sim:
    FIELDS = {"alive": bool, "x": np.int16, "y": np.int16, "tx": np.int16, "ty": np.int16, "hunger": np.float32,
              "starve": np.int16, "age": np.float32, "life": np.float32, "wait": np.int8, "curiosity": np.float32,
              "bravery": np.float32, "social": np.float32, "talent": np.int8, "species": np.int8,
              "mother": np.int64, "father": np.int64, "born_t": np.int64, "gathered": np.int32, "hunted": np.int32, "fuji": bool,
              "sex": np.int8, "last_birth": np.int64, "fail_x": np.int16, "fail_y": np.int16, "pref": np.float32, "job": np.int8,
              "cash": np.float64, "cur": np.int16, "deposit": np.float64,  # 所持金・持っている通貨（-1 なし）・預金
              "know": np.int64, "mana": np.float32, "mana_max": np.float32, "affinity": np.int8,  # 知っている技術（ビット）・魔力・属性
              "hp": np.float32, "sick": np.int8, "kills": np.int32, "weapon": np.int32, "armor": np.int32,
              "adv_pts": np.int32, "adv_rank": np.int8,  # 冒険者の功績とランク（F〜S）
              "faith": np.int16, "faith2": np.int16,  # 主な信仰・2 つ目の信仰（神の ID、-1 なし）
              "revere": np.int32,  # 崇敬している英雄（人物 ID、-1 なし）
              "died_t": np.int64, "cause": np.int8,  # 亡くなった時刻（-1 生きている）・死因（DEATH の番号）
              "gen": np.int16,  # 混血の世代（純血 0）
              "lang": np.int16, "lang2": np.int16,  # 主な言葉・2 つ目の言葉（-1 なし）
              "aboard": bool,  # 船の上（航海中）
              "ug": np.int32, "ug_lv": np.int8,  # 地下にいる所（坑道の地域の番号 + 1、0 は地上）・階層
              "friend": np.int64, "rival": np.int64, "spouse": np.int64,  # 人間関係（-1 なし）
              "lover": np.int64, "orient": np.int8, "rpref": np.int8, "charm": np.float32, "suitors": np.int16, "rom_init": np.int8,  # 恋愛（040-B: 恋人・恋愛の対象・重視するもの・魅力・求婚された数・割り当て済み）
              "trauma": np.float32, "jealousy": np.float32, "goal_met": bool,
              "crimes": np.int16, "jailed": np.int64, "exiled": bool,  # 罪の数・牢屋を出る時刻（0 なし）・追放された
              "variant": np.int16, "native": np.int32, "gen_local": np.int16,
              "revenge": np.int64}  # 復讐の相手（-1 なし）  # 環境の系統（-1 なし）・生まれた集落・土地での世代
    MATRIX = {"ranks": (len(G.FIELDS), np.int8), "exp": (len(G.FIELDS), np.float32), "ability": (len(G.FIELDS), np.float32),
              "job_exp": (len(G.JOBS), np.float32), "blood": (7, np.float32), "desire": (4, np.float32)}  # 欲望（金銭・支配・名誉・知識）  # 血の割合（基本の 7 種族）

    def __init__(self, seed: int, cap: int = 20000, legacy: dict | None = None):
        """legacy を渡すと、前のシーズンの世界を引き継いだ新しいシーズン（人口 0・原始時代）になる。"""
        from .world import World
        self.seed = seed
        self.season = (legacy["season"] + 1) if legacy else 1
        self.soul_of: dict[int, str] = {}      # 転生した人 → 魂 ID
        self.awakened: set[str] = set()
        self.ruins: list[dict] = []
        self.old_roads: list[dict] = []
        self.past: list[dict] = []
        self.rng = np.random.default_rng(seed + 1)
        self.world = World(seed)
        self.cap = 0
        self.n = 0
        from .peoples import Peoples
        from .language import Language
        self.peoples = Peoples(self)
        self.language = Language(self)
        for f, dt in self.FIELDS.items():
            setattr(self, f, np.zeros(0, dt))
        for f, (k, dt) in self.MATRIX.items():
            setattr(self, f, np.zeros((0, k), dt))
        self._grow(cap)
        self.t = 0
        self.ticks = 0
        self.next_birth = 0
        self.stats = {"fuji_births": 0, "deaths_starve": 0, "deaths_age": 0, "gather": 0, "hunt": 0, "eat_blocked": 0,
                      "food_eaten": 0.0, "grows": 0, "fail_memories": 0, "avoided_by_memory": 0, "crowd_avoid": 0}
        self.events: list[dict] = []
        self.explored = np.zeros_like(self.world.walkable)
        self._scent = None
        self.comp = land_components(self.world.walkable)
        fx, fy = self.world.fuji
        self.fuji_comp = self.comp[fy, fx]
        self.reach = np.argwhere(self.comp == self.fuji_comp)  # 富士山から歩いて行ける陸地（y, x）
        from .settle import Settlements
        self.settle = Settlements(self)
        from .nation import Nations
        self.nations = Nations(self)
        from .economy import Economy
        self.economy = Economy(self)
        from .tech import Tech
        from .magic import Magic
        self.tech = Tech(self)
        self.magic = Magic(self)
        from .ecology import Ecology
        from .monsters import Monsters
        from .combat import Combat
        self.ecology = Ecology(self)
        self.monsters = Monsters(self)
        self.combat = Combat(self)
        from .equipment import Equipment
        self.equipment = Equipment(self)
        from .ocean import Ocean
        self.ocean = Ocean(self)
        from .underground import Underground
        self.underground = Underground(self)
        from .transport import Transport
        self.transport = Transport(self)
        from .info import Info
        self.info = Info(self)
        from .orgs import Orgs
        self.orgs = Orgs(self)
        from .finance import Finance
        self.finance = Finance(self)                       # 金融（借り・ギルドの会計・支部・破産・共通通貨・銀行券）
        from .life import Life
        self.lifeai = Life(self)                           # 生活 AI（self.life は寿命の配列）
        from .marriage import Marriage
        self.marriage = Marriage(self)                     # 婚姻の台帳と国ごとの制度（040-C）
        from .law import Law
        self.law = Law(self)
        from .climate import Climate
        self.climate = Climate(self)
        from .lineage import Lineage
        self.lineage = Lineage(self)
        from .fantasy import Fantasy
        self.fantasy = Fantasy(self)
        from .survivors import Survivors
        self.survivors = Survivors(self)
        self.display_names: dict[int, str] = {}           # 転生した人の表示名（終焉の生存者の名前）
        self.viewer_names: dict[int, str] = {}            # 配信のコメントから生まれた人の名前（人物の番号 → 名前）
        self.viewer_of: dict[str, int] = {}               # コメントした人（鍵で区別）→ 生まれた人物の番号
        self.viewer_req_n = 0                             # 読んだコメントの依頼の行数（再開しても二重に生まれない）
        from .dungeon import Dungeons
        self.dungeons = Dungeons(self)
        from .legend import Legends
        from .religion import Religion
        self.legends = Legends(self)
        self.religion = Religion(self)
        from .season import EndTimes, Inheritance, apply_legacy
        self.endtimes = EndTimes(self)
        self.inheritance = Inheritance(self)
        if legacy:
            if self.season > 1:
                self.rng = np.random.default_rng(seed + 1 + 1000 * self.season)
            apply_legacy(self, legacy)
            self.settle.base_cap, self.settle.base_regen = self.world.food_cap.copy(), self.world.regen.copy()

    def upgrade(self):
        """古い保存を今の形にする: 足りない人の欄・モジュールを既定の値で足す（今ある中身は変えない）。"""
        for f, dt in self.FIELDS.items():
            if not hasattr(self, f):
                setattr(self, f, np.full(self.cap, -1 if f in NEG_FIELDS else 0, dt))
        for f, (k, dt) in self.MATRIX.items():
            if not hasattr(self, f):
                setattr(self, f, np.zeros((self.cap, k), dt))
        from .underground import Underground
        from .transport import Transport
        from .info import Info
        from .orgs import Orgs
        from .life import Life
        from .law import Law
        from .climate import Climate
        from .lineage import Lineage
        from .fantasy import Fantasy
        from .survivors import Survivors
        from .finance import Finance
        from .marriage import Marriage
        if not hasattr(self, "display_names"):
            self.display_names = {}
        if not hasattr(self, "viewer_names"):
            self.viewer_names, self.viewer_of, self.viewer_req_n = {}, {}, 0
        for name, cls in (("underground", Underground), ("transport", Transport), ("info", Info), ("orgs", Orgs),
                          ("lifeai", Life), ("law", Law), ("climate", Climate), ("lineage", Lineage), ("fantasy", Fantasy),
                          ("survivors", Survivors), ("finance", Finance), ("marriage", Marriage)):
            if not hasattr(self, name):
                setattr(self, name, cls(self))
                if name == "lifeai":
                    a = np.nonzero(self.alive[: self.n])[0]
                    for i in a:
                        self.lifeai.desire_only(int(i))          # 生きている人の欲望だけ（関係は無いところから）
        return self

    # ---- 配列 ----
    def _grow(self, new_cap: int):
        """配列を広げる（ID は配列の番号のまま。中身はそのまま移す）。"""
        for f, dt in self.FIELDS.items():
            old = getattr(self, f)
            fill = -1 if f in NEG_FIELDS else 0
            a = np.full(new_cap, fill, dt)
            a[: old.size] = old
            setattr(self, f, a)
        for f, (k, dt) in self.MATRIX.items():
            old = getattr(self, f)
            a = np.zeros((new_cap, max(k, old.shape[1])), dt)
            a[: old.shape[0], : old.shape[1]] = old                        # 古い保存は列が少ないことがある（職業を末尾に足した時の job_exp など・1/1）
            setattr(self, f, a)
        self.cap = new_cap
        if hasattr(self, "settle"):
            self.settle.grow(new_cap)
            self.stats["grows"] += 1

    def new_person(self, x: int, y: int, species: int, age_years: float, mother: int = -1, father: int = -1, ranks=None) -> int:
        if self.n >= self.cap:
            self._grow(self.cap * 2)
        i = self.n
        self.n += 1
        self.alive[i] = True
        self.x[i], self.y[i] = x, y
        self.tx[i], self.ty[i] = x, y
        self.hunger[i] = 20
        self.species[i] = species
        species = self.peoples.set_blood(i, species, mother, father)   # 混血の子は血の割合で種族が決まる
        self.language.born(i, mother)
        self.aboard[i] = False
        self.ug[i] = 0
        self.goal_met[i] = False
        self.crimes[i] = 0; self.jailed[i] = 0; self.exiled[i] = False
        self.variant[i] = -1; self.native[i] = -1; self.gen_local[i] = 0; self.revenge[i] = -1
        lin = getattr(self, "lineage", None)
        if lin is not None and mother >= 0:
            lin.born(i, mother)                            # 環境の系統を受け継ぐ
            same = self.native[mother] >= 0 and self.native[mother] == self.native[i]
            self.gen_local[i] = (self.gen_local[mother] + 1) if same else 1
        self.age[i] = age_years * YEAR
        self.life[i] = max(ADULT[species] + 5, self.rng.normal(LIFE[species], LIFE[species] * 0.15)) * YEAR  # 総年齢での寿命
        self.curiosity[i], self.bravery[i], self.social[i] = self.rng.random(), self.rng.random(), self.rng.random()
        self.friend[i] = self.rival[i] = self.spouse[i] = self.lover[i] = -1
        self.rom_init[i], self.suitors[i] = 0, 0                 # 恋愛の好みは生活 AI が自分の乱数で割り当てる（本体の乱数は変えない）
        lifeai = getattr(self, "lifeai", None)
        if lifeai is not None:
            lifeai.born(i)                                   # 欲望（性格から。生活 AI の乱数は本体と別）
        self.talent[i] = self.rng.integers(0, 6)  # （旧）0 狩り 1 採集 2 農 3 建築 4 研究 5 統率
        self.mother[i], self.father[i] = mother, father
        self.born_t[i] = self.t
        self.sex[i] = self.rng.integers(0, 2)        # 0 女 1 男
        self.last_birth[i] = -10 ** 9
        self.fail_x[i] = self.fail_y[i] = -1
        self.pref[i] = 0.0
        self.job[i] = G.J_NONE
        self.cash[i], self.cur[i], self.deposit[i] = 0.0, -1, 0.0
        self.know[i] = 0
        self.hp[i], self.sick[i], self.kills[i] = 100.0, 0, 0
        self.weapon[i] = self.armor[i] = -1
        self.adv_pts[i], self.adv_rank[i] = 0, 0
        self.faith[i] = self.faith2[i] = -1
        self.revere[i] = -1
        self.died_t[i], self.cause[i] = -1, 0
        if hasattr(self, "magic"):
            self.magic.born(i)
        self.ranks[i] = ranks if ranks is not None else G.draw_ranks(self.rng, 1)[0]
        self.exp[i] = 0; self.ability[i] = 0; self.job_exp[i] = 0
        return i

    def gain(self, ids: np.ndarray, field: int, amount: float):
        """経験値と能力を伸ばす（能力の伸びは才能の倍率で変わる。才能と能力は別）。"""
        if ids.size == 0:
            return
        self.exp[ids, field] += amount
        self.ability[ids, field] += amount * G.RANK_MULT[self.ranks[ids, field]]

    def spawn_fuji(self):
        fx, fy = self.world.fuji
        sp = self.peoples.fuji_species()               # 富士出生の種族（期ごとの重み）
        i = self.new_person(fx, fy, sp, float(ADULT[sp]))  # 富士出生は成人年齢で生まれる
        self.fuji[i] = True
        ty, tx = self.reach[self.rng.integers(0, len(self.reach))]  # 最初の行き先は毎回ランダム（歩いて行ける陸地）
        self.tx[i], self.ty[i] = tx, ty
        self.stats["fuji_births"] += 1
        if self.season > 1:
            self.inheritance.on_fuji_birth(i)          # 転生（富士出生の枠の中だけ）
        if self.stats["fuji_births"] == 1:
            self.event(level=3, text=f"最初の{SPECIES[sp]['name']}が富士山から生まれた", person=i)
        self._birth_event(i, sp)

    def nm(self, i) -> str:
        """画面に出す人物の名前（041: 事件の文で番号の代わりに使う。番号は person= の記録に残す）。"""
        from .names import name
        try:
            return name(self, int(i))
        except (ValueError, TypeError, IndexError):
            return "名前の分からない人"

    def viewer_mask(self, idx: np.ndarray) -> np.ndarray:
        """idx のうちコメント参加者か（参加者だけの決まりに使う）。"""
        vn = getattr(self, "viewer_names", None)
        if not vn:
            return np.zeros(len(idx), bool)
        return np.isin(idx, np.fromiter(vn.keys(), np.int64, len(vn)))

    def spawn_viewer(self, name: str, gen: int = 1, prev: dict | None = None) -> int:
        """配信のコメントをくれた人を富士山から生まれさせる（富士出生の 1 期の数とは別に数える。転生の枠には入れない）。"""
        fx, fy = self.world.fuji
        sp = self.peoples.fuji_species()
        i = self.new_person(fx, fy, sp, float(ADULT[sp]))
        self.fuji[i] = True
        ty, tx = self.reach[self.rng.integers(0, len(self.reach))]
        self.tx[i], self.ty[i] = tx, ty
        self.stats["viewer_births"] = self.stats.get("viewer_births", 0) + 1
        self.viewer_names[int(i)] = name
        self.__dict__.setdefault("viewer_gen", {})[int(i)] = gen
        if gen >= 2 and prev:                           # 生まれ変わり（前の人生は事実だけ: 死因・年齢）
            text = f"「{name}」さん（{SPECIES[sp]['name']}）が生まれ変わって富士山に生まれた（{gen} 代目。前は {prev['age']} 歳で{prev['cause']}）"
        else:
            text = f"「{name}」さん（{SPECIES[sp]['name']}）がコメントから富士山に生まれた"
        self.event(text, level=2, type="出生", person=int(i), birth_no=None, name=name, species=SPECIES[sp]["name"], birth_kind="コメント",
                   name_source="コメント", soul=None, gen=gen, prev_cause=(prev or {}).get("cause"), prev_age=(prev or {}).get("age"))
        return int(i)

    def _birth_event(self, i, sp):
        """富士山の出生ごとの事件（実況用。GPT_DECISION:014-COMMENTARY-BIRTH）。名前は今の規則のまま（ここで付け直さない）。
        命名元: 確定転生は名簿の記録（視聴者・運営・既定）、それ以外は自動。名前の由来は書かない。"""
        from .names import name as person_name
        soul = self.soul_of.get(int(i))
        src = getattr(self, "name_source", {}).get(int(i))
        kind = "確定転生" if src is not None else ("英雄の魂の転生" if soul else "通常")
        nm = person_name(self, i)
        self.event(f"「{nm}」（{SPECIES[sp]['name']}）が富士山から生まれた", level=1, type="出生", person=int(i),
                   birth_no=int(self.stats["fuji_births"]), name=nm, species=SPECIES[sp]["name"], birth_kind=kind,
                   name_source=src or "自動", soul=soul)

    def mark_dead(self, ids, cause: int):
        """亡くなった時刻と死因を記録する（死因の番号は DEATH）。人物の生涯の記録（博物館）に使う。"""
        self.died_t[ids] = self.t
        self.cause[ids] = cause
        self.peoples.on_death(ids, cause)                 # 種族ごとの死の記録（富士出生の重みの評価）

    def event(self, text: str, level: int | None = None, **kw):
        """事件の記録（データ契約）: 永続 ID・種類（記録したモジュール）・重要度・時刻・関係 ID・座標（その時の実際の位置）。
        同じ時刻・同じ文の事件は 1 つにする（重複防止）。文は観測した事実だけ（後から作り足さない）。"""
        import sys
        mod = sys._getframe(1).f_globals.get("__name__", "")
        etype = EVENT_TYPE.get(mod, "その他")
        if self.events and self.events[-1]["t"] == self.t and self.events[-1]["text"] == text:
            return self.events[-1]
        e = {"id": f"S{self.season}-E{len(self.events)}", "t": self.t, "type": etype,
             "level": int(level if level is not None else EVENT_LEVEL.get(etype, 1)), "text": text, **kw}
        xy = self._where(kw)
        if xy is not None:
            e["x"], e["y"] = xy
        self.events.append(e)
        return e

    def _where(self, kw):
        """事件の座標: 関係する物のその時の位置（なければ付けない）。"""
        try:
            if kw.get("settlement") is not None:
                st = self.settle.list[int(kw["settlement"])]
                return int(st["x"]), int(st["y"])
            if kw.get("person") is not None:
                i = int(kw["person"])
                return int(self.x[i]), int(self.y[i])
            if kw.get("monster") is not None:
                m = self.monsters.list[int(kw["monster"])]
                return int(m["x"]), int(m["y"])
            if kw.get("ship") is not None:
                sh = next(x for x in self.ocean.ships if x["id"] == kw["ship"])
                return int(sh["x"]), int(sh["y"])
            if kw.get("battle") is not None:
                b = next(x for x in reversed(self.combat.history) if x["id"] == kw["battle"])
                return int(b["where"][0]), int(b["where"][1])
            if kw.get("nation") is not None:
                c = self.nations.capital(self.nations.list[int(kw["nation"])])
                return (int(c["x"]), int(c["y"])) if c else None
        except (IndexError, KeyError, ValueError, TypeError, StopIteration, AttributeError):
            return None
        return None

    def adults(self, idx: np.ndarray) -> np.ndarray:
        return self.age[idx] >= ADULT[self.species[idx]] * YEAR

    # ---- 1 ティック ----
    def step(self):
        dt = PARAMS["tick_s"]
        season_s = FIXED["season_hours"] * 3600
        while self.next_birth <= self.t and self.t < season_s and self.stats["fuji_births"] < FIXED["fuji_births_per_season"]:
            self.spawn_fuji()
            self.next_birth += FIXED["fuji_birth_interval_s"]
        w = self.world
        self.climate.step()
        w.tick(self.climate.factor)                       # 四季と気候で植物の回復が変わる
        if self._scent is None or self.ticks % 30 == 0:
            self._scent = box_blur(w.food, PARAMS["sight"])
        idx = np.nonzero(self.alive[: self.n])[0]
        if idx.size:
            self._act(idx, dt)
        self.settle.step(self.ticks)
        from .settle import CHECK_TICKS
        self.economy.step(self.ticks, CHECK_TICKS)
        if self.ticks % CHECK_TICKS == 0 and self.ticks:
            self.magic.step()
            self.tech.disease()
            self.tech.nation_spread()
            self.peoples.step()
            self.ocean.step()
            self.underground.step()
            self.transport.step()
            self.info.step()
            self.orgs.step()
            self.finance.step()
            self.marriage.step()
            self.lifeai.step()
            self.law.step()
            self.lineage.step()
            self.fantasy.step()
            if self.ticks % (CHECK_TICKS * 10) == 0:
                self.lifeai.check_goals()
            self.language.step()
            self.ecology.step()
            self.monsters.step()
            self.equipment.step()
            from .crafts import run_safely
            run_safely(self)                                 # 049: 8 職の実機能・偉人・師弟・名家・注文（失敗しても世界と配信は止めない）
            self.dungeons.step()
            self.legends.step()
            self.religion.step()
            self.endtimes.step()
            if self.season > 1:
                self.inheritance.step()
        self.nations.step(self.ticks)
        self.underground.sync()                           # 地下の人の所属の整合（二重生活なし）
        self.ticks += 1
        self.t += dt

    def _eat(self, idx: np.ndarray, x: np.ndarray, y: np.ndarray):
        """同じマスの在庫の数だけ食べられる（順番はランダム）。食べた者だけ空腹が減る。"""
        w = self.world
        want = self.hunger[idx] > np.where(self.viewer_mask(idx), VIEWER_EAT_AT, 30)   # コメント参加者は早めに食べに行く（12/20 承認・行動を見えやすく）
        if not want.any():
            return
        e, ex, ey = idx[want], x[want], y[want]
        cell = ey.astype(np.int64) * w.w + ex
        order = np.lexsort((self.rng.random(e.size), cell))
        e, ex, ey, cell = e[order], ex[order], ey[order], cell[order]
        first = np.r_[True, cell[1:] != cell[:-1]]
        start = np.maximum.accumulate(np.where(first, np.arange(cell.size), 0))
        rank = np.arange(cell.size) - start                        # そのマスで何番目か
        need = NEED[self.species[e]]
        # 同じマスでは在庫を順番に分ける（必要量が違う種族が混ざっても、累計が在庫を超えない人までが食べられる）
        cum = np.cumsum(need)
        base = np.where(first, cum - need, 0.0)
        base = np.maximum.accumulate(base)
        ok = (cum - base) <= w.food[ey, ex] + 1e-6
        self.stats["eat_blocked"] += int((~ok).sum())
        if not ok.any():
            return
        e2, x2, y2, n2 = e[ok], ex[ok], ey[ok], need[ok]
        np.subtract.at(w.food, (y2, x2), n2)
        w.food = np.maximum(w.food, 0)
        self.stats["food_eaten"] += float(n2.sum())
        self.hunger[e2] = np.maximum(0, self.hunger[e2] - PARAMS["eat_amount"])
        terr = w.terrain[y2, x2]
        hunt = ((terr == T["森林"]) | (terr == T["山岳"])) & (self.bravery[e2] > 0.5)
        self.hunted[e2[hunt]] += 1; self.gathered[e2[~hunt]] += 1
        ad = self.adults(e2)  # 子どもは経験を積まない（働かない）
        self.gain(e2[hunt & ad], G.F_COMBAT, 1.0); self.gain(e2[~hunt & ad], G.F_PROD, 1.0)
        wild = (terr == T["森林"]) | (terr == T["山岳"]) | (terr == T["河川"])
        self.pref[e2] = np.clip(self.pref[e2] + np.where(wild, 0.05, -0.05), -1, 1)  # うまくいった場所の種類を覚える
        self.stats["hunt"] += int(hunt.sum()); self.stats["gather"] += int((~hunt).sum())
        del rank

    def _act(self, idx: np.ndarray, dt: int):
        w = self.world
        self.hunger[idx] += PARAMS["hunger_per_tick"] * (self.lineage.hunger_mult(idx) if self.lineage.variants else 1.0)   # 土地に適応した系統
        self.hunger[idx[self.species[idx] == 6]] = 0.0   # 不死族は食べ物で生きない（魔力で生きる: peoples.py）
        self.age[idx] += dt
        everyone = idx
        idx = idx[~self.aboard[idx] & (self.ug[idx] == 0) & (self.jailed[idx] <= self.t)]   # 船の上・地下・牢屋の人は地上の行動（採食・移動）をしない（食事は船の備え・集落の倉）
        x, y = self.x[idx].astype(np.int32), self.y[idx].astype(np.int32)
        self.explored[y, x] = True
        hungry = self.hunger[idx] > 40
        self._occ = np.zeros((w.h, w.w), np.float32)
        np.add.at(self._occ, (y, x), 1)
        self._eat(idx, x, y)
        # 移動（地形コストのぶん待つ）
        self.wait[idx] = np.maximum(0, self.wait[idx] - 1)
        mv = self.wait[idx] == 0
        if mv.any():
            m = idx[mv]
            mx, my = x[mv], y[mv]
            cand_x = np.clip(mx[:, None] + NB[:, 0][None, :], 0, w.w - 1)
            cand_y = np.clip(my[:, None] + NB[:, 1][None, :], 0, w.h - 1)
            ok = w.walkable[cand_y, cand_x]
            scent = self._scent[cand_y, cand_x]
            crowd = self._occ[cand_y, cand_x]  # 人が多いマスは避ける
            dist = np.hypot(cand_x - self.tx[m][:, None], cand_y - self.ty[m][:, None])
            noise = self.rng.random(cand_x.shape) * 0.8
            base = np.where(hungry[mv][:, None], scent * 3 - dist * 0.01, -dist * (0.5 + self.curiosity[m][:, None])) + noise
            base[~ok] = -1e9
            score = base - crowd * 0.4
            best = score.argmax(1)
            # 混雑回避の回数: 混雑を考えなければ別のマスへ行っていた人数
            self.stats["crowd_avoid"] += int((base.argmax(1) != best).sum())
            nx, ny = cand_x[np.arange(m.size), best], cand_y[np.arange(m.size), best]
            self.x[m], self.y[m] = nx, ny
            self.wait[m] = w.cost[ny, nx].astype(np.int8) - 1
            arrived = np.hypot(nx - self.tx[m], ny - self.ty[m]) < 2
            if arrived.any():
                self._new_targets(m[arrived])
        # 子どもは母のそばにいる（親による保護）
        kid = idx[~self.adults(idx)]
        mom = self.mother[kid]
        ok = (mom >= 0)
        ok[ok] &= self.alive[mom[ok]]
        self.tx[kid[ok]], self.ty[kid[ok]] = self.x[mom[ok]], self.y[mom[ok]]
        # 失敗の記憶: ひどく飢えた場所を覚える（次から行き先に選ばない）
        bad = idx[(self.hunger[idx] >= 95) & (self.starve[idx] == 0)]
        if bad.size:
            self.fail_x[bad], self.fail_y[bad] = self.x[bad], self.y[bad]
            self.stats["fail_memories"] += int(bad.size)
        # 死亡（飢え・寿命）: 船の上の人も
        idx = everyone
        full = self.hunger[idx] >= 100
        self.hunger[idx] = np.minimum(self.hunger[idx], 100)
        self.starve[idx] = np.where(full, self.starve[idx] + 1, 0)
        starve = self.starve[idx] >= PARAMS["starve_ticks"]
        old = self.age[idx] >= self.life[idx]
        dead = idx[starve | old]
        if dead.size:
            self.alive[dead] = False
            self.mark_dead(idx[starve], 2)
            self.mark_dead(idx[old & ~starve], 1)
            first_starve = self.stats["deaths_starve"] == 0 and starve.any()
            self.stats["deaths_starve"] += int(starve.sum()); self.stats["deaths_age"] += int((old & ~starve).sum())
            self.endtimes.on_starve(int(starve.sum()))   # 終焉の間の餓死（内訳。deaths_starve にも入っている）
            if first_starve:
                self.event("初めて餓死者が出た", person=int(idx[starve][0]))

    def _new_targets(self, a: np.ndarray):
        """行き先の選び直し: 候補 3 つから、失敗した場所の近くを避け、うまくいった地形を選ぶ（学習の反映）。"""
        w = self.world
        k = 3
        tx = np.clip(self.x[a][:, None] + self.rng.integers(-20, 21, (a.size, k)), 0, w.w - 1)
        ty = np.clip(self.y[a][:, None] + self.rng.integers(-15, 16, (a.size, k)), 0, w.h - 1)
        same = self.comp[ty, tx] == self.comp[self.y[a], self.x[a]][:, None]  # 海の向こうは行き先にしない
        terr = w.terrain[ty, tx]
        wild = ((terr == T["森林"]) | (terr == T["山岳"]) | (terr == T["河川"])).astype(np.float32)
        near_fail = (self.fail_x[a][:, None] >= 0) & (np.abs(tx - self.fail_x[a][:, None]) + np.abs(ty - self.fail_y[a][:, None]) < 12)
        score = self.pref[a][:, None] * (wild * 2 - 1) + self.rng.random((a.size, k)) * 0.5 - near_fail * 5 - (~same) * 100
        self.stats["avoided_by_memory"] += int((near_fail & same).sum())
        b = score.argmax(1)
        r = np.arange(a.size)
        good = same[r, b]
        self.tx[a[good]], self.ty[a[good]] = tx[r, b][good], ty[r, b][good]

    # ---- 集計 ----
    def snapshot(self) -> dict:
        a = self.alive[: self.n]
        ids = np.nonzero(a)[0]
        sp = np.bincount(self.species[ids], minlength=len(SPECIES)) if ids.size else np.zeros(len(SPECIES), int)
        child = int((~self.adults(ids)).sum()) if ids.size else 0
        ages = (self.age[ids] / (LIFE[self.species[ids]] * YEAR)) if ids.size else np.zeros(0)
        age_dist = {"子ども": child, "若年(寿命の0〜40%)": int(((ages < 0.4)).sum() - child), "中年(40〜70%)": int(((ages >= 0.4) & (ages < 0.7)).sum()),
                    "高齢(70%〜)": int((ages >= 0.7).sum())}
        st = self.settle.list
        alive_st = [x for x in st if x["alive"]]
        lv = G.level_of(self.exp[ids]) if ids.size else np.zeros((0, len(G.FIELDS)))
        learn = {"失敗の記憶": self.stats["fail_memories"], "記憶で避けた行き先": self.stats["avoided_by_memory"],
                 "場所の好みの平均": round(float(self.pref[ids].mean()), 3) if ids.size else None,
                 "平均レベル(戦闘・生産・研究・統率)": [round(float(lv[:, f].mean()), 2) if ids.size else None for f in (G.F_COMBAT, G.F_PROD, G.F_RESEARCH, G.F_LEAD)],
                 "最高レベル": int(lv.max()) if lv.size else 0,
                 "職業": {G.JOBS[j]: int((self.job[ids] == j).sum()) for j in range(len(G.JOBS))}}
        sett = {"生存": len(alive_st), "消滅": sum(1 for x in st if not x["alive"]),
                "最大人口": max((x["peak"] for x in st), default=0),
                "衰退中(最大の半分未満)": sum(1 for x in alive_st if np.count_nonzero((self.settle.home[: self.n] == x["id"]) & a) < x["peak"] / 2),
                "倉の合計": round(sum(x["store"] for x in alive_st))}
        return {"t_h": round(self.t / 3600, 2), "year": int(self.t / YEAR), "pop": int(a.sum()), "children": child,
                "age_dist": age_dist, "learning": learn, "settlement_detail": sett,
                "wood_stock": round(float(self.world.wood.sum())),
                "species": {SPECIES[i]["name"]: int(c) for i, c in enumerate(sp)}, **self.stats, **self.settle.stats,
                "food_eaten": round(self.stats["food_eaten"]),
                "living_settlements": sum(1 for s in self.settle.list if s["alive"]),
                "nations": self.nations.summary(), **self.nations.stats,
                "economy": self.economy.summary(), "finance": self.finance.summary(), **{f"fin_{k}": v for k, v in self.finance.stats.items()},
                **self.economy.stats, **self.economy.firms.stats, **self.economy.log.stats,
                "tech": self.tech.summary(), "magic": self.magic.summary(), **self.tech.stats, **self.magic.stats,
                "ecology": self.ecology.summary(), "monsters": self.monsters.summary(), **self.monsters.stats, **self.combat.stats,
                "equipment": self.equipment.summary(), **self.equipment.stats,
                "dungeons": self.dungeons.summary(), **{f"dg_{k}": v for k, v in self.dungeons.stats.items()},
                "legends": self.legends.summary(), **{f"lg_{k}": v for k, v in self.legends.stats.items()},
                "religion": self.religion.summary(), **{f"rl_{k}": v for k, v in self.religion.stats.items()},
                "season": self.season, "endtimes": self.endtimes.summary(), "inheritance": self.inheritance.summary(),
                "deaths_disaster": self.endtimes.stats["deaths_disaster"], "deaths_mana": self.peoples.stats["deaths_mana"],
                "peoples": self.peoples.summary(), "language": self.language.summary(),
                "ocean": self.ocean.summary(), "deaths_sea": self.ocean.stats["drowned"],
                "underground": self.underground.summary(), "deaths_cave": self.underground.stats["deaths_cave"],
                "transport": self.transport.summary(), "info": self.info.summary(), "orgs": self.orgs.summary(), "life": self.lifeai.summary(), "marriage": self.marriage.summary(), "law": self.law.summary(), "climate": self.climate.summary(), "lineage": self.lineage.summary(), "fantasy": self.fantasy.summary(),
                "deaths_murder": self.law.stats["deaths_murder"], "deaths_executed": self.law.stats["deaths_executed"],
                "avg_hunger": round(float(self.hunger[: self.n][a].mean()), 1) if a.any() else None,
                "food": round(float(self.world.food.sum())), "explored": round(float(self.explored.mean()), 3)}
