# SPDX-License-Identifier: MIT
"""Each country's rules, as data with their sources, never as code.

A rate or an exemption written into a function cannot be checked against the
notice it came from. Here every country is a JSON file beside this module, and
every rule in it names its source. A rule nobody could source is left out
rather than guessed. Its costs are then `MISSING`, which asks the supplier for
an invoice. That is a recoverable error. A guessed exemption is not: it drops
a cost the authority will refuse, and the accepted total comes out high.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

RULES = Path(__file__).with_name("rules")


@dataclass(frozen=True)
class Country:
    code: str
    name: str
    currency: str
    income_tax_rate: Decimal
    vat_rate: Decimal
    #: What the authority calls its e-invoicing system.
    system: str
    #: Category to the rule that exempts it, quoted with its section.
    exempt: Mapping[str, str] = field(default_factory=dict)
    sources: tuple[str, ...] = ()
    #: False where no source says the law refuses the income-tax deduction, only
    #: the input VAT. Income tax at risk is then reported as nil, not guessed.
    disallows_income_tax: bool = True
    #: `aggregate` where the authority tests totals (Kenya), `line` where each
    #: cost must carry its own invoice.
    validation: str = "line"
    #: Anything not yet established, said plainly so the report can repeat it.
    caveats: tuple[str, ...] = ()


def available() -> list[str]:
    return sorted(p.stem for p in RULES.glob("*.json"))


def load(code: str) -> Country:
    path = RULES / f"{code.upper()}.json"
    if not path.exists():
        raise KeyError(f"no rules for {code!r}; available: {', '.join(available())}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    return Country(
        code=raw["code"],
        name=raw["name"],
        currency=raw["currency"],
        income_tax_rate=Decimal(raw["income_tax_rate"]["value"]),
        vat_rate=Decimal(raw["vat_rate"]["value"]),
        system=raw["system"],
        exempt={k: v["rule"] for k, v in raw["exempt"].items()},
        sources=tuple(raw["sources"]),
        disallows_income_tax=raw.get("disallows_income_tax", True),
        validation=raw.get("validation", "line"),
        caveats=tuple(raw.get("caveats", ())),
    )
