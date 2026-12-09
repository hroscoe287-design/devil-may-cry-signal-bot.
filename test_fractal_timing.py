import unittest

import pandas as pd

from indicators import fractals, early_fractals


class FractalTimingTests(unittest.TestCase):
    def frame(self, highs, lows=None):
        if lows is None:
            lows = [value - 1 for value in highs]
        return pd.DataFrame({
            "high": highs,
            "low": lows,
            "open": lows,
            "close": highs,
        })

    def test_confirmed_fractal_uses_seven_candle_window(self):
        df = self.frame([1, 2, 3, 10, 4, 3, 2], [0, 1, 2, 3, 2, 1, 0])
        up, down = fractals(df, period=3)
        self.assertTrue(up)
        self.assertFalse(down)

    def test_early_fractal_uses_five_candles_for_three_left_one_right(self):
        df = self.frame([1, 2, 10, 4, 3], [0, 1, 3, 2, 1])
        up, down = early_fractals(df, period=3)
        self.assertTrue(up)
        self.assertFalse(down)

    def test_fractal_waits_when_window_is_incomplete(self):
        df = self.frame([1, 2, 10, 4])
        self.assertEqual(fractals(df, period=3), (False, False))
        self.assertEqual(early_fractals(df, period=3), (False, False))


if __name__ == "__main__":
    unittest.main()
