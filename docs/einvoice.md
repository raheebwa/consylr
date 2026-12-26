# E-invoice expense check

`consylr.einvoice` matches a company's whole year of purchase costs to the tax
authority's e-invoice download, and predicts the expense total the authority
will accept. It is deterministic software, with no model, and it runs offline on
the accountant's machine.

## Why it exists

Kenya's Income Tax Act s.16(1)(c), in force from 1 January 2024, disallows an
expense whose invoice was not generated through eTIMS, except for the
transactions the Tax Procedures Act exempts. KRA's public notice 2375 let
companies declare unsupported expenses on 2025 returns only. From the 2026 year
of income, every declared expense must be supported. Uganda's Income Tax Act
s.22(3)(m) refuses a deduction for a purchase from a supplier designated to use
EFRIS unless an e-invoice or e-receipt supports it.

## What it decides

| Status | Meaning |
|---|---|
| `supported` | An e-invoice to this buyer supports the cost, by number, by amount and date, or as a split bill |
| `exempt` | The cost's category needs no e-invoice, under a rule cited in `rules/<country>.json` |
| `wrong_buyer` | An e-invoice exists but names another buyer, or none |
| `duplicate` | The cost names an invoice another cost already relies on |
| `credited` | Credit notes reduce the invoice below the cost |
| `missing` | No e-invoice was found |
| `review` | Two different sets of invoices fit equally well; nothing is guessed |

The **accepted total** follows the authority's own published method, because
that total is what the engine is checked on. KRA tests in aggregate. Per its
expense validation guide (May 2026, s.4.0.1 and s.4.2), local expenses less the
exempt rows are tested against eTIMS invoices received with the buyer PIN
correctly captured, after removing duplicates and self-supply and netting off
credit notes. A lower claim is allowed. The other countries accept what the
line matcher supports.

## Running it

```bash
uv sync --extra einvoice
```

```bash
consylr-einvoice demo --out /tmp/demo-client
```

```bash
consylr-einvoice check /tmp/demo-client --out /tmp/demo-run
```

A client folder holds `client.json` (`company`, `country`, `buyer_pin`, and an
optional `mapping` and `exempt`), `ledger.csv`, `einvoices.csv` and optionally
`payments.csv`. `batch` runs a folder of client folders and writes
`portfolio.csv`.

## The final check

```bash
consylr-einvoice sealed /path/outside/any/repo
```

Each case folder holds the ledger, the authority's download, and `case.json`
with the total the authority finally accepted. A case passes only to the
shilling. The output names each case by digest and gives the miss, nothing
else. **No sealed case has been run yet, so the engine's accuracy on real books
is TBD.** Made-up years from `consylr.einvoice.synth` are for finding bugs, and
are never reported as this check.

## Not yet established

Each country's file in `consylr/einvoice/rules/` lists its own caveats. The
largest:

- The column headers of the iTax purchases download and of the EFRIS purchase
  report have not been seen. Columns are found by common names, and a mapping
  file names the rest.
- Uganda publishes no list of expense types exempt from the EFRIS rule. The
  rule turns on whether the supplier is designated.
- No source was found that Zambia refuses an income-tax deduction for want of
  a Smart Invoice, so only input VAT is priced at risk there.
