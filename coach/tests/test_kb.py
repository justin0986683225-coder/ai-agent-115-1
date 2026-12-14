import kb
import kb_eval

DOCS = [
    {"doc": "a", "page": 1, "text": "本基金每一申購基數為五十萬個受益權單位，申購應以實物方式為之。"},
    {"doc": "a", "page": 2, "text": "經理費按每日基金淨資產價值依年率百分之零點一五計算。"},
    {"doc": "a", "page": 3, "text": "基金保管費依年率百分之零點零三五計算，每日計算並逐日累計。"},
]


def test_bigrams_keep_numbers():
    g = kb.bigrams("年率0.15%的經理費")
    assert "0.15%" in g and "經理" in g


def test_chunks_overlap():
    cs = kb.chunks("一" * 500, size=220, overlap=60)
    assert len(cs[0]) == 220 and len(cs) == 3


def test_search_finds_right_page():
    assert kb.search("申購基數是多少", 1, DOCS)[0]["page"] == 1
    assert kb.search("經理費多少", 1, DOCS)[0]["page"] == 2
    assert kb.search("保管費", 1, DOCS)[0]["page"] == 3


def test_search_no_match():
    assert kb.search("比特幣", 3, DOCS) == []


def test_eval_scoring():
    qs = [{"q": "申購基數", "must": ["五十萬"]}, {"q": "保管費", "must": ["零點零三五"]}, {"q": "比特幣", "must": ["幣"]}]
    r = kb_eval.evaluate(qs, DOCS)
    assert r["hit_at_1"] == round(2 / 3 * 100, 1) and r["misses"] == ["比特幣"]
