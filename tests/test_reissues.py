from tender_etl.reissues import Notice, link_reissues


def notice(ocid, published, *, title="Repair of road A", value=100000, reference="NIT 5", buyer="Assam:pwd",
           stage="To be Opened"):
    return Notice(ocid, buyer, title, reference, value, published + " 10:00:00", stage)


def test_later_copy_replaces_the_earlier_one():
    links, same_day = link_reissues([notice("b", "2019-02-20"), notice("a", "2019-01-10")])
    assert links == {"a": "b"}
    assert same_day == []


def test_each_notice_points_to_the_next_one():
    links, _ = link_reissues([notice("a", "2019-01-10"), notice("b", "2019-02-20"), notice("c", "2019-03-30")])
    assert links == {"a": "b", "b": "c"}


def test_different_values_are_separate_works():
    assert link_reissues([notice("a", "2019-01-10"), notice("b", "2019-02-20", value=200000)]) == ({}, [])


def test_different_buyer_or_reference_is_not_linked():
    assert link_reissues([notice("a", "2019-01-10"), notice("b", "2019-02-20", buyer="Assam:health")])[0] == {}
    assert link_reissues([notice("a", "2019-01-10"), notice("b", "2019-02-20", reference="NIT 6")])[0] == {}


def test_unknown_values_link_only_to_each_other():
    assert link_reissues([notice("a", "2019-01-10", value=None), notice("b", "2019-02-20", value=None)])[0] == {"a": "b"}
    assert link_reissues([notice("a", "2019-01-10", value=None), notice("b", "2019-02-20")])[0] == {}


def test_two_copies_on_one_day_are_reported_not_merged():
    links, same_day = link_reissues([notice("a", "2019-01-10"), notice("b", "2019-01-10"), notice("c", "2019-03-01")])
    assert links == {}
    assert same_day == [["a", "b", "c"]]


def test_an_awarded_tender_is_never_replaced():
    # Same words again after an award is a repeat purchase, not an amendment.
    links, _ = link_reissues([notice("a", "2019-01-10", stage="Awarded"), notice("b", "2019-06-01"), notice("c", "2019-07-01")])
    assert links == {"b": "c"}


def test_retender_words_and_punctuation_do_not_hide_a_match():
    first = notice("a", "2019-01-10", title="Construction of G.P. building at Majuli")
    for title in ("Re-Tender: Construction of G P Building at Majuli", "ReTender Construction of GP building at Majuli (2nd call)",
                  "RE-TENDER FOR construction of G.P. building at Majuli"):
        links, _ = link_reissues([first, notice("b", "2019-02-20", title=title)])
        assert links == {"a": "b"}, title


def test_a_number_in_the_title_still_matters():
    links, _ = link_reissues([notice("a", "2019-01-10", title="Repair of road 1"), notice("b", "2019-02-20", title="Repair of road 2")])
    assert links == {}


def test_no_reference_number_is_too_weak_to_link():
    assert link_reissues([notice("a", "2019-01-10", reference=None), notice("b", "2019-02-20", reference=None)]) == ({}, [])
