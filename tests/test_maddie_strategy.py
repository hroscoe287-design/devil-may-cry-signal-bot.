import unittest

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


class MaddieStrategyTests(unittest.TestCase):
    def test_settings_match_screenshot(self):
        self.assertEqual(SETTINGS["zigzag_primary"], {"depth": 5, "deviation": 12, "backstep": 3})
        self.assertEqual(SETTINGS["zigzag_secondary"], {"depth": 2, "deviation": 4, "backstep": 3})

    def test_runs_both_zigzags_on_completed_candles(self):
        result = analyze_maddie_strategy(_candles())
        self.assertEqual(result["status"], "ANALYZED")
        self.assertEqual(result["zigzag"]["primary"]["settings"], SETTINGS["zigzag_primary"])
        self.assertEqual(result["zigzag"]["secondary"]["settings"], SETTINGS["zigzag_secondary"])
        self.assertIn(result["zigzag"]["dual_direction"], ("CALL", "PUT", "WAIT"))
        self.assertIsInstance(result["evidence"], list)

    def test_insufficient_history_is_reported_cleanly(self):
        result = analyze_maddie_strategy(_candles(20))
        self.assertEqual(result["status"], "INSUFFICIENT CLOSED CANDLES")
        self.assertEqual(result["evidence"], [])


if __name__ == "__main__":
    unittest.main()
