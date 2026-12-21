import unittest
import pandas as pd

from engine import DMCSignalEngine
from indicators import bollinger


class BollingerJudgmentTests(unittest.TestCase):
    def setUp(self):
        self.engine = DMCSignalEngine()
        self.values = {
            "plus_di": 28.0, "minus_di": 12.0,
            "di_velocity": 0.8, "di_acceleration": 0.2,
            "fractal_up_arrow": False, "fractal_down_arrow": True,
            "vortex_plus": 1.2, "vortex_minus": 0.8,
            "price": 110.0, "bollinger_close": 110.0,
            "bollinger_upper": 108.0, "bollinger_middle": 105.0,
            "bollinger_lower": 102.0, "bollinger_middle_slope": 0.5,
            "bollinger_position": "ABOVE_UPPER",
            "bollinger_expanding": True, "bollinger_squeeze": False,
            "bollinger_false_breakout_side": None,
            "bollinger_period": 10, "bollinger_deviation": 1.9,
            "candle_direction": "CALL", "candle_body_ratio": 0.6,
            "opposing_wick_ratio": 0.2,
        }

    def evaluate(self, **overrides):
        values = dict(self.values)
        values.update(overrides)
        return self.engine.evaluate({"ready": True, "values": values})

    def test_bollinger_is_not_an_active_scoring_vote(self):
        result = self.evaluate()
        self.assertNotIn("Bollinger Bands",
                         {v["indicator"] for v in result["votes"]})
        self.assertEqual(DMCSignalEngine.WEIGHTS["Bollinger Bands"], 0)
        self.assertEqual(result["bollinger_dynamic_adjustment"], 0)

    def test_bandwidth_is_a_separate_15_point_vote(self):
        result = self.evaluate(bbw_expanding=True, bbw_slope_pct=10.0,
                               bbw_change_5_pct=25.0, bbw_accelerating=True,
                               bbw_acceleration=0.2, bbw_squeeze_release=True)
        vote = next(v for v in result["votes"] if v["indicator"] == "Bollinger Bandwidth")
        self.assertEqual(vote["max_points"], 15)
        self.assertEqual(vote["points"], 15.0)
        self.assertEqual(result["score_max"], 2320)
        # APEX's 800-point allocation is added by main.py during evidence fusion;
        # the legacy engine's own visible vote rows total 1,520 points.
        self.assertEqual(sum(v["max_points"] for v in result["votes"]), 1520)
        self.assertLessEqual(result["score"], 100)

    def test_false_breakout_does_not_add_a_fourth_vote(self):
        result = self.evaluate(bollinger_false_breakout_side="CALL")
        self.assertNotIn("Bollinger Bands",
                         {v["indicator"] for v in result["votes"]})
        self.assertEqual(result["bollinger_false_breakout_side"], "CALL")

    def test_squeeze_does_not_create_directional_vote(self):
        result = self.evaluate(
            bollinger_position="ABOVE_MIDDLE",
            bollinger_expanding=False,
            bollinger_squeeze=True,
            bollinger_middle_slope=0.0,
        )
        self.assertNotIn("Bollinger Bands",
                         {v["indicator"] for v in result["votes"]})
        self.assertTrue(result["bollinger_squeeze"])

    def test_bbw_settings_are_twenty_period_and_two_deviation(self):
        close = pd.Series(range(1, 41), dtype=float)
        upper, middle, lower = bollinger(close, period=20, deviation=2.0)
        self.assertEqual(float(middle.iloc[-1]), 30.5)
        self.assertAlmostEqual(float(upper.iloc[-1] - middle.iloc[-1]), 2.0 * float(close.iloc[-20:].std(ddof=0)))
        self.assertAlmostEqual(float(middle.iloc[-1] - lower.iloc[-1]), 2.0 * float(close.iloc[-20:].std(ddof=0)))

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
