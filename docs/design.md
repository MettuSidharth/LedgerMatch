# LedgerMatch: design notes

## Data contract and matching rules

The register stores `Invoice(invoice_id, customer, invoice_date, amount)`; bank-like rows are `Payment(payment_id, reference, customer, payment_date, amount)`. Both are frozen dataclasses, so decisions do not mutate the source records. IDs are case-sensitive. The amount is a validated Decimal quantized to two places. A payment date must be on or after the invoice date for a valid match.

| Status | Meaning / action |
|---|---|
| `matched_reference` | Unique valid explicit reference; verify settlement before treating as closed in production |
| `matched_inferred` | No reference, unique exact customer/amount/date candidate; verify source before settlement |
| `duplicate` | Identical parsed payment fields repeat; excluded from matching and shown in totals |
| `conflicting_id` | One payment ID has contradictory records; inspect source statement |
| `unknown_reference` | Reference points to no invoice; inspect source |
| `customer_mismatch` | Explicit reference disagrees with customer; check reference |
| `date_mismatch` | Explicit payment date precedes invoice; investigate prepaid/carried-over payment |
| `amount_mismatch` | Reference total differs; investigate underpayment, fee, or partial payment |
| `ambiguous` | Multiple eligible invoices for one payment; ask for a reliable reference |
| `competing_payment` | More than one payment claims an invoice, directly or through inferred candidates; do not assign automatically |
| `unmatched` | No eligible, unpaid, unreserved invoice in the inference index |

The first phase groups payment IDs. Duplicate checks use equality of validated records, including canonical amounts and dates. Exact duplicate rows are represented but additional copies are excluded. Conflicting duplicate references reserve the involved invoice(s). Invalid explicit references are diagnosed rather than retried as inferred matches. Valid explicit-reference matches take precedence over unreferenced candidates. Once explicit matches and conflicts are resolved, the inference index contains only available invoices, keyed by normalized customer and Decimal amount.

The inference phase first identifies all candidates against that fixed index, reserving every candidate of an ambiguous payment. Then it resolves unique candidates only if their invoice is neither reserved nor targeted by another payment. This two-phase procedure avoids a result changing merely because two competing input rows were swapped.

## Complexity

Invoices are grouped by normalized customer and amount, sorted by date; binary search gives eligible prefix counts. The strict method no longer scans the full cross-product: upper bound O(N log N + M log N), O(N+M) working memory (bounded candidate explanations). Graph preflight checks group payment/edge counts before materializing candidates. Hopcroft–Karp layers alternating paths, O(E√V) after sorting adjacency; SCCs and reachability classify forced edges in O(V+E). The small educational graph cap remains to avoid uncontrolled memory. An input size of 10,000 invoices and 10,000 equal payments has 100 million theoretical candidate edges; preflight holds these rather than constructing them.

## Invariants

1. No invoice is assigned to more than one payment; matched records always have exactly the invoice amount.
2. Every input payment gets a decision.
3. Payment-row amount total equals matched plus review plus duplicate-excluded amount.
4. Invoice register amount total equals matched plus outstanding amount.
5. Explicit-reference failures do not silently turn into inferred matches.

Review totals include all rows with a conflicting ID, so these totals describe uncertain statement records, not actual received funds. Duplicate-excluded value represents repeated rows that might falsely inflate total. Outstanding invoice value is not an overdue receivables calculation; payment due dates are not modeled.

## Tests

The suite exercises exact decimal handling, reference priority, case/space normalization, date filtering, duplicates/conflicts, ambiguity and competing payments, unsafe text escaping, malformed CSV rejection, and sample-report totals via the actual CLI. CI configuration checks two operating systems, but local verification happened with Python 3.12 on Linux and the sanitized release passed all 32 tests with Python 3.11 on Windows; CI is not claimed to be passing until a run is visible on GitHub.

## Optional graph strategy

Group eligible candidate edges by customer and exact amount after explicit-reference handling. Construct a maximum-cardinality matching using iterative Hopcroft–Karp. Direct unmatched edges from payment to invoice, matched edges from invoice to payment. A matched edge can be exchanged without reducing cardinality if it belongs to an alternating cycle (endpoints share a strongly connected component), or lies on a directed path from a free payment or toward a free invoice. SCCs and the two reachability traversals therefore identify forced edges in one graph analysis. The prior edge-removal algorithm remains in graph_oracle.py solely as a comparison/reference. This is established graph theory applied to reconciliation, not a novel mathematical invention.

The exhaustive unit test enumerates all legal assignments for 512 candidate graphs on three payments and three invoices. A separate 5,000 random 4×4 graph regression compares the optimized algorithm against the previous oracle. The benchmarking script measures three graph sizes and requires identical outputs.

A forced edge is forced only in the observed graph; incomplete source data or plausible false identifiers can still produce wrong suggestions. See stress-results.md. Never auto-post financial decisions.

