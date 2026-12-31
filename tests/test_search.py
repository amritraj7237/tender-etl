import json

import pytest

from tender_etl import search
from tender_etl.load import link, load

TITLES = {
    "t1": ("Supply of solar street lights at Una", None),
    "t2": ("C/O Solar Pump-house, Mandi", "Providing 25mm G.I. pipe and street lighting"),
    "t3": ("Annual servicing of CCTV cameras", None),
    "t4": ("Closed-circuit television for bus stand", None),
    "t5": ("Installation of CCTV camera at Shimla", None),
    "t6": ("Street work at Solan", None),
    "t7": ("Repair of A/C units and I.T. equipment", None),
    "t8": ("G.S. pipe and C.I. fittings", None),
}


@pytest.fixture
def tenders(db, fixtures, tmp_path):
    base = json.loads((fixtures / "himachal.jsonl").read_text(encoding="utf-8").splitlines()[5])
    rows = []
    for n, (tender_id, (title, description)) in enumerate(TITLES.items()):
        r = json.loads(json.dumps(base))
        r["ocid"], r["tender"]["id"], r["tender"]["title"], r["tender"]["description"] = tender_id, tender_id, title, description
        r["tender"]["datePublished"], r["tender"]["tenderPeriod"]["endDate"] = "2019-01-01T10:00:00Z", f"2019-02-{n + 1:02}T10:00:00Z"
        rows.append(r)
    path = tmp_path / "x.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    load(db, "himachal", path)
    search.index(db)
    return db


def found(db, text, **options):
    return {r["tender_id"] for r in search.search(db, text, **options)[0]}


@pytest.mark.parametrize("text, expected", [
    ("solar", {"t1", "t2"}),
    ("SOLAR light", {"t1", "t2"}),                    # every word must match, in the title or the description. lights = lighting
    ('"street light"', {"t1", "t2"}),                 # the words side by side
    ('"solar light"', set()),
    ("cctv", {"t3", "t5"}),
    ('cctv OR "closed circuit television"', {"t3", "t4", "t5"}),
    ("cctv OR television camera", {"t3", "t5"}),       # OR joins its two neighbours, camera is still needed
    ("cctv -servicing", {"t5"}),
    ("closed-circuit", {"t4"}),
    ("c/o", {"t2"}),                                  # "care of" and "construction of" are written like this everywhere
    ("25mm pipes", {"t2"}),
    ("g.i. pipe", {"t2"}),                            # not t8. PostgreSQL's own English rules drop the "i"
    ("a/c", {"t7"}),                                  # air conditioner, not c/o
    ("i.t. equipment", {"t7"}),
    ("lights for the street", {"t1", "t2"}),          # small words are ignored
    ("helicopter", set()),
])
def test_words_phrases_or_and_minus(tenders, text, expected):
    assert found(tenders, text) == expected


@pytest.mark.parametrize("text", ["", "  ", "-solar", "of the", '""', "***", "OR"])
def test_a_search_without_a_word_to_look_for_is_an_error(tenders, text):
    with pytest.raises(search.SearchError, match="at least one word"):
        search.search(tenders, text)


@pytest.mark.parametrize("text", ["solar'; DROP TABLE tender; --", 'solar" OR ocid:*', "solar & | ! ( ) <-> :*", "NEAR(solar light)", "title:solar"])
def test_search_text_is_never_run_as_code(tenders, text):
    search.search(tenders, text)
    assert found(tenders, "solar") == {"t1", "t2"}


def test_newest_deadline_first_with_a_limit_and_the_full_count(tenders):
    rows, total = search.search(tenders, "cctv OR solar", limit=3)
    assert [r["tender_id"] for r in rows] == ["t5", "t3", "t2"]
    assert total == 4


def test_only_open_tenders_and_one_state(tenders):
    assert found(tenders, "solar", open_on="2019-02-02") == {"t2"}
    assert found(tenders, "solar", state="Himachal Pradesh") == {"t1", "t2"}
    assert found(tenders, "solar", state="Assam") == set()


def test_a_replaced_notice_is_left_out(db, fixtures):
    load(db, "assam", fixtures / "assam.jsonl")
    link(db)
    search.index(db)
    assert found(db, "mammography") == {"2016_HFWD_1323_7"}   # published four times


def test_the_index_follows_an_amended_title(tenders, fixtures, tmp_path):
    base = json.loads((tmp_path / "x.jsonl").read_text(encoding="utf-8").splitlines()[0])
    base["tender"]["title"], base["date"] = "Supply of wind turbines", "2099-01-01T00:00:00Z"
    (tmp_path / "y.jsonl").write_text(json.dumps(base) + "\n", encoding="utf-8")
    load(tenders, "himachal", tmp_path / "y.jsonl")
    search.index(tenders)
    assert found(tenders, "turbine") == {"t1"}
    assert found(tenders, "solar") == {"t2"}


def test_a_cancelled_live_notice_is_not_open(tenders):
    tenders.execute("UPDATE tender SET source = 'worldbank', stage = 'Cancelled' WHERE ocid = 't5'")
    assert found(tenders, "cctv", open_on="2019-01-15") == {"t3"}
    assert found(tenders, "cctv") == {"t3", "t5"}   # without a day it is a search of the whole archive


def test_the_query_uses_the_text_index_after_a_big_load(tenders):
    """Without fresh statistics both databases read every open tender and only then look at the words."""
    many = [{"id": f"x{n}", "title": f"Road work {n}"} for n in range(5000)]
    tenders.many("INSERT INTO tender (ocid, tender_id, source, buyer_id, title, published_at, closing_at, closing_basis, release_date, content_hash) "
                 "SELECT :id, :id, source, buyer_id, :title, published_at, closing_at, closing_basis, '', '' FROM tender WHERE ocid = 't1'", many)
    # Like the real data: a few notices are replaced by another one, and nearly all are not.
    tenders.many("UPDATE tender SET superseded_by = :new WHERE ocid = :old", [{"old": f"x{n}", "new": f"x{n + 1}"} for n in range(0, 5000, 30)])
    search.index(tenders)
    plan = "\n".join(search.explain(tenders, "solar light"))
    if tenders.postgres:
        assert "Bitmap Index Scan on tender_search" in plan
        waiting = tenders.query("SELECT gin_clean_pending_list('tender_search') AS pages")[0]["pages"]
        assert waiting == 0   # new rows wait in an unsorted list, which every search has to read to the end
    else:
        assert "SCAN tender_search VIRTUAL TABLE INDEX" in plan and "SEARCH t USING INDEX sqlite_autoindex_tender_1 (ocid=?)" in plan
