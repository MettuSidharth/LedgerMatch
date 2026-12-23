import json
import threading
import unittest
from copy import deepcopy
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

from demo_server import Handler, PRESETS, run_demo
from ledgermatch import reconcile
from demo_server import parse_rows


def payload(name):
    p = PRESETS[name]
    return {"preset": name, "invoices": deepcopy(p["invoices"]), "payments": deepcopy(p["payments"])}


class DemoTests(unittest.TestCase):
    def test_chain_real_engine_and_diagram(self):
        p = payload("chain")
        output = run_demo(p)
        inv, pay = parse_rows(p)
        for key in ("strict", "graph"):
            self.assertEqual(output["strategies"][key]["summary"], reconcile(inv, pay, key).summary)
        self.assertEqual(output["strategies"]["strict"]["summary"]["matched_invoices"], 0)
        self.assertEqual(output["strategies"]["graph"]["summary"]["matched_invoices"], 3)
        self.assertEqual(output["strategies"]["graph"]["scores"]["correct_links"], 3)
        self.assertEqual(len(output["edges"]), 6)
        self.assertTrue(output["truth_known"])

    def test_ambiguity_and_edit_disables_accuracy(self):
        p = payload("ambiguous")
        output = run_demo(p)
        self.assertEqual(output["strategies"]["graph"]["summary"]["matched_invoices"], 0)
        self.assertEqual(output["strategies"]["graph"]["scores"]["held_true_links"], 2)
        p["payments"][0]["amount"] = "101.00"
        output = run_demo(p)
        self.assertFalse(output["truth_known"])
        self.assertIsNone(output["truth"])
        self.assertIsNone(output["strategies"]["graph"]["scores"])

    def test_knowingly_wrong_input(self):
        for preset in ("plausible_wrong", "partial_collision"):
            result = run_demo(payload(preset))
            self.assertEqual(result["strategies"]["strict"]["scores"]["wrong_links"], 1)
            self.assertEqual(result["strategies"]["graph"]["scores"]["wrong_links"], 1)

    def test_dirty_rows_excluded_and_invalid_reference_visible(self):
        output = run_demo(payload("exceptions"))
        self.assertEqual(output["strategies"]["strict"]["summary"]["duplicate_rows"], 1)
        self.assertFalse(any(e["payment_row"] == 1 for e in output["edges"]))
        self.assertTrue(any(e["kind"] == "rejected_reference" for e in output["edges"]))

    def test_reference_reserved_matches(self):
        output = run_demo(payload("reference"))
        self.assertNotIn({"payment_row": 0, "invoice_id": "I1", "kind": "inferred"}, output["edges"])
        self.assertIn({"payment_row": 0, "invoice_id": "I2", "kind": "inferred"}, output["edges"])

    def test_validation(self):
        p = payload("chain")
        p["invoices"][0]["amount"] = "NaN"
        with self.assertRaises(ValueError):
            run_demo(p)
        p = payload("chain")
        p["invoices"].extend([p["invoices"][0]] * 25)
        with self.assertRaises(ValueError):
            run_demo(p)

    def test_local_http_api(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            try:
                conn.request("GET", "/")
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                self.assertIn(b"Candidate network", response.read())
                conn.request("GET", "/api/presets")
                response = conn.getresponse()
                data = json.loads(response.read())
                self.assertEqual(response.status, 200)
                self.assertNotIn("truth", data["chain"])
                conn.request("POST", "/api/run", json.dumps(payload("chain")), {"Content-Type": "application/json"})
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(json.loads(response.read())["strategies"]["graph"]["scores"]["correct_links"], 3)
                conn.request("POST", "/api/run", "{}", {"Content-Type": "application/json"})
                response = conn.getresponse()
                self.assertEqual(response.status, 400)
                response.read()
                conn.request("POST", "/api/run", "{}", {"Content-Type": "application/json", "Origin": "http://example.invalid"})
                response = conn.getresponse()
                self.assertEqual(response.status, 403)
                response.read()
                conn.request("GET", "/api/presets", headers={"Host": "example.invalid"})
                response = conn.getresponse()
                self.assertEqual(response.status, 403)
                response.read()
            finally:
                conn.close()
                server.shutdown()
                t.join(timeout=3)
                self.assertFalse(t.is_alive())


if __name__ == "__main__":
    unittest.main()
