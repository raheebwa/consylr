# SPDX-License-Identifier: MIT
"""Whether a supplier named in a ledger is the supplier on an e-invoice.

The scoring is joinless's `FuzzyScorer`, reused rather than rewritten, so that
there is one normaliser and one similarity across both projects. What it does
not know is the legal form. `Mlima Stationers` against `MLIMA STATIONERS
LIMITED` scores 0.53 there, because `limited` is a whole token it cannot
discount. A ledger drops the legal form more often than it keeps it, so the
form is removed here before scoring, and only here.

A score is a similarity, never a decision. `Settings.name_threshold` makes the
decision, and a name match on its own never supports a cost. Amount and date
must agree as well.
"""

from __future__ import annotations

import re
from functools import lru_cache

from joinless.scoring import FuzzyScorer

#: Words that name a company's legal form or its country of registration rather
#: than the company. `k` and `u` are what is left of `(K)` and `(U)`, and `smc`
#: is Uganda's single-member company.
LEGAL_FORMS = frozenset(
    {"ltd", "limited", "co", "company", "plc", "inc", "llc", "smc", "k", "u", "the"}
)

_WORD = re.compile(r"[^\W_]+(?:-[^\W_]+)*", flags=re.UNICODE)
_SCORER = FuzzyScorer()
#: A score that says "not the same supplier", whatever the raw metric said.
_DIFFERENT = 0.8
#: A name that is an exact prefix of a longer one: confident, short of certain.
_PREFIX = 0.95


@lru_cache(maxsize=65536)
def canonical(name: str) -> str:
    """The supplier's name without punctuation, case or legal form.

    A hyphen joins a word rather than splitting it, so `Co-operative` is one
    word, `cooperative`, and not the legal form `co` followed by `operative`.
    """
    words = [w.replace("-", "") for w in _WORD.findall(name.casefold())]
    return " ".join(w for w in words if w not in LEGAL_FORMS)


def _edits(a: str, b: str) -> int:
    """Levenshtein distance, for two words."""
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _typo(a: str, b: str) -> bool:
    """Whether two different words can be one word mistyped.

    A short word or one with a digit is never a typo of another: `abc` and
    `abd`, `a1` and `a2`, `foods` and `feeds`, `jumbo` and `jambo` are all real,
    different names. A word of six letters or more may be one letter out, and
    one of ten or more two letters out.
    """
    shortest = min(len(a), len(b))
    if shortest < 6 or any(c.isdigit() for c in a + b):
        return False
    return _edits(a, b) <= (2 if shortest >= 10 else 1)


@lru_cache(maxsize=262144)
def similarity(a: str, b: str) -> float:
    """How alike two supplier names are, in `[0, 1]`.

    joinless's score decides only between names it cannot tell apart on their
    words. Before it, three rules settle what a character metric gets wrong for
    business names:

    - the same words, in any order, are the same supplier;
    - names with a different number of words are the same supplier only when
      the shorter, of two words or more, opens the longer: `Mlima Stationers`
      and `Mlima Stationers and Sons`, but not `Unga` and `Unga Farm Care`, nor
      `Kamau Enterprises` and `Kamau and Sons Enterprises`;
    - names with the same number of words differ only by typos (`_typo`), or
      they are different suppliers: `Kenya Power` and `Kenya Pipeline`.
    """
    x, y = canonical(a).split(), canonical(b).split()
    if not x or not y:
        return 0.0
    if sorted(x) == sorted(y):
        return 1.0
    if len(x) != len(y):
        short, long_ = sorted((x, y), key=len)
        return _PREFIX if len(short) >= 2 and long_[: len(short)] == short else _DIFFERENT * 0.5
    if not all(p == q or _typo(p, q) for p, q in zip(x, y, strict=True)):
        return min(_DIFFERENT, _raw(" ".join(x), " ".join(y)))
    return _raw(" ".join(x), " ".join(y))


def _raw(a: str, b: str) -> float:
    return float(_SCORER.score(_SCORER.prepare(a), _SCORER.prepare(b)))
