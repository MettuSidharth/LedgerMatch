"""Local teaching sandbox for LedgerMatch; no data storage or external calls."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ledgermatch import Invoice, Payment, reconcile, iso_date, money, customer_key

PORT = 8765
MAX_ROWS = 24
MAX_BYTES = 128 * 1024
BASE = Path(__file__).resolve().parent


def iv(i, amount="100.00", day="2026-12-01", customer="Fictional Cafe"):
    return {"invoice_id": i, "customer": customer, "invoice_date": day, "amount": amount}


def pay(i, amount="100.00", day="2026-12-02", ref="", customer="Fictional Cafe"):
    return {"payment_id": i, "reference": ref, "customer": customer, "payment_date": day, "amount": amount}


PRESETS = {
    "chain": {
        "title": "01 / Date-constrained chain",
        "description": "P1 cannot pay a future invoice. P2 can pay either invoice, but choosing I1 would leave P1 unmatched. Graph matching unlocks the forced assignment; strict abstains.",
        "invoices": [iv("I1"), iv("I2", day="2026-12-02"), iv("I3", day="2026-12-03")],
        "payments": [pay("P1", day="2026-12-01"), pay("P2", day="2026-12-02"), pay("P3", day="2026-12-03")],
        "truth": ["I1", "I2", "I3"],
    },
    "ambiguous": {
        "title": "02 / Equally plausible matches",
        "description": "Both payments are compatible with both invoices. Two equally large assignments exist, so neither algorithm may choose an arbitrary one. Hidden truth is known only because the preset is synthetic.",
        "invoices": [iv("I1"), iv("I2")], "payments": [pay("P1"), pay("P2")], "truth": ["I1", "I2"],
    },
    "reference": {
        "title": "03 / Reference wins",
        "description": "Even if the inferred payment appears first, a valid explicit reference claims I1 before inference. The remaining payment cannot steal that invoice.",
        "invoices": [iv("I1"), iv("I2")], "payments": [pay("P1"), pay("P2", ref="I1")], "truth": ["I2", "I1"],
    },
    "exceptions": {
        "title": "04 / Dirty statement",
        "description": "An exact repeated row is excluded. A short pay, unknown reference and unmatched customer need human review. No invoice is marked paid twice.",
        "invoices": [iv("I1"), iv("I2", "150.00"), iv("I3", "110.00")],
        "payments": [pay("P1", ref="I1"), pay("P1", ref="I1"), pay("P2", "149.00", ref="I2"),
                     pay("P3", "110.00", ref="missing"), pay("P4", "220.00", customer="Fictional Books")],
        "truth": ["I1", None, None, "I3", None],
    },
    "plausible_wrong": {
        "title": "05 / A plausible wrong link",
        "description": "Both invoices look identical. The supplied reference points to I2, but the synthetic ground truth is I1. Both algorithms propose the wrong link despite passing all fields. Rules cannot recover information that is absent.",
        "invoices": [iv("I1"), iv("I2")], "payments": [pay("P1", ref="I2")], "truth": ["I1"],
    },
    "partial_collision": {
        "title": "06 / Partial payment collision",
        "description": "P1 is secretly a partial payment of I2, but its amount exactly equals I1. Both algorithms propose I1. This is a limitation of exact one-to-one matching, not evidence of a full settlement.",
        "invoices": [iv("I1"), iv("I2", "150.00")], "payments": [pay("P1")], "truth": [None],
    },
}


def field(row, key, *, optional=False):
    value = row.get(key)
    if not isinstance(value, str) or len(value) > 100 or (not optional and not value.strip()):
        raise ValueError(f"{key} must be {'a' if optional else 'a non-empty'} string (max 100 characters)")
    return value.strip()


def parse_rows(payload):
    if not isinstance(payload, dict):
        raise ValueError("expected a JSON object")
    if not isinstance(payload.get("invoices"), list) or not isinstance(payload.get("payments"), list):
        raise ValueError("expected invoice and payment lists")
    if len(payload["invoices"]) > MAX_ROWS or len(payload["payments"]) > MAX_ROWS:
        raise ValueError(f"demo supports at most {MAX_ROWS} invoices and {MAX_ROWS} payments")
    invoices, payments = [], []
    for n, row in enumerate(payload["invoices"], 1):
        try:
            if not isinstance(row, dict):
                raise ValueError("expected row object")
            invoices.append(Invoice(field(row, "invoice_id"), field(row, "customer"),
                                    iso_date(field(row, "invoice_date")), money(field(row, "amount"))))
        except ValueError as exc:
            raise ValueError(f"Invoice row {n}: {exc}") from exc
    for n, row in enumerate(payload["payments"], 1):
        try:
            if not isinstance(row, dict):
                raise ValueError("expected row object")
            payments.append(Payment(field(row, "payment_id"), field(row, "reference", optional=True),
                                    field(row, "customer"), iso_date(field(row, "payment_date")),
                                    money(field(row, "amount"))))
        except ValueError as exc:
            raise ValueError(f"Payment row {n}: {exc}") from exc
    return invoices, payments


def candidate_edges(invoices, payments, strict):
    """Display the actual reference-first candidate constraints for both strategies."""
    by_id = {invoice.invoice_id: invoice for invoice in invoices}
    blocked = set()
    for decision in strict.decisions:
        if decision.status == "matched_reference" or (
            decision.payment.reference and decision.status == "competing_payment"
        ):
            blocked.add(decision.invoice_id)
        elif decision.status == "conflicting_id":
            blocked.add(decision.payment.reference)
    edges = []
    for row, (payment, decision) in enumerate(zip(payments, strict.decisions)):
        if decision.status in ("duplicate", "conflicting_id"):
            continue
        choices = (by_id.get(payment.reference),) if payment.reference else invoices
        for invoice in choices:
            if invoice is None:
                continue
            valid = (customer_key(invoice.customer) == customer_key(payment.customer)
                     and payment.amount == invoice.amount
                     and invoice.invoice_date <= payment.payment_date)
            if payment.reference:
                # An invalid existing reference is an attempted link, not a candidate.
                edges.append({"payment_row": row, "invoice_id": invoice.invoice_id,
                              "kind": "reference" if valid else "rejected_reference"})
            elif valid and invoice.invoice_id not in blocked:
                edges.append({"payment_row": row, "invoice_id": invoice.invoice_id, "kind": "inferred"})
    return edges


def run_demo(payload):
    invoices, payments = parse_rows(payload)
    results = {strategy: reconcile(invoices, payments, strategy) for strategy in ("strict", "graph")}
    preset = PRESETS.get(payload.get("preset"), {}) if isinstance(payload.get("preset"), str) else {}
    # Truth can be scored only if the actual input rows still exactly equal a preset.
    known = bool(preset and payload["invoices"] == preset["invoices"] and payload["payments"] == preset["payments"])
    truth = preset["truth"] if known else None
    output = {"edges": candidate_edges(invoices, payments, results["strict"]), "truth_known": known,
              "truth": truth, "strategies": {}}
    for strategy, result in results.items():
        rows = []
        scores = {"correct_links": 0, "wrong_links": 0, "held_true_links": 0, "held_no_full_link": 0} if known else None
        for idx, d in enumerate(result.decisions):
            proposed = d.invoice_id if d.status.startswith("matched_") else None
            verdict = None
            if known:
                verdict = ("correct_links" if proposed == truth[idx] else "wrong_links") if proposed else (
                    "held_true_links" if truth[idx] else "held_no_full_link")
                scores[verdict] += 1
            rows.append({"row": idx, "payment_id": d.payment.payment_id, "status": d.status,
                         "invoice_id": d.invoice_id, "proposed": proposed, "reason": d.reason,
                         "verdict": verdict})
        output["strategies"][strategy] = {"summary": result.summary, "decisions": rows, "scores": scores}
    return output


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # Do not record entered data.

    def reply(self, status, data, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def json_reply(self, status, value):
        self.reply(status, json.dumps(value, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def permitted(self):
        port = self.server.server_port
        hosts = (f"127.0.0.1:{port}", f"localhost:{port}")
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        return host in hosts and (origin is None or origin == f"http://{host}")

    def do_GET(self):
        if not self.permitted():
            self.json_reply(403, {"error": "local access only"})
            return
        if self.path == "/":
            self.reply(200, (BASE / "demo.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/api/presets":
            # Do not provide answer labels as request inputs; results expose truth only for exact presets.
            self.json_reply(200, {k: {f: v for f, v in preset.items() if f != "truth"} for k, preset in PRESETS.items()})
        else:
            self.json_reply(404, {"error": "route not found"})

    def do_POST(self):
        if not self.permitted():
            self.json_reply(403, {"error": "local access only"})
            return
        if self.path != "/api/run":
            self.json_reply(404, {"error": "route not found"})
            return
        if self.headers.get_content_type() != "application/json":
            self.json_reply(415, {"error": "JSON required"})
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 < length <= MAX_BYTES:
                raise ValueError("invalid request length")
            payload = json.loads(self.rfile.read(length))
            self.json_reply(200, run_demo(payload))
        except (ValueError, UnicodeError) as exc:
            self.json_reply(400, {"error": str(exc)})


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=PORT)
    args = ap.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"LedgerMatch learning workspace: http://127.0.0.1:{server.server_port}/\nCtrl+C to stop.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
