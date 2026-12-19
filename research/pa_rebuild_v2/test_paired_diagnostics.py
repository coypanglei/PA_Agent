"""Tests use synthetic trades and existing result CSVs, never strategy code."""
import importlib.util
import json
from pathlib import Path
import unittest
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("paired_diagnostics", HERE / "paired_diagnostics.py")
pdgn = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pdgn)


class CalendarTests(unittest.TestCase):
    def test_empty_weeks_and_conservation(self):
        trades = pd.DataFrame({"exit_time": ["2024-01-01T01:00Z", "2024-01-22T01:00Z"], "r_multiple": [2., -1.]})
        frame = pdgn.aggregate(trades, "2024-01-01T00:00Z", "2024-01-29T00:00Z")
        self.assertEqual(frame.r.tolist(), [2., 0., 0., -1.])
        self.assertEqual(frame.trades.tolist(), [1, 0, 0, 1])
        self.assertTrue(frame.complete.all())
        self.assertEqual(frame.r.sum(), trades.r_multiple.sum())

    def test_exit_time_and_right_open_week(self):
        trades = pd.DataFrame({"entry_time": ["2023-12-31T20:00Z"] * 3,
            "exit_time": ["2024-01-07T23:59:59Z", "2024-01-08T00:00Z", "2024-01-15T00:00Z"], "r_multiple": [1., 2., 4.]})
        frame = pdgn.aggregate(trades, "2024-01-01T00:00Z", "2024-01-15T00:00Z")
        self.assertEqual(frame.r.tolist(), [1., 2.])

    def test_utc_conversion(self):
        trades = pd.DataFrame({"exit_time": ["2024-01-08T01:00:00+02:00"], "r_multiple": [3.]})
        frame = pdgn.aggregate(trades, "2024-01-01T00:00Z", "2024-01-15T00:00Z")
        self.assertEqual(frame.r.tolist(), [3., 0.])

    def test_partial_edges_and_zero_net_not_empty(self):
        trades = pd.DataFrame({"exit_time": ["2024-01-03T00:00Z", "2024-01-09T00:00Z", "2024-01-10T00:00Z"], "r_multiple": [3., 1., -1.]})
        frame = pdgn.aggregate(trades, "2024-01-02T00:00Z", "2024-01-17T00:00Z")
        self.assertEqual(frame.complete.tolist(), [False, True, False])
        self.assertEqual(frame.r.tolist(), [3., 0., 0.])
        self.assertEqual(frame.trades.tolist(), [1, 2, 0])

    def test_empty_trades(self):
        frame = pdgn.aggregate(pd.DataFrame({"exit_time": [], "r_multiple": []}), "2024-01-01T00:00Z", "2024-01-15T00:00Z")
        self.assertEqual(frame.r.tolist(), [0., 0.])
        with self.assertRaises(ValueError):
            pdgn.calendar("2024-01-01", "2024-01-08")

    def test_index_alignment(self):
        index = pd.date_range("2024-01-01", periods=3, freq="7D", tz="UTC")
        left = pd.Series([1., 0., 3.], index=index)
        right = pd.Series([0., 0., 2.], index=index)
        self.assertEqual(pdgn.paired_difference(left, right).tolist(), [1., 0., 1.])
        invalid = [right.iloc[1:], right.iloc[::-1], right.iloc[[0, 0, 1]], right.iloc[[0, 2]],
                   right.set_axis(index.tz_localize(None)), right.set_axis(index + pd.Timedelta(hours=1))]
        for other in invalid:
            with self.subTest(index=other.index), self.assertRaises(ValueError):
                pdgn.paired_difference(left, other)


class BootstrapTests(unittest.TestCase):
    def test_circular_wrap_and_truncation(self):
        np.testing.assert_array_equal(pdgn.circular_indices([[4, 2]], 3, 5), [[4, 0, 1, 2, 3]])
        np.testing.assert_array_equal(pdgn.circular_indices([[1]], 13, 3), [[1, 2, 0]])
        result = pdgn.bootstrap(np.arange(5.), 3, 100)
        self.assertEqual(result["block_count_per_repeat"], 2)
        self.assertEqual(result["last_block_retained_weeks"], 2)

    def test_reference_sampling_and_seed(self):
        values = np.array([1., -4., 3., 8., 0.])
        seed, repeats, length = 17, 101, 3
        rng = np.random.default_rng(seed)
        means = []
        for _ in range(repeats):
            starts = rng.integers(0, len(values), size=2)
            sample = [values[(int(start) + k) % len(values)] for start in starts for k in range(length)][:len(values)]
            means.append(np.mean(sample))
        result = pdgn.bootstrap(values, length, repeats, seed)
        np.testing.assert_allclose(result["mean_ci95"], np.quantile(means, [.025, .975]))
        np.testing.assert_allclose(result["sum_ci95"], np.array(result["mean_ci95"]) * 5)
        self.assertEqual(result, pdgn.bootstrap(values, length, repeats, seed))
        self.assertNotEqual(result["mean_ci95"], pdgn.bootstrap(values, length, repeats, 18)["mean_ci95"])

    def test_empty_allzero_constant_and_invalid(self):
        self.assertEqual(pdgn.bootstrap([], 13)["status"], "empty")
        self.assertIsNone(pdgn.bootstrap([], 4)["mean_ci95"])
        for length in (1, 4, 8, 13):
            self.assertEqual(pdgn.bootstrap(np.zeros(3), length, 50)["mean_ci95"], [0., 0.])
            self.assertEqual(pdgn.bootstrap([2.], length, 50)["sum_ci95"], [2., 2.])
        for values, length in (([np.nan], 4), ([1.], 0), ([[1.]], 4)):
            with self.assertRaises(ValueError):
                pdgn.bootstrap(values, length)

    def test_acf_definition(self):
        self.assertIsNone(pdgn.lag1_acf([]))
        self.assertIsNone(pdgn.lag1_acf([0., 0.]))
        self.assertAlmostEqual(pdgn.lag1_acf([1., 2., 3.]), 0.)
        self.assertAlmostEqual(pdgn.lag1_acf([1., -1., 1., -1.]), -.75)


class ExistingCsvTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.output, cls.summary = pdgn.build()

    def test_real_trade_totals_and_week_sequences(self):
        self.assertEqual(len(self.output["pairs"]), 12)
        self.assertEqual(len(self.summary), 48)
        expected = {"full": 925, "train": 615, "validation": 156, "test": 153}
        for split, detail in self.output["splits"].items():
            self.assertEqual(detail["complete_weeks"], expected[split])
            for audit in detail["cases"].values():
                self.assertAlmostEqual(audit["sum_r"], audit["complete_weeks_sum_r"] + audit["partial_weeks_sum_r"], places=8)
                self.assertLess(abs(audit["conservation_error_r"]), 1e-8)
        for pair in self.output["pairs"]:
            weeks = pair["weekly_sequence"]
            self.assertAlmostEqual(sum(w["difference_r"] for w in weeks), pair["all_coverage_sum_difference_r"], places=8)
            self.assertEqual([est["block_length_weeks"] for est in pair["bootstrap"]], [4, 8, 13, 1])
            for est in pair["bootstrap"]:
                self.assertEqual(est["repetitions"], 5000)
                self.assertEqual(est["seed"], 42)

    def test_saved_outputs_match_recomputation(self):
        path = HERE / "paired_diagnostics.json"
        if not path.exists():
            self.skipTest("Run diagnostics once before checking persisted output")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), self.output)
        saved = pd.read_csv(HERE / "paired_diagnostics.csv")
        self.assertEqual(len(saved), 48)
        np.testing.assert_allclose(saved.mean_ci95_low, self.summary.mean_ci95_low, rtol=1e-10, atol=1e-10)


if __name__ == "__main__":
    unittest.main()
