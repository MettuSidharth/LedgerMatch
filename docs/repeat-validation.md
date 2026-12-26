# Repeat validation — 26 December 2026

The screenshot case had one Fictional Cafe invoice for INR 100, one T Cafe invoice for INR 3,000, and three Fictional Cafe payments for INR 100 with no references. Both engines correctly held all three competing receipts (0 proposed, 3 review, 0 duplicate). Change P2 to T Cafe / INR 3,000: both return 1/2/0. Give P1 the valid I1 reference: both return 2/1/0; P3 remains unmatched. The UI now automatically recomputes after input/add/remove (400 ms debounce), keeps manual Run, identifies competing payments, shows individual review-status counts and hides invalid stale results.

## Evidence
- Fresh original 32 Python tests passed.
- `python -B audit_ledger_parity.py` tests 1,535 deterministic custom and preset cases, 1,521 valid / 14 invalid, 18,074 invoice and 17,813 payment rows. Python vs the actual browser engine: zero exact-result mismatches, zero count or one-to-one invariant failures. Includes exact paise, same/different IDs, date chains, dense ambiguous groups, Unicode customers, and malformed inputs. `audit-results.json` records the result. These are synthetic parity/contract checks, not labelled bank accuracy.
- `node test_portfolio_ui.cjs` uses a mocked DOM to drive the actual inline browser script through the screenshot, changes, invalid input, reset, and duplicate preset. This is component-level verification, not full browser rendering.
- Additional 5,000-group synthetic stress (7,922 invoices / 8,172 payments) repeated three times: strict 1,250 correct and 750 wrong; graph 2,759 correct and 750 wrong. Dense 10,000-by-10,000 input was all held by the safety guard. Field agreement/forced matching is not proof; false assignments remain a real limitation.

The standalone `portfolio-demo/index.html` uses the same browser engine tested against Python; all data is fictional. The Python-hosted `demo.html` uses the actual backend. No bank data, private inputs, or secrets are included.
