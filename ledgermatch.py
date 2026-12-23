"""Reconcile fictional INR invoices and payments without guessing uncertain matches."""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from bisect import bisect_right
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from html import escape
from pathlib import Path

ZERO = Decimal("0.00")
MAX_GRAPH_PAYMENTS = 100
MAX_GRAPH_EDGES = 1000
MAX_REASON_CANDIDATES = 8
INVOICE_FIELDS = ("invoice_id", "customer", "invoice_date", "amount")
PAYMENT_FIELDS = ("payment_id", "reference", "customer", "payment_date", "amount")


@dataclass(frozen=True)
class Invoice:
    invoice_id: str
    customer: str
    invoice_date: date
    amount: Decimal


@dataclass(frozen=True)
class Payment:
    payment_id: str
    reference: str
    customer: str
    payment_date: date
    amount: Decimal


@dataclass(frozen=True)
class Decision:
    payment: Payment
    status: str
    invoice_id: str = ""
    reason: str = ""


@dataclass(frozen=True)
class Result:
    decisions: tuple[Decision, ...]
    unmatched_invoices: tuple[Invoice, ...]
    summary: dict[str, int | str]


class InputError(ValueError):
    """Input could not be validated; no reconciliation should take place."""


def money(value: str) -> Decimal:
    """Strict nonnegative INR decimal input; zero is invalid for this workflow."""
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", value):
        raise ValueError("amount must be a positive decimal with at most two places")
    # A bounded amount also prevents Decimal context rounding on fixture data.
    if len(value.split('.')[0]) > 12:
        raise ValueError("amount exceeds 12 whole-number digits")
    number = Decimal(value).quantize(Decimal("0.01"))
    if number <= ZERO:
        raise ValueError("amount must be greater than zero")
    return number


def clean(value: str | None) -> str:
    return (value or "").strip()


def customer_key(value: str) -> str:
    return " ".join(value.split()).casefold()


def iso_date(value: str) -> date:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("date must use YYYY-MM-DD")
    return date.fromisoformat(value)


def read_rows(path: Path, fields: tuple[str, ...]):
    # utf-8-sig makes CSVs exported from spreadsheet tools easier to use.
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or tuple(reader.fieldnames) != fields:
            raise InputError(f"{path}: expected CSV columns {', '.join(fields)} in that order")
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise InputError(f"{path}:{reader.line_num}: incorrect number of fields")
            yield reader.line_num, {k: clean(v) for k, v in row.items()}


def load_invoices(path: Path) -> list[Invoice]:
    invoices, seen = [], set()
    for line, row in read_rows(path, INVOICE_FIELDS):
        try:
            if not row['invoice_id'] or not row['customer']:
                raise ValueError("invoice ID and customer are required")
            if row['invoice_id'] in seen:
                raise ValueError(f"duplicate invoice ID {row['invoice_id']!r}")
            invoice = Invoice(row['invoice_id'], row['customer'], iso_date(row['invoice_date']), money(row['amount']))
        except ValueError as error:
            raise InputError(f"{path}:{line}: {error}") from error
        seen.add(invoice.invoice_id)
        invoices.append(invoice)
    return invoices


def load_payments(path: Path) -> list[Payment]:
    payments = []
    for line, row in read_rows(path, PAYMENT_FIELDS):
        try:
            if not row['payment_id'] or not row['customer']:
                raise ValueError("payment ID and customer are required")
            payments.append(Payment(row['payment_id'], row['reference'], row['customer'], iso_date(row['payment_date']), money(row['amount'])))
        except ValueError as error:
            raise InputError(f"{path}:{line}: {error}") from error
    return payments


def maximum_matching(edges: dict[int, list[str]], forbidden: tuple[int, str] | None = None) -> dict[int, str]:
    """Hopcroft-Karp matching: layered, iterative shortest augmenting paths."""
    adj = {left: sorted({right for right in rights if (left, right) != forbidden}) for left, rights in edges.items()}
    left_to_right, right_to_left = {}, {}
    while True:
        roots = [u for u in adj if u not in left_to_right]
        dist = dict.fromkeys(roots, 0)
        pending = deque(roots)
        shortest = float('inf')
        while pending:
            u = pending.popleft()
            if dist[u] >= shortest:
                continue
            for v in adj[u]:
                owner = right_to_left.get(v)
                if owner is None:
                    shortest = min(shortest, dist[u] + 1)
                elif owner not in dist:
                    dist[owner] = dist[u] + 1
                    pending.append(owner)
        if shortest == float('inf'):
            break
        next_edge = dict.fromkeys(adj, 0)
        for root in roots:
            if root in left_to_right or root not in dist:
                continue
            stack, path = [root], []
            while stack:
                u = stack[-1]
                for j in range(next_edge[u], len(adj[u])):
                    v = adj[u][j]
                    next_edge[u] = j + 1
                    owner = right_to_left.get(v)
                    if owner is None and dist[u] + 1 == shortest:
                        for left, right in zip(stack, [*path, v]):
                            left_to_right[left] = right
                            right_to_left[right] = left
                        stack.clear()
                        break
                    if owner is not None and dist.get(owner) == dist[u] + 1 and dist[owner] < shortest:
                        stack.append(owner)
                        path.append(v)
                        break
                else:
                    del dist[u]
                    stack.pop()
                    if path:
                        path.pop()
    return left_to_right


def forced_matching(edges: dict[int, list[str]]) -> dict[int, str]:
    """Classify forced edges using one matching, alternating paths and SCCs."""
    chosen = maximum_matching(edges)
    left_nodes = set(edges)
    right_nodes = {r for rights in edges.values() for r in rights}
    out = {node: [] for node in left_nodes | right_nodes}
    rev = {node: [] for node in out}
    for left, rights in edges.items():
        for right in rights:
            a, b = (right, left) if chosen.get(left) == right else (left, right)
            out[a].append(b)
            rev[b].append(a)
    def reachable(starts, graph):
        seen = set(starts)
        pending = deque(seen)
        while pending:
            for next_node in graph[pending.popleft()]:
                if next_node not in seen:
                    seen.add(next_node)
                    pending.append(next_node)
        return seen
    from_free_left = reachable(left_nodes - set(chosen), out)
    to_free_right = reachable(right_nodes - set(chosen.values()), rev)
    seen, order = set(), []
    for root in out:
        if root in seen:
            continue
        seen.add(root)
        stack = [(root, iter(out[root]))]
        while stack:
            node, neighbors = stack[-1]
            nxt = next(neighbors, None)
            if nxt is None:
                order.append(node)
                stack.pop()
            elif nxt not in seen:
                seen.add(nxt)
                stack.append((nxt, iter(out[nxt])))
    component = {}
    for root in reversed(order):
        if root in component:
            continue
        component[root] = root
        pending = [root]
        while pending:
            for nxt in rev[pending.pop()]:
                if nxt not in component:
                    component[nxt] = root
                    pending.append(nxt)
    return {left: right for left, right in chosen.items()
            if component[left] != component[right]
            and right not in from_free_left and left not in to_free_right}


def reconcile(invoices: list[Invoice], payments: list[Payment], strategy: str = "strict", *, currency: str = "INR") -> Result:
    """Reference-first one-to-one matching; any competing or ambiguous candidate needs review."""
    if strategy not in ("strict", "graph"):
        raise ValueError("invalid matching strategy")
    if currency not in ("INR", "USD"):
        raise ValueError("currency must be INR or USD; do not mix currencies in one file")
    by_invoice = {invoice.invoice_id: invoice for invoice in invoices}
    if len(by_invoice) != len(invoices):
        raise InputError("duplicate invoice IDs")
    by_payment: dict[str, list[int]] = defaultdict(list)
    for i, payment in enumerate(payments):
        by_payment[payment.payment_id].append(i)
    decisions: dict[int, Decision] = {}
    matched_ids: set[str] = set()
    # In the reference phase, multiple valid payments for one invoice are a
    # conflict. Reserve those invoices so a heuristic match cannot steal them.
    reserved_ids: set[str] = set()

    def decide(i: int, status: str, invoice_id: str = "", reason: str = "") -> None:
        decisions[i] = Decision(payments[i], status, invoice_id, reason)

    # Deduplicate exact copies; conflicting rows with one ID are all held.
    for indices in by_payment.values():
        if len(indices) < 2:
            continue
        if len({payments[i] for i in indices}) == 1:
            for i in indices[1:]:
                decide(i, "duplicate", reason="identical payment ID and fields; excluded from matching")
        else:
            for i in indices:
                decide(i, "conflicting_id", reason="same payment ID appears with different fields")
                if payments[i].reference in by_invoice:
                    reserved_ids.add(payments[i].reference)

    explicit: dict[str, list[int]] = defaultdict(list)
    for i, payment in enumerate(payments):
        if i in decisions or not payment.reference:
            continue
        invoice = by_invoice.get(payment.reference)
        if invoice is None:
            decide(i, "unknown_reference", reason="reference does not identify an invoice")
        elif customer_key(invoice.customer) != customer_key(payment.customer):
            decide(i, "customer_mismatch", invoice.invoice_id, "reference customer does not match")
        elif payment.payment_date < invoice.invoice_date:
            decide(i, "date_mismatch", invoice.invoice_id, "payment precedes invoice")
        elif payment.amount != invoice.amount:
            decide(i, "amount_mismatch", invoice.invoice_id, "reference amount differs from invoice")
        else:
            explicit[invoice.invoice_id].append(i)
    for invoice_id, candidates in explicit.items():
        if len(candidates) > 1 or invoice_id in reserved_ids:
            reserved_ids.add(invoice_id)
            for i in candidates:
                decide(i, "competing_payment", invoice_id, "multiple or conflicted referenced payments")
        else:
            decide(candidates[0], "matched_reference", invoice_id, "reference, customer, date and amount agree")
            matched_ids.add(invoice_id)

    # Index by customer and amount, then sort each bucket by date. All
    # eligible invoices form a prefix, so binary search counts candidates
    # without materializing an N x M edge list for dense customer groups.
    lookup: dict[tuple[str, Decimal], list[Invoice]] = defaultdict(list)
    for invoice in invoices:
        if invoice.invoice_id not in matched_ids and invoice.invoice_id not in reserved_ids:
            lookup[(customer_key(invoice.customer), invoice.amount)].append(invoice)
    dates = {}
    for key, bucket in lookup.items():
        bucket.sort(key=lambda invoice: (invoice.invoice_date, invoice.invoice_id))
        dates[key] = [invoice.invoice_date for invoice in bucket]
    groups: dict[tuple[str, Decimal], list[tuple[int, int]]] = defaultdict(list)
    for i, payment in enumerate(payments):
        if i in decisions:
            continue
        key = (customer_key(payment.customer), payment.amount)
        count = bisect_right(dates.get(key, []), payment.payment_date)
        if count == 0:
            decide(i, "unmatched", reason="no eligible unpaid invoice with the same customer and amount")
        else:
            groups[key].append((i, count))

    def sample_reason(bucket: list[Invoice], count: int) -> str:
        ids = sorted(invoice.invoice_id for invoice in bucket[:min(count, MAX_REASON_CANDIDATES)])
        detail = ", ".join(ids)
        return detail if count <= MAX_REASON_CANDIDATES else f"{detail} … ({count} eligible total)"

    for key, group in groups.items():
        bucket = lookup[key]
        if strategy == "graph":
            # Preflight graph size from prefix counts before allocating edges.
            # A 10,000 x 10,000 bucket has 100 million possible edges; the demo
            # must safely defer that entire bucket instead of building the graph.
            if len(group) > MAX_GRAPH_PAYMENTS or sum(count for _, count in group) > MAX_GRAPH_EDGES:
                for i, _ in group:
                    decide(i, "graph_limit", reason="candidate graph exceeds safe demo limits; manual review")
                continue
            edges = {i: [invoice.invoice_id for invoice in bucket[:count]] for i, count in group}
            forced = forced_matching(edges)
            for i, count in group:
                if i in forced:
                    invoice_id = forced[i]
                    decide(i, "matched_graph", invoice_id,
                           "edge occurs in every maximum-cardinality assignment under candidate rules")
                    matched_ids.add(invoice_id)
                else:
                    status = "ambiguous" if count > 1 else "competing_payment"
                    decide(i, status, reason="not uniquely forced by the candidate graph: " + sample_reason(bucket, count))
        else:
            # Every eligible prefix starts at the first invoice. A sole
            # candidate is safe by the strict rules only when no other
            # payment has a nonempty candidate prefix in this group.
            for i, count in group:
                if count > 1:
                    decide(i, "ambiguous", reason="multiple eligible invoices: " + sample_reason(bucket, count))
                elif len(group) != 1:
                    decide(i, "competing_payment", bucket[0].invoice_id, "invoice is a candidate for multiple payments")
                else:
                    invoice_id = bucket[0].invoice_id
                    decide(i, "matched_inferred", invoice_id, "unique customer, exact amount and eligible date")
                    matched_ids.add(invoice_id)
    ordered = tuple(decisions[i] for i in range(len(payments)))
    unmatched = tuple(invoice for invoice in invoices if invoice.invoice_id not in matched_ids)
    statuses = Counter(decision.status for decision in ordered)
    matched_amount = sum((d.payment.amount for d in ordered if d.status.startswith("matched_")), ZERO)
    duplicate_amount = sum((d.payment.amount for d in ordered if d.status == "duplicate"), ZERO)
    review_amount = sum((d.payment.amount for d in ordered if not d.status.startswith("matched_") and d.status != "duplicate"), ZERO)
    raw_amount = sum((payment.amount for payment in payments), ZERO)
    invoice_total = sum((invoice.amount for invoice in invoices), ZERO)
    outstanding = sum((invoice.amount for invoice in unmatched), ZERO)
    assert raw_amount == matched_amount + duplicate_amount + review_amount
    assert invoice_total == matched_amount + outstanding
    summary = {
        "strategy": strategy, "currency": currency, "invoices": len(invoices), "payment_rows": len(payments),
        "matched_invoices": len(matched_ids), "outstanding_invoices": len(unmatched),
        "review_rows": len(payments) - len(matched_ids) - statuses["duplicate"],
        "duplicate_rows": statuses["duplicate"], "raw_payment_total": f"{raw_amount:.2f}",
        "matched_total": f"{matched_amount:.2f}", "review_total": f"{review_amount:.2f}",
        "duplicate_total": f"{duplicate_amount:.2f}", "invoice_total": f"{invoice_total:.2f}",
        "outstanding_total": f"{outstanding:.2f}",
    }
    return Result(ordered, unmatched, summary)


def safe_cell(value: str) -> str:
    """Avoid interpreting untrusted text as formulas in spreadsheet exports."""
    return "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r", "\n")) else value


def write_reports(result: Result, output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    with (output / "payment_decisions.csv").open('w', newline='', encoding='utf-8-sig') as file:
        writer = csv.writer(file)
        writer.writerow(["payment_id", "reference", "customer", "payment_date", "amount", "status", "invoice_id", "reason"])
        for d in result.decisions:
            p = d.payment
            writer.writerow([safe_cell(p.payment_id), safe_cell(p.reference), safe_cell(p.customer), p.payment_date.isoformat(),
                             f"{p.amount:.2f}", d.status, safe_cell(d.invoice_id), safe_cell(d.reason)])
    with (output / "outstanding_invoices.csv").open('w', newline='', encoding='utf-8-sig') as file:
        writer = csv.writer(file)
        writer.writerow(INVOICE_FIELDS)
        for i in result.unmatched_invoices:
            writer.writerow([safe_cell(i.invoice_id), safe_cell(i.customer), i.invoice_date.isoformat(), f"{i.amount:.2f}"])
    (output / "summary.json").write_text(json.dumps(result.summary, indent=2) + '\n', encoding='utf-8')
    (output / "report.html").write_text(render_html(result), encoding='utf-8')


STATUS_LABELS = {
    "matched_reference": "Reference match", "matched_inferred": "Inferred match",
    "matched_graph": "Graph match", "graph_limit": "Graph limit",
    "duplicate": "Duplicate excluded", "conflicting_id": "Conflicting ID",
    "unknown_reference": "Unknown reference", "customer_mismatch": "Customer mismatch",
    "date_mismatch": "Date mismatch", "amount_mismatch": "Amount mismatch",
    "ambiguous": "Ambiguous", "competing_payment": "Competing payment",
    "unmatched": "No match",
}


def render_html(result: Result) -> str:
    def cash(value):
        symbol = {"INR": "₹", "USD": "$"}[str(result.summary["currency"])]
        return f"{symbol}{Decimal(str(value)):,.2f}"

    def row(values):
        return "<tr>" + "".join(f"<td>{escape(str(value))}</td>" for value in values) + "</tr>"

    def table(headers, rows, identity=""):
        return f"<div class='table'><table id='{identity}'><thead><tr>" + "".join(
            f"<th scope='col'>{escape(h)}</th>" for h in headers
        ) + "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>"

    s = result.summary
    decisions = []
    for i, d in enumerate(result.decisions, 1):
        p = d.payment
        group = "matched" if d.status.startswith("matched_") else "duplicate" if d.status == "duplicate" else "review"
        values = [i, p.payment_id, p.customer, p.payment_date, cash(p.amount), p.reference or "—", d.invoice_id or "—"]
        decisions.append(f"<tr data-group='{group}'>" + "".join(f"<td>{escape(str(v))}</td>" for v in values)
                         + f"<td><span class='pill {group}'>{escape(STATUS_LABELS[d.status])}</span></td>"
                         + f"<td>{escape(d.reason)}</td></tr>")
    outstanding = [row([i.invoice_id, i.customer, i.invoice_date, cash(i.amount)]) for i in result.unmatched_invoices]
    cards = [
        ("Matched", "matched_total", f"{s['matched_invoices']} invoices"),
        ("Needs review", "review_total", f"{s['review_rows']} payment rows"),
        ("Outstanding", "outstanding_total", f"{s['outstanding_invoices']} invoices"),
        ("Duplicate excluded", "duplicate_total", f"{s['duplicate_rows']} payment rows"),
    ]
    metrics = "".join(f"<article><span>{label}</span><strong>{cash(s[key])}</strong><small>{count}</small></article>"
                      for label, key, count in cards)
    groups = [("All rows", "all", s["payment_rows"]), ("Review", "review", s["review_rows"]),
              ("Matched", "matched", s["matched_invoices"]), ("Duplicates", "duplicate", s["duplicate_rows"])]
    filters = "".join(f"<button type='button' data-filter='{group}' aria-pressed='{'true' if group == 'all' else 'false'}'>{label} <b>{count}</b></button>"
                      for label, group, count in groups)
    counts = Counter(d.status for d in result.decisions if not d.status.startswith("matched_") and d.status != "duplicate")
    breakdown = "".join(f"<li><span>{STATUS_LABELS[status]}</span><strong>{count}</strong></li>"
                        for status, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))) or "<li>No review rows</li>"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>LedgerMatch | Reconciliation</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:#f4f7f5;color:#173a38;font:15px/1.5 system-ui,sans-serif}}main{{max-width:1250px;margin:auto;padding:40px 22px}}h1{{font-size:clamp(2.4rem,5vw,3.5rem);letter-spacing:-.055em;margin:.2rem 0}}h2{{margin:0 0 12px;font-size:1.25rem}}p{{color:#476260;margin:8px 0}}.label{{font-size:.75rem;letter-spacing:.16em;text-transform:uppercase;font-weight:700;color:#45736a}}.cards{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin:24px 0}}article,.panel{{background:#fff;border:1px solid #d1e1db;border-radius:14px;padding:18px}}article span,article small{{display:block;color:#506a66}}article strong{{font-size:clamp(1.15rem,2.3vw,1.75rem);display:block;overflow-wrap:anywhere;margin:5px 0}}.grid{{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:24px 0}}.identity{{font-size:.9rem;padding:12px 0;border-bottom:1px solid #e4ece8;overflow-wrap:anywhere}}.identity:last-child{{border:0}}.identity strong{{display:block;color:#173a38}}.breakdown{{padding:0;list-style:none;margin:0}}.breakdown li{{display:flex;justify-content:space-between;padding:6px 0;border-bottom:1px solid #eef2ef}}.controls{{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:14px 0}}button,input{{font:inherit;border:1px solid #b7ccc4;border-radius:8px;background:white;padding:8px 12px;color:#173a38}}button{{cursor:pointer}}button[aria-pressed=true]{{background:#214e41;color:white;border-color:#214e41}}button:focus-visible,input:focus-visible{{outline:3px solid #b7843e;outline-offset:2px}}input{{min-width:0;flex:1}}.table{{overflow:auto;border-radius:12px;border:1px solid #d1e1db;background:#fff}}table{{border-collapse:collapse;width:100%;min-width:650px}}td,th{{text-align:left;padding:11px 10px;border-bottom:1px solid #e3ece7;vertical-align:top}}th{{background:#e4eee9;font-size:.81rem;white-space:nowrap}}td{{font-size:.86rem}}tr:last-child td{{border-bottom:0}}tr[hidden]{{display:none}}.pill{{display:inline-block;font-size:.74rem;font-weight:700;padding:4px 8px;border-radius:5px;white-space:nowrap}}.matched{{background:#d9eee2;color:#165336}}.review{{background:#fbebd4;color:#754b12}}.duplicate{{background:#e9eaf0;color:#42485a}}.section{{margin-top:32px}}footer{{margin:36px 0;color:#476260}}@media(max-width:700px){{.cards{{grid-template-columns:repeat(2,minmax(0,1fr))}}.grid{{grid-template-columns:1fr}}article{{padding:12px}}main{{padding:22px 12px}}}}
</style></head><body><main>
<div class="label">Reconciliation workspace · {s["currency"]}</div><h1>LedgerMatch</h1><p>Audit-ready decision log. {s['matched_invoices']} of {s['invoices']} invoices matched; {s['review_rows']} payment rows require a human decision.</p>
<section class="cards" aria-label="Reconciliation totals">{metrics}</section>
<div class="grid"><section class="panel"><h2>Balance checks</h2><div class="identity"><strong>Invoice register balances</strong>{cash(s['invoice_total'])} = {cash(s['matched_total'])} matched + {cash(s['outstanding_total'])} outstanding</div><div class="identity"><strong>Payment row totals balance</strong>{cash(s['raw_payment_total'])} = {cash(s['matched_total'])} matched + {cash(s['review_total'])} review + {cash(s['duplicate_total'])} duplicate</div><p>These are arithmetic checks, not independent proof of bank settlement.</p></section><section class="panel"><h2>Review queue by reason</h2><ul class="breakdown">{breakdown}</ul></section></div>
<section class="section"><h2>Payment decisions</h2><p>Inspect original references and the reason for every decision. Row numbers are input order, excluding the CSV header.</p><div class="controls">{filters}<input id="search" aria-label="Search payment decisions" placeholder="Search customer, payment or reason"></div><p id="shown" role="status">Showing {s['payment_rows']} payment rows</p>
{table(['Row','Payment','Customer','Date','Amount','Reference','Candidate','Status','Reason'], decisions, 'decisions')}</section>
<section class="section"><h2>Outstanding invoices</h2>{table(['Invoice','Customer','Date','Amount'], outstanding, 'outstanding')}</section>
<footer>Reconciliation support only. No payment is sent or changed. Review totals include conflicting source rows.</footer></main>
<script>
const rows = [...document.querySelectorAll('#decisions tbody tr')];
const buttons = [...document.querySelectorAll('[data-filter]')];
const search = document.getElementById('search');
let active='all';
function update() {{
  let count=0;
  const query=search.value.trim().toLowerCase();
  for(const row of rows) {{
    const visible=(active==='all'||row.dataset.group===active) && row.textContent.toLowerCase().includes(query);
    row.hidden=!visible; if(visible) count++;
  }}
  document.getElementById('shown').textContent='Showing '+count+' of '+rows.length+' payment rows';
}}
for(const button of buttons) button.addEventListener('click',()=>{{
  active=button.dataset.filter;
  for(const other of buttons) other.setAttribute('aria-pressed',String(other===button));
  update();
}});
search.addEventListener('input',update);
</script></body></html>"""

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--invoices', type=Path, required=True, help='input invoices CSV')
    parser.add_argument('--payments', type=Path, required=True, help='input payments CSV')
    parser.add_argument('--strategy', choices=("strict", "graph"), default="strict", help="matching strategy")
    parser.add_argument('--currency', choices=("INR", "USD"), default="INR", help="one currency for the whole run; no conversion")
    parser.add_argument('--out', type=Path, required=True, help='directory for report outputs')
    args = parser.parse_args(argv)
    try:
        report_paths = { (args.out / f).resolve() for f in ('payment_decisions.csv','outstanding_invoices.csv','summary.json','report.html') }
        if report_paths.intersection({args.invoices.resolve(), args.payments.resolve()}):
            raise InputError('output report would overwrite an input CSV; choose a different --out')
        result = reconcile(load_invoices(args.invoices), load_payments(args.payments), args.strategy, currency=args.currency)
        write_reports(result, args.out)
    except (OSError, UnicodeError, csv.Error, InputError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result.summary, indent=2))
    print(f"Reports written to {args.out.resolve()}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
