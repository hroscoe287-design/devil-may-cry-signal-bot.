import numpy as np
import pandas as pd

from maddie_strategy import SETTINGS, analyze_maddie_strategy


def _candles(n=100):
    x = np.arange(n, dtype=float)
    close = 1.0 + 0.002 * np.sin(x / 3.0) + 0.0003 * np.sin(x / 1.4)
    open_ = np.r_[close[0], close[:-1]]
    spread = np.full(n, 0.00035)
    return pd.DataFrame({
        "open": open_,
        "high": np.maximum(open_, close) + spread,
        "low": np.minimum(open_, close) - spread,
        "close": close,
    }).to_dict("records")


def test_maddie_settings_match_screenshot():
    assert SETTINGS["zigzag_primary"] == {"depth": 5, "deviation": 12, "backstep": 3}
    assert SETTINGS["zigzag_secondary"] == {"depth": 2, "deviation": 4, "backstep": 3}


def test_maddie_strategy_runs_both_zigzags_on_completed_candles():
    result = analyze_maddie_strategy(_candles())
    assert result["status"] == "ANALYZED"
    assert result["zigzag"]["primary"]["settings"] == SETTINGS["zigzag_primary"]
    assert result["zigzag"]["secondary"]["settings"] == SETTINGS["zigzag_secondary"]
    assert result["zigzag"]["dual_direction"] in ("CALL", "PUT", "WAIT")
    assert isinstance(result["evidence"], list)


def test_maddie_strategy_reports_insufficient_history_without_error():
    result = analyze_maddie_strategy(_candles(20))
    assert result["status"] == "INSUFFICIENT CLOSED CANDLES"
    assert result["evidence"] == []
