"""Find tenders that were published again under a new id.

When a tender is amended or fails, these portals often publish it again with a new id and no link back
to the old one. Nothing in the data says "this replaces that", so this is a rule, not a fact:

  same buyer, same title, same reference number and same estimated value, published on a later day.

Different values under one reference are separate works in one notice, so they are never linked.
"""
import re
from collections import defaultdict
from typing import NamedTuple


class Notice(NamedTuple):
    ocid: str
    buyer_id: str
    title: str
    reference: str | None
    value_inr: int | None
    published_at: str
    stage: str | None


RETENDER_WORDS = re.compile(
    r"\b(re ?tender(ed|ing)?( of| for)?|re ?nit|re ?invited?|(1st|2nd|3rd|4th|first|second|third|fourth) call)\b")


def text_key(text, drop=None):
    """Lower case, letters and digits only, so "G.P. Building" and "GP building" are the same."""
    words = re.sub(r"[^a-z0-9]+", " ", text.lower())
    if drop:
        words = drop.sub(" ", words)
    return words.replace(" ", "")


def link_reissues(notices):
    """Return ({old ocid: next ocid}, [groups listed more than once on one day])."""
    groups = defaultdict(list)
    for n in notices:
        if n.reference:
            groups[n.buyer_id, text_key(n.title, RETENDER_WORDS), text_key(n.reference), n.value_inr].append(n)

    links, same_day = {}, []
    for group in groups.values():
        if len(group) < 2:
            continue
        group.sort(key=lambda n: (n.published_at, n.ocid))
        if len({n.published_at[:10] for n in group}) < len(group):
            same_day.append([n.ocid for n in group])
            continue
        for old, new in zip(group, group[1:]):
            if old.stage != "Awarded":   # the same words after an award are a repeat purchase
                links[old.ocid] = new.ocid
    return links, sorted(same_day)
