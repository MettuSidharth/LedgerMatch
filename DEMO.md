# Interactive learning workspace

The executable demo uses the same Python `reconcile()` function as LedgerMatch's CLI. It does not replace the existing report or benchmarks.

From Windows PowerShell:

```powershell
# Open a terminal in the cloned LedgerMatch repository
python -B demo_server.py
```

Open [http://127.0.0.1:8765/](http://127.0.0.1:8765/) in your browser. Close the terminal with Ctrl+C to stop. The server binds to localhost only; it does not call remote services, persist input, or send payments. Use fictional records, not real financial data.

## Walkthrough

1. Load "Date-constrained chain". Invoices are created on consecutive dates, with one payment per invoice. Strict holds them because the choices compete. Graph matching identifies all three assignments as forced. See the three scored correct links, and select any payment to inspect its candidates and reason.
2. Compare "Equally plausible matches": two invoices have the same amount, same customer and same date. Both could be paid by either payment; no proposal is safe. The graph deliberately holds the ambiguous rows.
3. Open "Reference wins": a valid supplied reference takes priority before inference.
4. Load "Dirty statement" to see a repeated payment, a short payment, a missing reference and an unknown customer held or excluded.
5. "A plausible wrong link" and "Partial payment collision" show actual errors. Correct-looking fields can still describe the wrong invoice. This is why neither strategy is trusted to post money without independent review.
6. Edit a row or add one. The comparison refreshes automatically; Run remains available. The UI now hides truth scores because no ground-truth labels exist for custom inputs. It still shows candidate edges, proposals, reasons and exact accounting identities.

## How it works

- `demo.html`: editable tables, SVG candidate network, side-by-side actual strategy summaries and row inspection.
- `demo_server.py`: localhost standard-library HTTP server. The two methods run directly through the existing engine. Reconstructs candidate edges under the same reference-first rules for explanation; rejected explicit references are visibly different. Scores are calculated only when the submitted inputs match a complete synthetic preset exactly.
- `tests/test_demo.py`: real engine comparison, known failure scenarios, editable truth disabling, bounds and validation, localhost HTTP endpoints and cross-origin/Host rejection.

```powershell
python -B -m unittest discover -s tests -p test_demo.py -v
```

The sandbox accepts at most 24 invoice and 24 payment rows for a legible diagram. Larger actual test workloads belong in the CLI or stress benchmark. This does not add partial, multi-invoice, currency conversion or bank settlement support.


[Repeat validation: screenshot, 1,535 cross-engine cases and additional stress evidence](docs/repeat-validation.md).
