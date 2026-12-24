# LedgerMatch

**A small, audit-friendly invoice and payment reconciliation tool in Python.**

[![Tests](https://github.com/MettuSidharth/LedgerMatch/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/MettuSidharth/LedgerMatch/actions/workflows/ci.yml)

Python 3.10+ · CI matrix: Python 3.10 and 3.12 on Windows and Linux.

![Illustration of the date-constrained payment routing preset](docs/matching-workflow.svg)

> **Explore the demo:** Run `python -B demo_server.py`, then open [localhost:8765](http://127.0.0.1:8765/). Try a dated matching chain, ambiguous records, and deliberate failure cases, edit fictional rows, and compare both live strategies. The graph is driven by the Python reconciliation engine, not a static illustration.

## Abstract

Small businesses often receive a payment statement separately from their invoice register. Copying references manually can miss duplicates, mark the wrong invoice as paid, or hide a short payment. LedgerMatch takes two structured CSV files, validates every row and reconciles one invoice to one equal payment. References are evaluated first; unreferenced payments may be matched only when customer, exact amount and date identify a unique, uncontested invoice. All ambiguous, conflicting and unmatched records are flagged for review rather than silently assumed to be correct. Its optional graph strategy identifies invoice-payment assignments that are forced by the entire candidate graph, recovering matches the strict local approach misses. It produces an inspectable CSV decision log, outstanding invoices, exact financial totals and a standalone HTML report.

The sample records are entirely fictional. This is a software-engineering mini project, not an accounting system or bank integration.

## Why this is interesting

- Money is handled with `Decimal`, avoiding binary floating-point errors.
- Reference matching outranks amount-based matching regardless of row order.
- Identical duplicate records are counted separately and excluded from reconciliation; conflicting duplicate IDs are held for review.
- One-to-one matching rejects competing payments rather than greedily choosing one.
- Every decision has a status and reason. Two accounting identities are checked: `payment rows = matched + review + duplicate`, and `invoices = matched + outstanding` (all by value).
- HTML output escapes input text; CSV output prefixes formula-like text cells for safer spreadsheet inspection.

## Quick start (Windows / Linux / macOS)

Requires Python 3.10 or newer. No third-party packages, keys or sign-in are needed.

In a terminal inside this folder:

```bash
python ledgermatch.py --invoices data/invoices.csv --payments data/payments.csv --out demo-output
```

If Windows resolves Python through the `py` launcher, replace `python` with `py`. Open `demo-output/report.html` locally in your browser to inspect summary cards, balance checks, a searchable/filterable review queue, source references and outstanding invoices. The output folder is created automatically. Existing generated files in that folder are overwritten when rerunning; choose a new folder to preserve an earlier run.

Run the unit and CLI integration tests:

```bash
python -m unittest discover -s tests -v
```

## Reproduce the sample

| Outcome (fictional fixture) | Result |
| --- | ---: |
| Invoices | 10 |
| Payment rows | 15 |
| Matched invoices | 4 |
| Payment rows needing review | 10 |
| Duplicate rows excluded | 1 |
| Matched amount | ₹3,441.50 |
| Review amount | ₹11,004.99 |
| Duplicate amount excluded | ₹960.00 |
| Outstanding invoice amount | ₹11,449.99 |

These totals come from the actual included test fixture; they are not measured business savings or a claim of payment accuracy. The `examples/` directory contains a generated report from this fixture.

### Inputs

`data/invoices.csv`

```csv
invoice_id,customer,invoice_date,amount
INV-1001,Marigold Cafe,2026-12-01,1250.50
```

`data/payments.csv`

```csv
payment_id,reference,customer,payment_date,amount
PAY-501,INV-1001,Marigold Cafe,2026-12-03,1250.50
```

Payment reference is optional (empty field permitted). The CSV headers must match the above names and order. IDs are nonempty and case-sensitive; invoice IDs must be unique. Customer names are required. The tool compares names case-insensitively after normalizing whitespace. Dates use `YYYY-MM-DD`. Amounts are positive INR decimals with at most two fractional digits and at most 12 whole-number digits. Missing/invalid data stops the run with the filename and CSV row rather than producing partial decisions.

### Outputs

| File | What it contains |
| --- | --- |
| `payment_decisions.csv` | One decision per input payment row, including duplicates and manual-review reasons |
| `outstanding_invoices.csv` | Invoices that did not receive an uncontested match |
| `summary.json` | Counts and exact money totals serialized as decimal strings |
| `report.html` | Self-contained interactive audit report with inline filtering, no external dependencies |

## Matching workflow

```text
 Invoice CSV ──┐
               ├── Validate inputs ── Group payment IDs
 Payment CSV ──┘                           │
                                  Exclude exact repeats
                                  Hold conflicting IDs
                                           │
                                  Explicit reference pass
                                  Check customer/date/amount
                                           │
                                  Unreferenced candidate index
                                  by (customer, Decimal amount)
                                           │
                                  Reject ambiguous/competing
                                  matches; produce decisions
                                           │
                                  Compute/check totals
                                           │
                                  CSV + JSON + HTML reports
```

An explicit reference mismatch never falls back to inference. Valid referenced matches precede inference. For unreferenced payments, dates exclude future invoices. If multiple payments want the same invoice, or one payment has multiple eligible invoices, affected candidates need review. Exact parsed duplicate records use the first occurrence for matching and label later rows as duplicates. Different records sharing a payment ID are all flagged.

See [algorithm and limitations](docs/design.md) for the decision table and complexity; see [interview guide](docs/interview.md) for a brief walkthrough and extension exercises.

## Repository map

```text
ledgermatch.py           validation, matching, CLI, reports
demo_server.py           local interactive demo server
demo.html                editable visual reconciliation workspace
data/                    fictional input CSV files
examples/                generated example report and outputs
tests/                   standard-library unit and CLI integration tests
docs/                    algorithm documentation, illustrations and interview practice
.github/workflows/ci.yml cross-platform test workflow (to run on GitHub)
```

## Distinguishing engineering feature: graph-based reconciliation

Two invoices have the same customer and amount. An early payment can only apply to invoice A, whereas a later payment can apply to A or B. The strict approach flags both as contested. A bipartite graph has one maximum assignment (early → A, later → B). The graph strategy accepts only edges that appear in **every** maximum-cardinality matching. The implementation uses Hopcroft–Karp followed by alternating-graph strongly connected components and reachability, rather than re-running matching for every edge. It holds both payments when both assignments are possible. This is an inference under stated constraints, not guaranteed settlement verification.

```bash
python ledgermatch.py --strategy strict --invoices data/graph_demo/invoices.csv --payments data/graph_demo/payments.csv --out strict-demo
python ledgermatch.py --strategy graph --invoices data/graph_demo/invoices.csv --payments data/graph_demo/payments.csv --out graph-demo
python benchmark.py
```

The benchmark generates 60 small businesses with two labelled fictional payments each. The cases are intentionally designed to test three different situations:

| Case (40 payment rows each) | Strict: correct / held | Graph: correct / held |
| --- | ---: | ---: |
| Date-constrained unique assignment | 0 / 40 | 40 / 0 |
| Equal candidate ambiguity | 0 / 40 | 0 / 40 |
| Explicit references | 40 / 0 | 40 / 0 |
| **Total** | **40 / 80** | **80 / 40** |

Neither approach made an incorrect match on these fixtures. No production transactions were used. The dataset is constructed to exercise the improvement; this is not a claim of accuracy on real bank records or cost savings. The graph method needs a closed, reliable candidate set and an assumption that maximizing the number of valid matches is appropriate. Missing invoices or misleading dates can invalidate that inference. It sends groups larger than 100 payments or 1,000 edges to manual review to limit computation.

## Verification

The 32-test suite (25 engine tests and 7 local demo tests) includes 100 reproducibly shuffled permutations of the sample inputs: payment decisions and financial totals remain identical. It also checks empty datasets, preventing accidental input overwrite, and output report groups. An exhaustive oracle checks forced matching for all 512 possible 3×3 bipartite graphs. These are synthetic tests, not evidence of production accuracy.

## Hard-data and optimization benchmark

Run these reproducible tests:

```bash
python stress_benchmark.py
python graph_speed.py
python public_benchmark.py
```

The last command optionally downloads five pinned public source files, verifies checksums, anonymizes in memory, and saves only aggregate results. The source is [MoteML match-payment-bench](https://huggingface.co/datasets/moteml/match-payment-bench) (Urbana public city spending register); see [stress evidence](docs/stress-results.md) for provenance and scope.

- On 321 separately seeded adversarial payment rows, strict matching produced 50 correct and 30 incorrect links; graph matching recovered 108 correct, but still produced the same 30 incorrect links. Plausible false references, hidden invoices and partial payment collisions cannot be solved reliably from the available fields.
- In a public-register evaluation, both methods recovered 278 of 286 labelled full one-to-one links, proposed one erroneous assignment, and held 8 full links. In the deliberately noisy bank-description variant, neither method matched any of 370 rows.
- Direct graph classification benchmark on 200 vertices on each side and 20,100 edges: the optimized method took about 16 ms versus about 889 ms for the former repeated-matching implementation on this Linux machine. These are workload-specific timings, not guaranteed speeds; this direct function benchmark exceeds the intentionally conservative CLI graph cap.

**All matches are candidate suggestions for human validation; the tool never posts a financial transaction.**

## Limitations and next steps

This is intentionally one payment to one invoice. It does not settle partial payments, refunds, chargebacks, bundles, multiple currencies or fees. A matched inferred record is a candidate under strict deterministic rules, not evidence that the bank settled it. Production needs bank identifiers, stronger reference allocation, access control, audit persistence, transaction support, privacy review and independently verified statements. Conflicting records and short payments require human review. The standalone reports contain supplied names and amounts, so do not publish real customer data.

## Credits and dependencies

Python standard library only. No keys, package installs, external fonts or remote services are required for the normal CLI and local demo. Optional public-register evaluation downloads pinned source data on explicit invocation; raw public rows are not redistributed. See [third-party notices](THIRD_PARTY_NOTICES.md).

## Development transparency

This educational starter implementation and test suite were generated with AI assistance for a portfolio sprint. Review the code, run the tests, and make personal changes before presenting it as your own work. The included measurements are reproducible fixture results. Do not claim deployment, actual payment volume, customer savings, or independently written code that you cannot explain or verify.


