# SPDX-License-Identifier: MIT
"""`consylr-einvoice`: the command an accountant runs on their own machine.

    consylr-einvoice check CLIENT_FOLDER --out RUN_FOLDER
    consylr-einvoice batch CLIENTS_FOLDER --out RUNS_FOLDER
    consylr-einvoice sealed SEALED_FOLDER
    consylr-einvoice demo --seed 7 --out FOLDER

A client folder holds `client.json` (company, country, buyer_pin, and an
optional mapping per file), `ledger.csv`, `einvoices.csv` and optionally
`payments.csv`. **Every run is inside consylr's offline guard**, so a client's
books cannot leave the machine through this program or anything it imports.

A file that cannot be read exits 2 with the reason, which names the column or
the row. It never prints a traceback an accountant has to decode.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from consylr import money
from consylr.einvoice import authority, countries, ingest, payments, report, sealed
from consylr.einvoice.match import Settings, match
from consylr.offline import no_network


def run(folder: Path, out: Path) -> tuple[str, report.Summary, authority.Prediction]:
    spec = json.loads((folder / "client.json").read_text(encoding="utf-8"))
    country = countries.load(spec["country"])
    mapping = spec.get("mapping", {})
    costs = ingest.costs(folder / "ledger.csv", mapping.get("ledger"))
    invoices = ingest.invoices(folder / "einvoices.csv", mapping.get("einvoices"))
    paid = (
        ingest.payments(folder / "payments.csv", mapping.get("payments"))
        if (folder / "payments.csv").exists()
        else []
    )
    exempt = {**country.exempt, **spec.get("exempt", {})}
    settings = Settings(buyer_pin=spec["buyer_pin"], exempt=exempt)
    findings = match(costs, invoices, settings)
    prediction = authority.predict(costs, invoices, country, settings)
    inputs = {p.name: p.read_bytes() for p in sorted(folder.glob("*.csv"))}
    summary = report.write(
        findings,
        country,
        out,
        company=spec["company"],
        buyer_pin=spec["buyer_pin"],
        inputs=inputs,
        invoices=invoices,
        prediction=prediction,
        unbooked=payments.unbooked(paid, costs, settings),
    )
    return country.currency, summary, prediction


def _check(args: argparse.Namespace) -> int:
    currency, s, p = run(Path(args.folder), Path(args.out))
    print(f"accepted (authority's method, {p.method}): {currency} {money.canonical(p.accepted)}")
    print(f"accepted (line by line): {currency} {money.canonical(s.accepted)}")
    print(f"not supported: {currency} {money.canonical(s.at_risk)}")
    print(f"income tax at risk: {currency} {money.canonical(s.income_tax_at_risk)}")
    print(f"written to {args.out}")
    return 0


def _batch(args: argparse.Namespace) -> int:
    root, out = Path(args.folder), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    failed = 0
    for folder in sorted(p for p in root.iterdir() if (p / "client.json").exists()):
        try:
            currency, s, p = run(folder, out / folder.name)
        except (ingest.LayoutError, KeyError, ValueError) as e:
            failed += 1
            print(f"{folder.name}: {e}", file=sys.stderr)
            continue
        rows.append(
            [folder.name, currency, money.canonical(s.claimed), money.canonical(p.accepted)]
            + [money.canonical(s.at_risk), money.canonical(s.income_tax_at_risk)]
        )
    with (out / "portfolio.csv").open("w", newline="", encoding="utf-8") as h:
        w = csv.writer(h)
        w.writerow(["client", "currency", "claimed", "accepted", "not_supported", "tax_at_risk"])
        w.writerows(rows)
    print(f"{len(rows)} clients run, {failed} refused; portfolio.csv in {out}")
    return 0 if not failed else 2


def _sealed(args: argparse.Namespace) -> int:
    results = sealed.evaluate(Path(args.folder))
    print(sealed.render(results), end="")
    return 0 if all(r.exact for r in results) else 1


def _demo(args: argparse.Namespace) -> int:
    from consylr.einvoice import synth

    year = synth.generate(args.seed, costs=args.costs)
    folder = Path(args.out)
    synth.write_csv(year, folder)
    (folder / "client.json").write_text(
        json.dumps(
            {
                "company": "Demo Trading Co",
                "country": year.country,
                "buyer_pin": year.buyer_pin,
                "exempt": {c: "synthetic exempt category" for c in synth.EXEMPT},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"a made-up year of {len(year.costs)} costs written to {folder}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="consylr-einvoice")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, fn, help_ in (
        ("check", _check, "one client folder"),
        ("batch", _batch, "a folder of client folders"),
    ):
        p = sub.add_parser(name, help=help_)
        p.add_argument("folder")
        p.add_argument("--out", required=True)
        p.set_defaults(fn=fn)
    p = sub.add_parser("sealed", help="the final check against hidden real ledgers")
    p.add_argument("folder")
    p.set_defaults(fn=_sealed)
    p = sub.add_parser("demo", help="write a made-up client year, for trying the engine")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--costs", type=int, default=400)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=_demo)
    args = parser.parse_args(argv)
    try:
        with no_network():
            code: int = args.fn(args)
    except (ingest.LayoutError, sealed.Unsealed, KeyError, FileNotFoundError) as e:
        print(f"consylr-einvoice: {e}", file=sys.stderr)
        return 2
    return code


if __name__ == "__main__":
    raise SystemExit(main())
