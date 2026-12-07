import unittest
import pandas as pd

from engine import DMCSignalEngine
from indicators import bollinger


class BollingerJudgmentTests(unittest.TestCase):
    def setUp(self):
        self.engine = DMCSignalEngine()
        self.values = {
            "plus_di": 28.0, "minus_di": 12.0, "adx": 30.0,
            "di_velocity": 0.8, "di_acceleration": 0.2,
            "fractal_up_arrow": False, "fractal_down_arrow": True,
            "aroon_up": 90.0, "aroon_down": 10.0, "aroon_spread_prev": 70.0,
            "osma_hist": 1.2, "osma_hist_prev": 0.8,
            "vortex_plus": 1.2, "vortex_minus": 0.8,
            "jaw": 1.0, "teeth": 2.0, "lips": 3.0,
            "alligator_mouth_prev": 1.5,
            "price": 110.0, "bollinger_close": 110.0,
            "bollinger_upper": 108.0, "bollinger_middle": 105.0,
            "bollinger_lower": 102.0, "bollinger_middle_slope": 0.5,
            "bollinger_position": "ABOVE_UPPER",
            "bollinger_expanding": True, "bollinger_squeeze": False,
            "bollinger_false_breakout_side": None,
            "bollinger_period": 10, "bollinger_deviation": 1.9,
            "ema9": 3.0, "ema21": 2.0, "macd_hist": 0.9,
            "candle_direction": "CALL", "candle_body_ratio": 0.6,
            "opposing_wick_ratio": 0.2,
        }

    def evaluate(self, **overrides):
        values = dict(self.values)
        values.update(overrides)
        return self.engine.evaluate({"ready": True, "values": values})

    def test_bollinger_has_four_budgeted_points(self):
        result = self.evaluate()
        vote = next(v for v in result["votes"] if v["indicator"] == "Bollinger Bands")
        self.assertEqual(vote["points"], 4)
        self.assertEqual(vote["max_points"], 4)
        self.assertEqual(vote["direction"], "CALL")
        self.assertEqual(result["bollinger_dynamic_adjustment"], 0)

    def test_expansion_is_inside_four_point_bollinger_budget(self):
        result = self.evaluate()
        vote = next(v for v in result["votes"] if v["indicator"] == "Bollinger Bands")
        self.assertEqual(vote["points"], 12)
        self.assertLessEqual(result["score"], 100)

    def test_false_breakout_does_not_reward_failed_direction(self):
        result = self.evaluate(bollinger_false_breakout_side="CALL")
        vote = next(v for v in result["votes"] if v["indicator"] == "Bollinger Bands")
        self.assertEqual(vote["points"], 0)
        self.assertEqual(vote["max_points"], 12)

    def test_squeeze_does_not_create_directional_vote(self):
        result = self.evaluate(
            bollinger_position="ABOVE_MIDDLE",
            bollinger_expanding=False,
            bollinger_squeeze=True,
            bollinger_middle_slope=0.0,
        )
        vote = next(v for v in result["votes"] if v["indicator"] == "Bollinger Bands")
        self.assertEqual(vote["direction"], "WAIT")
        self.assertEqual(vote["points"], 0)
        self.assertTrue(result["bollinger_squeeze"])

    def test_settings_are_ten_period_and_one_point_nine(self):
        close = pd.Series(range(1, 31), dtype=float)
        upper, middle, lower = bollinger(close, period=10, deviation=1.9)
        self.assertEqual(float(middle.iloc[-1]), 25.5)
        self.assertAlmostEqual(float(upper.iloc[-1] - middle.iloc[-1]),
                               1.9 * float(close.iloc[-10:].std(ddof=0)))
        self.assertAlmostEqual(float(middle.iloc[-1] - lower.iloc[-1]),
                               1.9 * float(close.iloc[-10:].std(ddof=0)))


if __name__ == "__main__":
    unittest.main()
