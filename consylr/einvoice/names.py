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

_WORD = re.compile(r"[^\W_]+", flags=re.UNICODE)
_SCORER = FuzzyScorer()


@lru_cache(maxsize=65536)
def canonical(name: str) -> str:
    """The supplier's name without punctuation, case or legal form."""
    words = [w for w in _WORD.findall(name.casefold()) if w not in LEGAL_FORMS]
    return " ".join(words)


@lru_cache(maxsize=262144)
def similarity(a: str, b: str) -> float:
    """How alike two supplier names are, in `[0, 1]`."""
    return float(_SCORER.score(_SCORER.prepare(canonical(a)), _SCORER.prepare(canonical(b))))
