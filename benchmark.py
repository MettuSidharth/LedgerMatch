"""Reproducible, labelled synthetic benchmark; not production measurements."""
from datetime import date, timedelta
from decimal import Decimal
import json
import random
from time import perf_counter
from ledgermatch import Invoice, Payment, reconcile

DAY = date(2026, 12, 1)
AMOUNT = Decimal("950.00")

def fixtures():
    rng = random.Random(42)
    for n in range(1, 61):
        customer = f"Fictional business {n}"
        invoices = [Invoice(f"I{n}-{i}", customer, DAY + timedelta(days=i), AMOUNT) for i in range(2)]
        prefix = f"P{n}"
        if n <= 20:
            # Early payment can match only first invoice; second can match either.
            kind = "date_constrained"
            days = [DAY, DAY + timedelta(days=1)]
        elif n <= 40:
            # Both assignments satisfy constraints. Truth exists but is not observable.
            kind = "ambiguous"
            days = [DAY + timedelta(days=1)] * 2
        else:
            kind = "explicit"
            days = [DAY + timedelta(days=1)] * 2
        payments = [Payment(f"{prefix}-{i}", invoices[i].invoice_id if kind == "explicit" else "",
                            customer, days[i], AMOUNT) for i in range(2)]
        truth = {payments[i].payment_id: invoices[i].invoice_id for i in range(2)}
        rng.shuffle(payments)
        yield kind, invoices, payments, truth

def run():
    report = {}
    for strategy in ("strict", "graph"):
        results = {}
        start = perf_counter()
        for kind, inv, pay, truth in fixtures():
            score = results.setdefault(kind, {"correct": 0, "wrong": 0, "held": 0})
            for d in reconcile(inv, pay, strategy).decisions:
                if not d.status.startswith("matched_"):
                    score["held"] += 1
                elif d.invoice_id == truth[d.payment.payment_id]:
                    score["correct"] += 1
                else:
                    score["wrong"] += 1
        report[strategy] = {"cases": results, "elapsed_ms": round((perf_counter()-start)*1000, 3)}
    return report

if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
