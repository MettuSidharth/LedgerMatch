"""Seeded adversarial reconciliation benchmark with a separate truth file.

All names and records generated here are fictional. Labels describe the intended
full-payment invoice (or blank for no admissible full link), not proof that the
visible fields suffice to infer it. No external dependencies.
"""
from __future__ import annotations

import argparse
import csv
import json
import platform
import random
import statistics
from collections import defaultdict, Counter
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from time import perf_counter

from ledgermatch import Invoice, Payment, reconcile, INVOICE_FIELDS, PAYMENT_FIELDS

DAY = date(2026, 12, 1)
DEV_SEED, HOLDOUT_SEED = 20261223, 20261224
SCENARIOS = (
    "explicit_clean", "missing_reference", "date_chain", "symmetric_ambiguity",
    "unknown_reference", "incorrect_reference", "plausible_wrong_reference",
    "missing_invoice", "missing_invoice_collision", "partial_referenced",
    "partial_unreferenced", "partial_collision", "exact_duplicate", "conflicting_id",
    "customer_noise", "future_invoice", "competing_payments", "mixed_reference_chain",
    "unreferenced_overpayment", "explicit_wrong_customer",
)


@dataclass(frozen=True)
class Label:
    scenario: str
    intended_invoice: str | None


def generate(groups: int, seed: int):
    rng = random.Random(seed)
    inv: list[Invoice] = []
    rows: list[tuple[Payment, Label]] = []
    for n in range(groups):
        kind = SCENARIOS[n % len(SCENARIOS)]
        # Dedicated customer bucket keeps scenario labels meaningful while
        # retaining realistic same-customer/same-amount collisions within it.
        customer = f"Fictional Account {n:05}"
        start = DAY + timedelta(days=rng.randrange(0, 45))
        amount = Decimal(rng.randrange(100, 2_000_000)) / 100
        amount = max(amount, Decimal("10.00"))
        prefix = f"I{n:05}"
        pfx = f"P{n:05}"

        def invoice(j, amt=amount, offset=0, name=customer):
            obj = Invoice(f"{prefix}-{j}", name, start + timedelta(days=offset), amt)
            inv.append(obj)
            return obj.invoice_id

        def payment(j, intended=None, ref="", amt=amount, offset=10, name=customer):
            obj = Payment(f"{pfx}-{j}", ref, name, start + timedelta(days=offset), amt)
            rows.append((obj, Label(kind, intended)))
            return obj

        if kind == "explicit_clean":
            a = invoice(0)
            payment(0, a, a)
        elif kind == "missing_reference":
            a = invoice(0)
            payment(0, a)
        elif kind == "date_chain":
            for j in range(rng.randrange(2, 7)):
                a = invoice(j, offset=j)
                payment(j, a, offset=j)
        elif kind == "symmetric_ambiguity":
            count = rng.randrange(2, 8)
            ids = [invoice(j) for j in range(count)]
            rng.shuffle(ids)
            for j, a in enumerate(ids):
                payment(j, a)
        elif kind == "unknown_reference":
            a = invoice(0)
            payment(0, a, f"{prefix}-not-found")
        elif kind == "incorrect_reference":
            a = invoice(0)
            b = invoice(1, amount + Decimal("0.01"))
            payment(0, a, b)
        elif kind == "plausible_wrong_reference":
            a, b = invoice(0), invoice(1)
            payment(0, a, b)
        elif kind == "missing_invoice":
            payment(0)
        elif kind == "missing_invoice_collision":
            invoice(0)  # a different invoice happens to look identical
            payment(0)
        elif kind == "partial_referenced":
            a = invoice(0)
            payment(0, ref=a, amt=amount - Decimal("0.01"))
        elif kind == "partial_unreferenced":
            invoice(0)
            payment(0, amt=amount - Decimal("0.01"))
        elif kind == "partial_collision":
            invoice(0, amount + Decimal("0.01"))
            invoice(1, amount)
            payment(0)  # a short pay of I0, exactly equals I1; no full link
        elif kind == "exact_duplicate":
            a = invoice(0)
            obj = payment(0, a, a)
            rows.append((obj, Label(kind, a)))  # assigned first occurrence after shuffle
        elif kind == "conflicting_id":
            a = invoice(0)
            payment(0, ref=a)
            payment(0, ref=a, amt=amount + Decimal("0.01"))
        elif kind == "customer_noise":
            a = invoice(0)
            payment(0, a, name=customer.lower().replace(" ", "  "))
            # Real typo on a separately identifiable amount; expected to hold.
            b = invoice(1, amount + Decimal("0.01"))
            payment(1, b, amt=amount + Decimal("0.01"), name=customer.replace("Account", "Acount"))
        elif kind == "future_invoice":
            a = invoice(0, offset=10)
            payment(0, a, offset=9)
        elif kind == "competing_payments":
            a = invoice(0)
            payment(0, a)
            payment(1)  # unknown payment also looks like a full settlement
        elif kind == "mixed_reference_chain":
            a, b, c = [invoice(j, offset=j) for j in range(3)]
            payment(0, a, a, offset=9)
            payment(1, b, offset=1)
            payment(2, c, offset=2)
        elif kind == "unreferenced_overpayment":
            invoice(0)
            payment(0, amt=amount + Decimal("0.05"))
        elif kind == "explicit_wrong_customer":
            a = invoice(0)
            payment(0, a, a, name=customer + " Alias")
    rng.shuffle(inv)
    rng.shuffle(rows)
    seen = set()
    labels = []
    payments = []
    for p, label in rows:
        payments.append(p)
        if label.scenario == "exact_duplicate" and p.payment_id in seen:
            label = Label(label.scenario, None)
        seen.add(p.payment_id)
        labels.append(label)
    return inv, payments, labels


def dense(count: int, seed=HOLDOUT_SEED):
    rng = random.Random(seed)
    invoices = [Invoice(f"ID-{i:06}", "Fictional Dense Bucket", DAY, Decimal("18.00")) for i in range(count)]
    truth = list(invoices)
    rng.shuffle(truth)
    payments = [Payment(f"PD-{i:06}", "", truth[i].customer, DAY, truth[i].amount) for i in range(count)]
    return invoices, payments, [Label("dense_ambiguous", item.invoice_id) for item in truth]


def evaluate(decisions, labels, *, reference_only=False):
    by_kind = defaultdict(Counter)
    statuses = Counter()
    if len(decisions) != len(labels):
        raise ValueError("decisions and row labels do not align")
    for decision, label in zip(decisions, labels):
        matched = decision.status.startswith("matched_") and (not reference_only or decision.status == "matched_reference")
        counts = by_kind[label.scenario]
        counts["rows"] += 1
        statuses[decision.status if not reference_only else decision.status if matched else "held"] += 1
        if matched:
            if decision.invoice_id == label.intended_invoice:
                counts["correct_link"] += 1
            else:
                counts["wrong_link"] += 1
        elif label.intended_invoice:
            counts["held_true_link"] += 1
        else:
            counts["held_no_full_link"] += 1
        if label.intended_invoice:
            counts["full_link_labels"] += 1
    aggregate = Counter()
    for bucket in by_kind.values():
        aggregate.update(bucket)

    def metrics(c):
        correct = c["correct_link"]
        wrong = c["wrong_link"]
        matched = correct + wrong
        rows = c["rows"]
        keys = ["rows", "full_link_labels", "correct_link", "wrong_link", "held_true_link", "held_no_full_link"]
        return {**{k: c[k] for k in keys},
                "precision": round(correct / matched, 5) if matched else None,
                "link_recall": round(correct / c["full_link_labels"], 5) if c["full_link_labels"] else None,
                "coverage": round(matched / rows, 5) if rows else None}
    return {"overall": metrics(aggregate), "by_scenario": {k: metrics(by_kind[k]) for k in sorted(by_kind)},
            "decision_statuses": dict(sorted(statuses.items()))}


def measure(inv, pay, labels, repeats=3):
    result = {}
    for strategy in ("strict", "graph"):
        samples = []
        for _ in range(repeats):
            start = perf_counter()
            r = reconcile(inv, pay, strategy)
            samples.append((perf_counter() - start) * 1000)
        result[strategy] = evaluate(r.decisions, labels)
        result[strategy]["median_elapsed_ms"] = round(statistics.median(samples), 3)
        result[strategy]["elapsed_samples_ms"] = [round(x, 3) for x in samples]
        result[strategy]["median_rows_per_second"] = round(len(pay) * 1000 / statistics.median(samples))
        if strategy == "strict":
            result["reference_only"] = evaluate(r.decisions, labels, reference_only=True)
    return {"invoices": len(inv), "payment_rows": len(pay), "strategies": result}


def write_holdout(folder: Path, case):
    inv, pay, labels = case
    folder.mkdir(parents=True, exist_ok=True)
    for filename, fields, rows in (("invoices.csv", INVOICE_FIELDS, inv), ("payments.csv", PAYMENT_FIELDS, pay)):
        with (folder / filename).open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(fields)
            for obj in rows:
                w.writerow([getattr(obj, field) for field in fields])
    with (folder / "labels.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["row_number", "payment_id", "scenario", "intended_full_invoice_id"])
        for i, (p, label) in enumerate(zip(pay, labels), 1):
            w.writerow([i, p.payment_id, label.scenario, label.intended_invoice or ""])


def run(groups, dense_sizes, repeats=3):
    report = {"source": "deterministic fictional data; no private records", "python": platform.python_version(),
              "platform": platform.platform(), "repeats": repeats,
              "development": {"seed": DEV_SEED, **measure(*generate(200, DEV_SEED), repeats=repeats)},
              "heldout": {"seed": HOLDOUT_SEED, **measure(*generate(200, HOLDOUT_SEED), repeats=repeats)},
              "scale": [], "dense_worst_case": []}
    for n in groups:
        report["scale"].append({"groups": n, "seed": HOLDOUT_SEED, **measure(*generate(n, HOLDOUT_SEED), repeats=repeats)})
    for n in dense_sizes:
        report["dense_worst_case"].append({"bucket_size": n, "candidate_edges": n*n, **measure(*dense(n), repeats=repeats)})
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--groups", nargs="+", type=int, default=[100, 1000, 5000])
    parser.add_argument("--dense", nargs="+", type=int, default=[50, 1000, 10000])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--out", type=Path, default=Path("examples/stress-benchmark.json"))
    parser.add_argument("--write-holdout", type=Path, help="optional CSV export of the 200-group held-out set")
    args = parser.parse_args()
    if min(*args.groups, *args.dense, args.repeats) < 1:
        parser.error("sizes and repetitions must be positive")
    report = run(args.groups, args.dense, args.repeats)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.write_holdout:
        write_holdout(args.write_holdout, generate(200, HOLDOUT_SEED))
    for part in ("development", "heldout"):
        print(part, json.dumps({strategy: stats['overall'] for strategy, stats in report[part]['strategies'].items()}))
    for item in report["dense_worst_case"]:
        print("dense", item["bucket_size"], {k: v.get("median_elapsed_ms") for k, v in item["strategies"].items()})
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
