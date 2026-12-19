import unittest

from tools.live_metrics import summarize


class Counts(unittest.TestCase):
    def test_no_calls(self):
        x = summarize([])
        self.assertIsNone(x["latency"]["p95"])
        self.assertIsNone(x["cost_per_completed_order"])
        self.assertIsNone(x["false_claims_rate"])

    def test_measured_denominators(self):
        r = dict(
            completed="1",
            correct="1",
            intent_ok="1",
            products_ok="1",
            quantities_ok="1",
            interrupt_recovered="",
            error_recovered="",
            unauthorized_prevented="",
            edit_errors="2",
            reference_words="40",
            false_claims="0",
            checked_claims="5",
            latencies_ms="90 140",
            cost_usd="0.55",
        )
        x = summarize([r, dict(r, completed="0", correct="", latencies_ms="100 125")])
        self.assertEqual(x["latency"], dict(turns=4, median=112.5, p95=140))
        self.assertEqual(x["correct"]["n"], 1)
        self.assertEqual(x["edit_errors_rate"], 0.05)
        self.assertEqual(x["cost_per_completed_order"], 1.1)
        self.assertIsNone(summarize([dict(r, cost_usd="")])["cost_per_connected_call"])
