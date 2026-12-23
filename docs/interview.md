# Interview preparation

## 30-second explanation (rewrite in your own words)

This project reconciles an invoice register and payment statement using exact decimal arithmetic. It first checks explicit references, then looks for a unique customer, amount and date match when references are missing. Rather than guess, it flags duplicate or ambiguous records for manual review. Each payment has a reason, and the reports preserve exact totals. The fictional demo has ten invoices, fifteen payment rows and four matched invoices.

## Questions you should be able to answer without reading

1. **Why not use floats?** `0.1 + 0.2` is not represented exactly with binary floats. Use `Decimal` constructed from input strings; validate allowed precision and compare exact values.
2. **Why reference-first?** A verified invoice identifier is stronger evidence than an amount. An invalid reference is not ignored and inferred instead; it is sent to review.
3. **Why two passes for inferred matching?** A greedy algorithm can choose the first matching invoice and accidentally hide a conflict. See `possible` and `reserved_ids` in `reconcile`: candidate discovery is separate from final decisions.
4. **What is a duplicate vs. conflicting ID?** Identical parsed records are repeats; only the first may match. Same ID with different fields is suspicious, so all such records stay in review.
5. **What is the time complexity?** Explain O(N + M) setup/reference processing, sorted date buckets with binary-search prefix counts, and O(N log N + M log N) strict matching upper bound. Graph matching uses Hopcroft-Karp and alternating graph analysis.
6. **How do you know the totals reconcile?** `Decimal` sums enforce payment-row and invoice identities. Integration tests run the CLI and check reported fixture values.
7. **Does it actually reconcile a bank account?** No. It is an offline CSV prototype with fictional inputs. Partial payments, refunds, FX and actual settlement are out of scope.
8. **What changes would make it production-ready?** Stronger identifiers, database constraints, authentication, audit trails, immutable imported statement rows, operator approval, partial-payment allocation, statement reconciliation and privacy controls.

## Make the project genuinely yours

- Run the CLI, look at the generated report, and trace PAY-503 (ambiguous) and PAY-505 (duplicate) through `reconcile`.
- Add a fictional invoice and matching payment, update or add a test, then regenerate the report. Check that both accounting identities hold.
- Implement and test a small improvement yourself: optional customer ID instead of customer name, stricter matching window, or a separate partial-payment candidate status. Keep uncertain matches in review.
- Explain the improvement, why it matters, and what your test shows. Be clear about what was built with AI assistance and what you personally wrote and tested.

## Graph extension interview questions

- Why not pick the nearest date? It can greedily consume the only possible invoice for another payment. The graph encodes all admissible pairs and preserves ambiguity.
- How do you know an edge is forced? The reference correctness test removes an edge and checks whether maximum cardinality falls. The optimized implementation identifies replaceable edges through alternating cycles and paths from/to free vertices using SCCs and reachability; it produces the same result without re-running matching for each edge.
- Does the benchmark prove real accuracy? No. The cases were constructed with known labels; real data requires further validation.
- Personal exercise: create a three-invoice chain, predict both strategies' assignments, add a unit test, then explain what happens if a payment is unrelated or an invoice is missing.

