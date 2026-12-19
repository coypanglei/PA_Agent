"""Reproduce a known-obstacle admission gap without profitability assertions."""
import importlib.util
import pathlib
import sys
import types
import unittest
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[2]
PACKAGE = "_isolated_semantics_audit2"
pkg = types.ModuleType(PACKAGE)
pkg.__path__ = [str(ROOT / "pa_engine" / "price_action")]
sys.modules[PACKAGE] = pkg
for name in ("config", "types", "structural", "strategy", "execution", "managed_execution"):
    spec = importlib.util.spec_from_file_location(PACKAGE + "." + name, pathlib.Path(pkg.__path__[0]) / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
m = sys.modules[PACKAGE + ".managed_execution"]
cfg = sys.modules[PACKAGE + ".config"]
pa_types = sys.modules[PACKAGE + ".types"]

class KnownObstacleAdmissionTest(unittest.TestCase):
    def test_known_broad_obstacle_is_not_used_for_entry_admission(self):
        index = pd.date_range("2025-01-01", periods=5, freq="h")
        frame = pd.DataFrame({
            "open": [10.0, 10.0, 10.1, 10.5, 11.0],
            "high": [10.2, 10.7, 10.8, 11.5, 11.6],
            "low": [9.8, 9.9, 10.0, 10.4, 10.9],
            "close": [10.0, 10.2, 10.6, 11.2, 11.3],
            "spread": [0.01] * 5,
        }, index=index)
        context = pd.DataFrame({
            "phase": ["broad_channel"] * 5,
            "obstacle_long": [11.4] * 5,
            "obstacle_short": [9.0] * 5,
        }, index=index)
        structure = pd.DataFrame({"events": [()] * 5}, index=index)
        signals = pd.DataFrame([{
            "signal_id": 1, "bar": 0, "time": index[0], "setup": "audit_fixture",
            "side": 1, "entry": 10.6, "stop": 9.0, "target": 11.4,
            "expiry_bar": 2, "background": "broad_channel", "evidence": {},
            "rule_ids": ("AUDIT.FIXTURE",), "status": "pending",
            "status_reason": "", "fill_bar": None, "initial_risk": 1.6,
        }], columns=pa_types.SIGNAL_COLUMNS)
        execution = cfg.ExecutionConfig(
            risk_cash=100.0, spread=0.01, slippage=0.0, commission_per_unit=0.0,
            max_holding_bars=20, daily_loss_fraction=1.0,
        )
        strategy = cfg.StrategyConfig(min_reward_risk=1.0)
        pa_config = cfg.PAConfig(strategy=strategy, execution=execution)
        management = m.ManagementConfig(pa_config=pa_config, remote_target_r=10.0)

        plan = m.build_management_plan(frame, context=context, structure=structure, config=management)
        self.assertEqual(plan.long_target.iloc[0], 11.4)
        # Obstacle reward is below 1R, but entry admission uses generated remote 10R.
        gross_obstacle_rr = (11.4 - 10.6) / (10.6 - 9.0)
        cost_adjusted_obstacle_rr = (11.4 - 10.61) / (10.61 - 9.0)
        self.assertAlmostEqual(gross_obstacle_rr, 0.5)
        self.assertLess(cost_adjusted_obstacle_rr, 0.5)
        trades, updated, _ = m.execute_managed(frame, signals, management, context, structure)
        self.assertEqual(updated.status.iloc[0], "filled")
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades.iloc[0].entry_bar, 1)
        self.assertEqual(trades.iloc[0].exit_reason, "target")
        self.assertAlmostEqual(trades.iloc[0].exit_price, 11.4)
        # The result is asserted for behavior only, never for expected profit/loss.

if __name__ == "__main__":
    unittest.main(verbosity=2)
