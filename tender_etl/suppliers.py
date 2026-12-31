"""Supplier names: which ones are fillers, which spellings are one firm, and which are people.

The source gives only a name, no company number. So names are merged when the difference is plainly
spelling ("Pvt Ltd" and "PRIVATE LIMITED"), and never on a guess.
"""
import re

from .reissues import text_key

SPELLINGS = {"pvt": "private", "ltd": "limited", "co": "company", "and": "", "p": "private"}
JOB_WORDS = {"govt", "gov", "government", "class", "approved", "registered",
             "contractor", "contractors", "contracter", "contr", "cont", "bidder", "supplier", "individual", "self"}
FIRM = re.compile(
    r"^\W*m\s?/\s?s\b|\(p\)|\b(pvt|private|ltd|limited|llp|co|company|corp|corporation|constructions?|enterprises?|engineers|engineering|"
    r"associates?|works|traders?|trading|industr(y|ies|ial)|electricals?|electronics|builders?|infra\w*|agency|agencies|services?|"
    r"systems?|solutions?|technolog(y|ies)|bros|brothers|sons|consult(ants?|ancy)|projects?|foundation|society|udyog|stores?|house|"
    r"furniture|contractors|laborator(y|ies)|pharmacy|chemicals?|drillers|international|india|power|energy|council|nigam)\b", re.IGNORECASE)
MESSRS = re.compile(r"^\W*m\s?/\s?s\b\.?\s*", re.IGNORECASE)


def _words(name):
    return re.findall(r"[a-z0-9]+", name.lower())


def is_filler(name):
    """True for "Govt. Contractor", "Self" or a single letter."""
    words = _words(name)
    return all(w in JOB_WORDS for w in words) or len("".join(words)) < 2


def looks_like_firm(name):
    return bool(FIRM.search(name))


def supplier_key(name):
    """One key per supplier. "M/s" is dropped only in front of a firm name: "M/s Gopal Singh" may not be Gopal Singh."""
    bare = MESSRS.sub("", name)
    if looks_like_firm(bare):
        name = " ".join(SPELLINGS.get(w, w) for w in _words(bare.replace("(P)", "Private")))
    return text_key(name)
