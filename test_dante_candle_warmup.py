"""Regression tests for Dante's real-candle warm-up threshold."""
import unittest
from unittest.mock import patch

import pandas as pd

from strategy_benchmark import to_frame
from strategy_intelligence_agent import StrategyIntelligenceAgent


def candles(count=40):
    rows = []
    for i in range(count):
        close = 1.0 + i * 0.0001
        rows.append({
            "open": close - 0.00005,
            "high": close + 0.00010,
            "low": close - 0.00010,
            "close": close,
        })
    return rows


class DanteCandleWarmupTests(unittest.TestCase):
    def test_benchmark_accepts_40_completed_real_candles(self):
        self.assertEqual(len(to_frame(candles(40))), 40)

    def test_strategy_agent_analyzes_63_candles_instead_of_warming_up(self):
        signals = pd.DataFrame({
            "DANTE_DI": ["CALL"],
            "EMA_TREND": ["CALL"],
            "DANTE_BUYER_SELLER": ["CALL"],
        })
        agent = StrategyIntelligenceAgent()
        with patch("strategy_intelligence_agent.build_signals", return_value=signals):
            result = agent.analyze(
                candles(63),
                indicator_values={"plus_di": 31.5, "minus_di": 12.8},
                asset="EURUSD_otc",
                timeframe="10s",
            )
        self.assertNotEqual(result["status"], "WARMING UP")
        self.assertEqual(result["decision"], "CALL")
        self.assertEqual(result["active_families"], 3)


if __name__ == "__main__":
    unittest.main()
