# SPDX-License-Identifier: MIT
"""The final check, run against real ledgers that nobody building this sees.

Each sealed case is a folder: `ledger.csv`, the authority's `einvoices.csv`, and
`case.json` with the country, the buyer number and the expense total the
authority finally accepted. The engine passes a case only when its prediction
equals that total to the shilling.

**What leaves the harness is a digest and a difference, nothing else.** No
supplier, record, amount or folder name is printed. The folder is named after
the client more often than not. That is what lets the check be run during
development, as often as needed, without unsealing what it checks.

**A sealed set inside a repository is refused**, because one `git add -A` away
from public is not sealed. This repository is public, as consylr's is, and no
client record may enter it.

Made-up ledgers are for finding bugs. They are never reported as this check.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from consylr import money
from consylr.einvoice import authority, countries, ingest
from consylr.einvoice.match import Settings
from consylr.offline import no_network


class Unsealed(RuntimeError):
    """The sealed set is somewhere it could be published from."""


@dataclass(frozen=True)
class Result:
    case: str
    exact: bool
    #: Predicted minus accepted. Negative means the engine under-predicted.
    miss: Decimal


def _digest(folder: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(folder.iterdir()):
        if f.is_file():
            h.update(f.name.encode() + b"\0" + f.read_bytes())
    return h.hexdigest()[:12]


def _guard(root: Path) -> None:
    for d in (root.resolve(), *root.resolve().parents):
        if (d / ".git").exists():
            raise Unsealed(f"the sealed set is inside a repository at {d}; move it out")


def evaluate(root: Path) -> list[Result]:
    _guard(root)
    out = []
    with no_network():
        for folder in sorted(p for p in root.iterdir() if (p / "case.json").exists()):
            spec = json.loads((folder / "case.json").read_text(encoding="utf-8"))
            country = countries.load(spec["country"])
            mapping = spec.get("mapping", {})
            costs = ingest.costs(folder / "ledger.csv", mapping.get("ledger"))
            invoices = ingest.invoices(folder / "einvoices.csv", mapping.get("einvoices"))
            settings = Settings(buyer_pin=spec["buyer_pin"], exempt=dict(country.exempt))
            predicted = authority.predict(costs, invoices, country, settings).accepted
            truth = money.parse(spec["accepted_total"])
            miss = predicted - truth
            out.append(Result(_digest(folder), abs(miss) < 1, miss))
    return out


def render(results: Iterable[Result]) -> str:
    rows: Sequence[Result] = list(results)
    exact = sum(r.exact for r in rows)
    lines = [f"sealed cases: {exact} of {len(rows)} exact to the shilling"]
    lines += [
        f"  {r.case}  {'exact' if r.exact else 'missed by ' + money.canonical(r.miss)}"
        for r in rows
    ]
    return "\n".join(lines) + "\n"
