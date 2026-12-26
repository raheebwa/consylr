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
from typing import Any

from consylr import money
from consylr.einvoice import authority, ingest
from consylr.offline import no_network


class Unsealed(RuntimeError):
    """The sealed set is somewhere it could be published from."""


@dataclass(frozen=True)
class Result:
    case: str
    exact: bool
    #: Predicted minus accepted. Negative means the engine under-predicted.
    miss: Decimal
    #: For a case that could not be run: the exception's class and the file.
    failed: str = ""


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


def _which(folder: Path, spec: dict[str, Any]) -> str:
    """Which file a case failed on, found again without keeping the error."""
    mapping = spec.get("mapping", {})
    for name, read in (("ledger", ingest.costs), ("einvoices", ingest.invoices)):
        try:
            read(folder / f"{name}.csv", mapping.get(name))
        except Exception:  # noqa: BLE001  a sealed case must never surface its message
            return name
    return "case"


def _run(folder: Path) -> Result:
    digest = _digest(folder)
    try:
        spec: dict[str, Any] = json.loads((folder / "case.json").read_text(encoding="utf-8"))
        truth = money.parse(spec["accepted_total"])
    except Exception as e:  # noqa: BLE001  a sealed case must never surface its message
        return Result(digest, False, Decimal(0), f"{type(e).__name__} in case")
    try:
        c = ingest.prepare(folder, spec)
        predicted = authority.predict(c.costs, c.invoices, c.country, c.settings).accepted
    except Exception as e:  # noqa: BLE001  a sealed case must never surface its message
        # The message may quote a cell, a header or a supplier, so only the
        # exception's class and the file it came from leave the harness.
        return Result(digest, False, Decimal(0), f"{type(e).__name__} in {_which(folder, spec)}")
    miss = predicted - truth
    return Result(digest, abs(miss) < 1, miss)


def evaluate(root: Path) -> list[Result]:
    _guard(root)
    with no_network():
        return [_run(p) for p in sorted(p for p in root.iterdir() if (p / "case.json").exists())]


def render(results: Iterable[Result]) -> str:
    rows: Sequence[Result] = list(results)
    exact = sum(r.exact for r in rows)
    lines = [f"sealed cases: {exact} of {len(rows)} exact to the shilling"]
    for r in rows:
        if r.failed:
            lines.append(f"  {r.case}  could not be run: {r.failed}")
        else:
            lines.append(
                f"  {r.case}  {'exact' if r.exact else 'missed by ' + money.canonical(r.miss)}"
            )
    return "\n".join(lines) + "\n"
