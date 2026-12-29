import unittest

import numpy as np
import pandas as pd

from strategy_benchmark import STRATEGIES, _metrics, benchmark, build_signals


def candles(n=260, seed=23):
    rng = np.random.default_rng(seed)
    returns = rng.normal(0.00002, 0.001, n)
    close = 1.10 * np.exp(np.cumsum(returns))
    open_ = np.r_[close[0], close[:-1]]
    spread = rng.uniform(0.0001, 0.001, n)
    high = np.maximum(open_, close) + spread
    low = np.minimum(open_, close) - spread
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close})


class StrategyBenchmarkTests(unittest.TestCase):
    def test_benchmark_reports_all_strategy_families_and_oos(self):
        report = benchmark(candles(), expiry_bars=2, payout=.85)
        self.assertEqual(set(report["strategies"]), set(STRATEGIES))
        self.assertEqual(report["expiry_bars"], 2)
        for result in report["strategies"].values():
            self.assertIn("out_of_sample", result)
            self.assertIn("expected_value_per_unit", result["out_of_sample"])
            self.assertTrue(result["out_of_sample"]["tie_is_loss"])

    def test_signals_are_causal_when_future_candles_change(self):
        data = candles(260)
        baseline = build_signals(data)
        changed = data.copy()
        changed.loc[180:, ["open", "high", "low", "close"]] *= 1.15
        altered = build_signals(changed)
        pd.testing.assert_frame_equal(
            baseline.iloc[:180].reset_index(drop=True),
            altered.iloc[:180].reset_index(drop=True),
            check_dtype=False,
        )

    def test_fractal_and_trend_signals_only_use_data_available_at_bar(self):
        data = candles(180)
        full = build_signals(data)
        for end in (100, 125, 150):
            prefix = build_signals(data.iloc[:end + 1])
            pd.testing.assert_series_equal(
                full.iloc[end].drop(labels=["DI_GAP", "DI_SPREAD", "EFFICIENCY_RATIO",
                                            "VARIANCE_RATIO", "ATR"]),
                prefix.iloc[-1].drop(labels=["DI_GAP", "DI_SPREAD", "EFFICIENCY_RATIO",
                                             "VARIANCE_RATIO", "ATR"]),
                check_names=False,
            )

    def test_tie_is_a_loss_and_ev_uses_payout(self):
        df = pd.DataFrame({
            "open": [1.0, 1.0, 1.0],
            "high": [1.1, 1.1, 1.1],
            "low": [.9, .9, .9],
            "close": [1.0, 1.0, 1.2],
            "__regime": ["MIXED", "MIXED", "TREND"],
        })
        signal = pd.Series(["CALL", "WAIT", "WAIT"])
        result = _metrics(df, signal, expiry_bars=1, payout=.85)
        self.assertEqual(result["trades"], 1)
        self.assertEqual(result["wins"], 0)
        self.assertEqual(result["expected_value_per_unit"], -1.0)

    def test_dante_custom_indicators_are_benchmarked_separately(self):
        signals = build_signals(candles())
        custom = {"DANTE_SUPREME_DI", "DANTE_SUPER_X", "DANTE_BUYER_SELLER",
                  "DANTE_FUTURE_SIGHT", "DANTE_ZIGZAG_STRUCTURE", "DANTE_CUSTOM_FAMILY"}
        self.assertTrue(custom.issubset(set(signals.columns)))
        self.assertFalse(any("ADX" in name.upper() for name in signals.columns))
        for index, side in signals["DANTE_SUPER_X"].items():
            if side != "WAIT":
                self.assertEqual(side, signals["DANTE_SUPREME_DI"].iloc[index])

    def test_invalid_ohlc_is_rejected(self):
        bad = candles(90)
        bad.loc[10, "high"] = bad.loc[10, "low"] - 1
        with self.assertRaises(ValueError):
            build_signals(bad)


if __name__ == "__main__":
    unittest.main()
