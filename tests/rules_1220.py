"""テスト用: 12/21 の変更（039 の木を運ぶ・食料のブレーキ、040 の恋愛の段階）の前の規則で世界を作る。
帳簿の検算など「自然にできた会社・通貨・国」を前提にする古いテスト用（新しい機能は tests/test_romance.py などで確かめる）。"""
from contextlib import contextmanager


@contextmanager
def rules_1220():
    import sim.life as LIFE
    import sim.settle as SETTLE
    from sim.config import PARAMS
    saved = (PARAMS.get("fed_exp", 1.0), SETTLE.Settlements._fetch_wood, LIFE.Life._romance, LIFE.Life._assign_romance)
    PARAMS["fed_exp"] = 1.0
    SETTLE.Settlements._fetch_wood = lambda self, st, power: None
    LIFE.Life._assign_romance = lambda self, a: None

    def old_romance(self, i, j, boost, vn):                             # 12/20 の結婚（出会った男女がその場で結婚）
        s = self.sim
        if (s.spouse[i] < 0 and s.spouse[j] < 0 and s.sex[i] != s.sex[j] and self.fertile(i) and self.fertile(j)
                and self.rng.random() < LIFE.MARRY_P * boost * (s.social[i] + s.social[j]) / 2):
            s.marriage.wed(i, j, s.t)
            self.stats["marriages"] += 1
            return True
        return False
    LIFE.Life._romance = old_romance
    try:
        yield
    finally:
        PARAMS["fed_exp"], SETTLE.Settlements._fetch_wood, LIFE.Life._romance, LIFE.Life._assign_romance = saved
