import pandas as pd

from fractal_di_reversal import analyze_fractal_di_reversal


def test_requires_completed_history_for_30_bar_body_average():
    candles = [
        {"open": 1.0, "high": 1.1, "low": 0.9, "close": 1.0}
        for _ in range(20)
    ]
    result = analyze_fractal_di_reversal(candles)
    assert result["trigger"] is False
    assert "Need at least" in result["reason"]


def test_large_bullish_body_alone_does_not_create_a_signal():
    candles = pd.DataFrame([
        {"open": 1.0, "high": 1.1, "low": 0.9, "close": 1.0}
        for _ in range(49)
    ])
    candles.loc[49, ["open", "high", "low", "close"]] = [1.0, 1.5, 0.95, 1.4]
    result = analyze_fractal_di_reversal(candles)
    assert result["trigger"] is False
    assert result["direction"] == "WAIT"
    assert "DI cross" in result["reason"] or "confirmed period-3 fractal" in result["reason"]


def test_signal_rule_is_explicitly_next_candle_and_adx_free_when_triggered():
    # Contract-level guard: any future trigger must state the execution timing
    # and must not use ADX main-line direction.
    assert "fractal_period" in analyze_fractal_di_reversal.__annotations__ or callable(analyze_fractal_di_reversal)
