"""Made-up awards, so every number below can be checked by hand."""
import json
import re

import pytest

from tender_etl import queries
from tender_etl.cli import cmd_bidders, parser
from tender_etl.load import load


@pytest.fixture
def awards(db, fixtures, tmp_path):
    """Load tenders written as (department, estimate, bidders, [(supplier, amount), ...])."""
    base = json.loads((fixtures / "himachal.jsonl").read_text(encoding="utf-8").splitlines()[5])

    def go(*tenders):
        rows = []
        for n, (department, estimate, bidders, won) in enumerate(tenders):
            r = json.loads(json.dumps(base))
            r["ocid"], r["tender"]["id"], r["tender"]["title"] = f"o{n:03}", f"t{n:03}", f"Work {n}"
            r["buyer"]["name"] = department
            r["tender"]["value"], r["tender"]["numberOfTenderers"] = {"amount": estimate}, bidders
            r["awards"] = [{"value": {"amount": amount}, "suppliers": [{"name": name}]} for name, amount in won]
            rows.append(r)
        path = tmp_path / "awards.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        load(db, "himachal", path)
        return db
    return go


def won(name, amount=100_000, department="Roads", estimate=100_000, bidders=3):
    return department, estimate, bidders, [(name, amount)]


def test_a_department_counts_tenders_not_award_lines(awards):
    db = awards(won("Asha Works"), won("ASHA WORKS"), won("Bela Traders"),
                ("Roads", 100_000, 3, [("Asha Works", 60_000), ("Chitra Agency", 40_000)]),   # one tender split in two
                won("Govt. Contractor"),                                                         # a filler, not a supplier
                won("Asha Works", department="Water"))
    roads, water = queries.departments(db, min_tenders=1)
    assert (roads["department"], roads["tenders"], roads["suppliers"]) == ("Roads", 4, 3)
    assert (roads["repeat_winners"], roads["repeat_share"]) == (1, 75.0)   # Asha won 3 of the 4
    assert roads["top5_share"] == 100.0
    assert (water["repeat_winners"], water["repeat_share"]) == (0, 0.0)
    assert [r["department"] for r in queries.departments(db, min_tenders=2)] == ["Roads"]


def test_winning_twice_is_enough_to_be_a_repeat_winner(awards):
    db = awards(won("Asha Works"), won("Asha Works"), won("Bela Traders"), won("Chitra Agency"))
    roads, = queries.departments(db, min_tenders=1)
    assert (roads["repeat_winners"], roads["repeat_share"]) == (1, 50.0)


def test_top_five_share(awards):
    db = awards(*[won(f"Firm {c} Works") for c in "ABCDE" for _ in range(2)], won("Firm F Works"), won("Firm G Works"))
    assert queries.departments(db, min_tenders=1)[0]["top5_share"] == 83.3   # 10 of 12


def test_award_against_estimate_per_supplier(awards):
    db = awards(*[won("Asha Works", amount) for amount in (200_000, 90_000, 110_000, 100_000, 120_000)],
                ("Roads", 100_000, 3, [("Asha Works", 5_000), ("Bela Traders", 95_000)]),   # a split tender says nothing about price
                won("Asha Works", 100_000, estimate=None))
    asha = queries.suppliers(db)[0]
    assert (asha["name"], asha["wins"], asha["priced"]) == ("Asha Works", 7, 5)
    assert (asha["low_percent"], asha["median_percent"], asha["high_percent"]) == (100.0, 110.0, 120.0)
    bela = queries.suppliers(db)[1]
    assert (bela["wins"], bela["priced"], bela["median_percent"]) == (1, 0, None)


def test_a_median_needs_at_least_five_tenders(awards, capsys):
    db = awards(*[won("Asha Works", 120_000)] * 5, *[won("Bela Traders", 130_000)] * 4)
    cmd_bidders(parser().parse_args(["bidders", "--min", "1"]), db)
    out = capsys.readouterr().out
    assert re.search(r"Asha Works +5 +1 +Rs 6,00,000 +5 +120.0 +120.0 to 120.0", out)
    assert re.search(r"Bela Traders +4 +1 +Rs 5,20,000 +4$", out, re.MULTILINE)


def test_an_award_listed_twice_is_counted_once(awards):
    db = awards(("Roads", 100_000, 3, [("Asha Works", 90_000), ("Asha Works", 90_000)]))
    asha, = queries.suppliers(db)
    assert (asha["wins"], asha["awarded_inr"]) == (1, 90_000)


def test_two_spellings_are_one_supplier_and_departments_are_counted(awards):
    db = awards(won("Asha Roads Pvt Ltd"), won("ASHA ROADS PRIVATE LIMITED", department="Water"), won("Bela Traders", department="Water"))
    first = queries.suppliers(db)[0]
    assert (first["wins"], first["departments"]) == (2, 2)
    in_water = queries.suppliers(db, department="Water")
    assert {r["wins"] for r in in_water} == {1} and len(in_water) == 2


def test_people_are_left_out_unless_asked_for(awards):
    db = awards(won("Vijay Kumar"), won("vijay kumar", department="Water"), won("Asha Works"))
    assert [r["name"] for r in queries.suppliers(db)] == ["Asha Works"]
    assert len(queries.suppliers(db, firms_only=False)) == 2


def test_price_by_number_of_bidders(awards):
    db = awards(won("A Works", 130_000, bidders=1), won("B Works", 120_000, bidders=1), won("C Works", 110_000, bidders=2),
                won("D Works", 100_000, bidders=6), won("E Works", 80_000, bidders=7),
                won("F Works", 50_000, bidders=0), won("G Works", 50_000, bidders=None))
    rows = queries.competition(db)
    assert [(r["bidders"], r["tenders"], r["median_percent"]) for r in rows] == [(1, 2, 125.0), (2, 1, 110.0), (6, 2, 90.0)]


def test_one_supplier(awards):
    db = awards(won("Asha Works", 120_000), won("Asha Works", 90_000, department="Water", bidders=5), won("Bela Traders"), won("Bela Traders"))
    found = queries.find_suppliers(db, "asha")
    assert [f["name"] for f in found] == ["Asha Works"]
    places, wins = queries.supplier_profile(db, found[0]["id"])
    assert [(p["department"], p["wins"], p["tenders"], p["share"]) for p in places] == [("Roads", 1, 3, 33.3), ("Water", 1, 1, 100.0)]
    assert [(w["amount_inr"], w["value_inr"], w["bidder_count"], w["percent"]) for w in wins] == [(120_000, 100_000, 3, 120.0), (90_000, 100_000, 5, 90.0)]
    assert queries.find_suppliers(db, "nobody") == []
    assert queries.find_suppliers(db, "%") == []
