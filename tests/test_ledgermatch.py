import csv
import json
import random
import itertools
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from datetime import date
from decimal import Decimal
from pathlib import Path

from ledgermatch import Invoice, Payment, InputError, load_invoices, money, reconcile, render_html, write_reports, forced_matching

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 12, 10)


def invoice(identity='I1', customer='River Books', amount='10.10', day=DAY):
    return Invoice(identity, customer, day, money(amount))


def payment(identity='P1', reference='', customer='River Books', amount='10.10', day=DAY):
    return Payment(identity, reference, customer, day, money(amount))


class ReconciliationTests(unittest.TestCase):
    def test_money_is_exact_and_validated(self):
        self.assertEqual(money('0.10') + money('0.20'), Decimal('0.30'))
        for invalid in ('0', '-5', '1.001', '1e2', 'NaN', '', '1000000000000'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                money(invalid)

    def test_reference_has_priority_even_if_inferred_payment_is_first(self):
        result = reconcile([invoice()], [payment('p1'), payment('p2', 'I1')])
        self.assertEqual([d.status for d in result.decisions], ['unmatched', 'matched_reference'])

    def test_single_inferred_match_normalizes_customer(self):
        result = reconcile([invoice()], [payment(customer=' RIVER   BOOKS ')])
        self.assertEqual(result.decisions[0].status, 'matched_inferred')
        self.assertEqual(result.summary['matched_total'], '10.10')

    def test_same_amount_multiple_invoices_stays_ambiguous(self):
        result = reconcile([invoice(), invoice('I2')], [payment()])
        self.assertEqual(result.decisions[0].status, 'ambiguous')
        self.assertEqual(len(result.unmatched_invoices), 2)

    def test_multiple_payments_compete_for_one_invoice_no_greedy_matching(self):
        for ref in ('', 'I1'):
            with self.subTest(reference=ref):
                result = reconcile([invoice()], [payment('p1', ref), payment('p2', ref)])
                self.assertEqual([d.status for d in result.decisions], ['competing_payment'] * 2)

    def test_ambiguous_candidate_reserves_invoice_against_unique_inferred(self):
        old = date(2026, 12, 1)
        inv = [invoice('I1', day=old), invoice('I2', day=DAY)]
        result = reconcile(inv, [payment('P1', day=old), payment('P2')])
        self.assertEqual([d.status for d in result.decisions], ['competing_payment', 'ambiguous'])
        self.assertEqual(result.summary['matched_invoices'], 0)

    def test_duplicate_records_not_counted_twice(self):
        p = payment(reference='I1')
        result = reconcile([invoice()], [p, p])
        self.assertEqual([d.status for d in result.decisions], ['matched_reference', 'duplicate'])
        self.assertEqual(result.summary['raw_payment_total'], '20.20')
        self.assertEqual(result.summary['duplicate_total'], '10.10')

    def test_conflicting_duplicate_blocks_valid_reference(self):
        result = reconcile([invoice()], [payment('P1', 'I1'), payment('P1', 'I1', amount='11.10'), payment('P2', 'I1')])
        self.assertEqual([d.status for d in result.decisions], ['conflicting_id', 'conflicting_id', 'competing_payment'])
        self.assertEqual(result.summary['outstanding_invoices'], 1)

    def test_invalid_reference_never_falls_back_to_customer_amount(self):
        cases = [('unknown_reference', payment(reference='I8')), ('customer_mismatch', payment(reference='I1', customer='Other')), ('amount_mismatch', payment(reference='I1', amount='12')), ('date_mismatch', payment(reference='I1', day=date(2026,12,1)))]
        for label, p in cases:
            with self.subTest(label=label):
                self.assertEqual(reconcile([invoice()], [p]).decisions[0].status, label)

    def test_earlier_payment_not_inferred(self):
        self.assertEqual(reconcile([invoice()], [payment(day=date(2026,12,1))]).decisions[0].status, 'unmatched')

    def test_no_invoice_id_duplicates(self):
        with self.assertRaises(InputError):
            reconcile([invoice(), invoice()], [])

    def test_output_escapes_html_and_csv_formula_prefix(self):
        p = payment(identity='=SUM(1,2)', customer='<script>alert(1)</script>')
        result = reconcile([], [p])
        html = render_html(result)
        self.assertNotIn('<script>alert', html)
        self.assertIn('&lt;script&gt;', html)
        with tempfile.TemporaryDirectory() as temp:
            write_reports(result, Path(temp))
            with (Path(temp) / 'payment_decisions.csv').open(encoding='utf-8-sig', newline='') as file:
                self.assertEqual(next(csv.DictReader(file))['payment_id'], "'=SUM(1,2)")

    def test_invalid_input_fails_before_creating_reports(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            invalid = base / 'bad.csv'
            invalid.write_text('invoice_id,customer,invoice_date,amount\nI1,Books,2026-01-01,1.001\n', encoding='utf-8')
            completed = subprocess.run([sys.executable, str(ROOT/'ledgermatch.py'), '--invoices', str(invalid), '--payments', str(ROOT/'data/payments.csv'), '--out', str(base/'out')], capture_output=True, text=True)
            self.assertEqual(completed.returncode, 2)
            self.assertIn('bad.csv:2', completed.stderr)
            self.assertFalse((base/'out').exists())

    def test_order_independence_with_random_permutations(self):
        from ledgermatch import load_payments
        inv = load_invoices(ROOT / 'data/invoices.csv')
        pay = load_payments(ROOT / 'data/payments.csv')
        def fingerprint(result):
            return sorted((d.payment.payment_id, str(d.payment.amount), d.status, d.invoice_id)
                          for d in result.decisions)
        baseline = reconcile(inv, pay)
        rng = random.Random(2026)
        for trial in range(100):
            rng.shuffle(inv)
            rng.shuffle(pay)
            with self.subTest(trial=trial):
                result = reconcile(inv, pay)
                self.assertEqual(result.summary, baseline.summary)
                self.assertEqual(fingerprint(result), fingerprint(baseline))

    def test_empty_register_and_statement(self):
        result = reconcile([], [])
        self.assertEqual(result.summary['matched_total'], '0.00')
        self.assertEqual(result.summary['review_rows'], 0)
        self.assertIn('Showing 0 payment rows', render_html(result))
        self.assertIn('No review rows', render_html(result))

    def test_dashboard_has_review_groups_and_source_reference(self):
        result = reconcile([invoice()], [
            payment('P1', 'I1'), payment('P1', 'I1'),
            payment('P2', 'unknown')
        ])
        html = render_html(result)
        self.assertEqual(html.count("<tr data-group='matched'>"), 1)
        self.assertEqual(html.count("<tr data-group='duplicate'>"), 1)
        self.assertEqual(html.count("<tr data-group='review'>"), 1)
        self.assertIn('Unknown reference', html)
        self.assertIn('Invoice register balances', html)
        self.assertIn("data-filter='review'", html)

    def test_input_cannot_be_overwritten_by_output(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / 'outstanding_invoices.csv'
            original = (ROOT/'data/invoices.csv').read_bytes()
            source.write_bytes(original)
            completed = subprocess.run([sys.executable, str(ROOT/'ledgermatch.py'),
                '--invoices', str(source), '--payments', str(ROOT/'data/payments.csv'),
                '--out', str(base)], capture_output=True, text=True)
            self.assertEqual(completed.returncode, 2)
            self.assertEqual(source.read_bytes(), original)
            self.assertFalse((base/'report.html').exists())

    def test_graph_resolves_globally_unique_date_chain(self):
        early = date(2026, 12, 1)
        inv = [invoice('I1', day=early), invoice('I2')]
        pay = [payment('P1', day=early), payment('P2')]
        self.assertEqual(reconcile(inv, pay).summary['matched_invoices'], 0)
        result = reconcile(inv, pay, 'graph')
        self.assertEqual([d.invoice_id for d in result.decisions], ['I1', 'I2'])
        self.assertEqual([d.status for d in result.decisions], ['matched_graph'] * 2)

    def test_graph_never_guesses_between_equivalent_assignments(self):
        result = reconcile([invoice('I1'), invoice('I2')], [payment('P1'), payment('P2')], 'graph')
        self.assertEqual(result.summary['matched_invoices'], 0)
        self.assertEqual([d.status for d in result.decisions], ['ambiguous'] * 2)

    def test_graph_forced_edges_against_exhaustive_oracle(self):
        # All 512 possible 3x3 bipartite graphs; enumerate every legal matching.
        universe = list(itertools.product(range(3), ('A', 'B', 'C')))
        for mask in range(1 << len(universe)):
            edges = {i: [] for i in range(3)}
            for j, (left, right) in enumerate(universe):
                if mask & (1 << j):
                    edges[left].append(right)
            matchings = []
            for picks in itertools.product(*[[None, *edges[i]] for i in range(3)]):
                used = [r for r in picks if r is not None]
                if len(set(used)) == len(used):
                    matchings.append({(i, r) for i, r in enumerate(picks) if r is not None})
            size = max(map(len, matchings))
            expected = set.intersection(*(m for m in matchings if len(m) == size))
            self.assertEqual(set(forced_matching(edges).items()), expected, f"graph {mask}")

    def test_graph_guard_uses_manual_review(self):
        inv = [invoice('I1')]
        pay = [payment(f'P{i}') for i in range(101)]
        result = reconcile(inv, pay, 'graph')
        self.assertEqual(result.summary['matched_invoices'], 0)
        self.assertTrue(all(d.status == 'graph_limit' for d in result.decisions))

    def test_graph_optimized_agrees_with_reference_randomized(self):
        from graph_oracle import forced_matching as reference
        rng = random.Random(42)
        for _ in range(5000):
            edges = {i: [str(j) for j in range(4) if rng.random() < .5] for i in range(4)}
            self.assertEqual(forced_matching(edges), reference(edges))

    def test_graph_dense_guard_runs_before_materialization(self):
        from stress_benchmark import dense
        inv, pay, *_ = dense(2000)
        with patch('ledgermatch.forced_matching', side_effect=AssertionError('must hold before matching')):
            graph = reconcile(inv, pay, 'graph')
        self.assertEqual(graph.summary['matched_invoices'], 0)
        self.assertTrue(all(d.status == 'graph_limit' for d in graph.decisions))
        strict = reconcile(inv, pay, 'strict')
        self.assertTrue(all(d.status == 'ambiguous' for d in strict.decisions))
        self.assertLess(max(len(d.reason) for d in strict.decisions),180)

    def test_usd_report_currency(self):
        report = render_html(reconcile([invoice()], [payment()], currency="USD"))
        self.assertIn('$10.10', report)
        self.assertNotIn('₹', report)

    def test_cli_sample_exact_totals(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp)/'out'
            completed = subprocess.run([sys.executable, str(ROOT/'ledgermatch.py'), '--invoices', str(ROOT/'data/invoices.csv'), '--payments', str(ROOT/'data/payments.csv'), '--out', str(output)], capture_output=True, text=True)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            data = json.loads((output/'summary.json').read_text())
            self.assertEqual(data['matched_invoices'], 4)
            self.assertEqual(data['review_rows'], 10)
            self.assertEqual(data['duplicate_rows'], 1)
            self.assertEqual(data['matched_total'], '3441.50')
            self.assertEqual(Decimal(data['raw_payment_total']), Decimal(data['matched_total'])+Decimal(data['review_total'])+Decimal(data['duplicate_total']))
            self.assertEqual(Decimal(data['invoice_total']), Decimal(data['matched_total'])+Decimal(data['outstanding_total']))
            self.assertTrue((output/'report.html').is_file())


if __name__ == '__main__':
    unittest.main()
