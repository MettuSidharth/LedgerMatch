"""Optional public-register evaluation; no raw records are saved to the repository.

Downloads pinned public CSVs from MoteML's match-payment-bench. Checks source
file hashes, anonymizes names/identifiers in memory, measures each 1:1 strategy
against the publisher's answer key, and saves aggregate counts only.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen

from ledgermatch import Invoice, Payment, customer_key, iso_date, money
from stress_benchmark import Label, measure

REPOSITORY = "https://huggingface.co/datasets/moteml/match-payment-bench"
REVISION = "cb5dd5b28bef0dd93d2651b36f9651042798582c"
BASE = f"{REPOSITORY}/resolve/{REVISION}/urbana/"
EXPECTED_SHA256 = {
    "payments.csv": "68e2bab16571f73a7562f8bfa88646ccc3576d066280a297fa69e0a3018be4df",
    "payments_bank.csv": "87a47a4b33508881f914913daba217ab730d71032a022cd611a9a8a33719c71c",
    "open_invoices.csv": "fa722f5aed94f5a16e9ae59d7d69304b0d865af58ab630f1d9a05fc658ef3c9b",
    "answer_key.csv": "8e3db0ce7b21dd3562d9f6f46b3e6b98e5b8f85fc770c8ed355486daa68e7381",
    "SOURCE.txt": "7ee877f82c983b55a14913da016f7ae0fb6f22cdd766e2595759208bb239a212",
}


def fetch(filename):
    with urlopen(BASE + filename, timeout=60) as response:
        raw = response.read(5_000_001)
    if len(raw) > 5_000_000 or hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256[filename]:
        raise ValueError(f"source checksum/size mismatch: {filename}")
    return filename, raw.decode("utf-8-sig")


def rows(data):
    return list(csv.DictReader(io.StringIO(data)))


def adapt(files):
    source_invoices = rows(files["open_invoices.csv"])
    source_payments = {variant: rows(files[variant]) for variant in ("payments.csv", "payments_bank.csv")}
    key = {row["payment_id"]: row for row in rows(files["answer_key.csv"])}
    names = {customer_key(r["vendor"]) for r in source_invoices}
    for payments in source_payments.values():
        names.update(customer_key(r["payee"]) for r in payments)
    customers = {name: f"C{i:04}" for i, name in enumerate(sorted(names))}
    invoice_ids = {row["invoice_id"]: f"I{i:04}" for i, row in enumerate(sorted(source_invoices, key=lambda r: r["invoice_id"]))}
    if len(invoice_ids) != len(source_invoices):
        raise ValueError("duplicate invoice IDs in public source")
    inv = []
    invoice_by_source = {}
    excluded_invoices = 0
    for row in source_invoices:
        try:
            i = Invoice(invoice_ids[row["invoice_id"]], customers[customer_key(row["vendor"])],
                        iso_date(row["invoice_date"]), money(row["amount"]))
        except ValueError:
            # Unsupported refunds or non-cent amounts cannot be loaded into a
            # positive, two-decimal one-currency matcher; count transparently.
            excluded_invoices += 1
            continue
        inv.append(i)
        invoice_by_source[row["invoice_id"]] = i
    payment_ids = {source_id: f"P{i:04}" for i, source_id in enumerate(sorted(key))}
    cases = {}
    for variant, source in source_payments.items():
        pay, labels, exclusions = [], [], Counter()
        for row in source:
            source_id = row["payment_id"]
            if source_id not in key:
                exclusions["missing_answer_key"] += 1
                continue
            try:
                amount_text = row["amount"]
                # The bank variant expresses outgoing payments as negative; normalize outflow magnitude.
                if variant == "payments_bank.csv" and amount_text.startswith("-"):
                    amount_text = amount_text[1:]
                p = Payment(payment_ids[source_id], "", customers[customer_key(row["payee"])],
                            iso_date(row["date"]), money(amount_text))
            except ValueError:
                exclusions["outside_positive_cent_amount_or_date_contract"] += 1
                continue
            ids = [item.strip() for item in key[source_id]["invoice_ids"].split(";") if item.strip()]
            if len(ids) != 1:
                label = Label("multiple_or_no_invoice_labels", None)
            elif ids[0] not in invoice_by_source:
                label = Label("label_invoice_unavailable", None)
            elif invoice_by_source[ids[0]].amount != p.amount:
                label = Label("full_amount_not_equal", None)
            else:
                label = Label("single_full_invoice", invoice_by_source[ids[0]].invoice_id)
            pay.append(p)
            labels.append(label)
        cases[variant] = (inv, pay, labels, dict(exclusions))
    return cases, {"source_invoice_rows": len(source_invoices), "excluded_invoice_rows": excluded_invoices,
                   "answer_key_rows": len(key)}


def run(files):
    cases, counts = adapt(files)
    result = {"source": REPOSITORY, "revision": REVISION,
              "subset": "urbana", "source_notice": files["SOURCE.txt"].strip(),
              "license": "publisher card: public-domain-and-cc-by; Urbana SOURCE.txt describes city register as public domain; credit MoteML and City of Urbana",
              "sha256": EXPECTED_SHA256, "counted_in_usd": True,
              "protocol": "batch matcher over all positive cent-valued records (bank outflow sign normalized); names/IDs anonymized in memory; multi-invoice answers are not one-to-one links; no source rows redistributed",
              "counts": counts, "variants": {}}
    # measure() defaults to INR for synthetic data; pass USD explicitly here.
    from statistics import median
    from time import perf_counter
    from ledgermatch import reconcile
    from stress_benchmark import evaluate
    for variant, (inv, pay, labels, excluded) in cases.items():
        scores = {"source_payment_rows": len(pay) + sum(excluded.values()), "excluded_payment_rows": excluded,
                  "invoice_rows": len(inv), "payment_rows": len(pay), "strategies": {}}
        for strategy in ("strict", "graph"):
            times = []
            for _ in range(3):
                start = perf_counter()
                decisions = reconcile(inv, pay, strategy, currency="USD").decisions
                times.append((perf_counter() - start) * 1000)
            scores["strategies"][strategy] = evaluate(decisions, labels)
            scores["strategies"][strategy]["median_elapsed_ms"] = round(median(times), 3)
        result["variants"][variant] = scores
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=Path("examples/public-register-benchmark.json"))
    args = ap.parse_args()
    with ThreadPoolExecutor(max_workers=5) as pool:
        files = dict(pool.map(fetch, EXPECTED_SHA256))
    result = run(files)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for variant, report in result["variants"].items():
        print(variant, {k: v["overall"] for k, v in report["strategies"].items()})
    print(f"Wrote aggregate output {args.out}; raw source rows not saved")


if __name__ == "__main__":
    main()
