"""Regression tests for Dante's real-candle warm-up threshold."""
from unittest.mock import patch

import pandas as pd

from strategy_benchmark import to_frame
from strategy_intelligence_agent import StrategyIntelligenceAgent


def _candles(count=40):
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


def test_benchmark_accepts_40_completed_real_candles():
    assert len(to_frame(_candles(40))) == 40


def test_strategy_agent_analyzes_63_candles_instead_of_warming_up():
    signals = pd.DataFrame({
        "DANTE_DI": ["CALL"],
        "EMA_TREND": ["CALL"],
        "DANTE_BUYER_SELLER": ["CALL"],
    })
    agent = StrategyIntelligenceAgent()
    with patch("strategy_intelligence_agent.build_signals", return_value=signals):
        result = agent.analyze(
            _candles(63),
            indicator_values={"plus_di": 31.5, "minus_di": 12.8},
            asset="EURUSD_otc",
            timeframe="10s",
        )
    assert result["status"] != "WARMING UP"
    assert result["decision"] == "CALL"
    assert result["active_families"] == 3
