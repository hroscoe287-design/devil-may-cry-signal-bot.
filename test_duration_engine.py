import unittest

from duration_engine import estimate_continuation_duration


class DurationEngineTests(unittest.TestCase):
    def test_williams_uses_slope_not_absolute_overbought_level(self):
        values = {"williams_r": -5.0, "williams_r_prev": -2.0}
        result = estimate_continuation_duration(values, {}, "CALL", 10)
        self.assertEqual(result["duration_support"][0]["direction"], "PUT")

    def test_bulls_power_uses_change_in_momentum(self):
        values = {"bulls_power": 0.2, "bulls_power_prev": 0.8}
        result = estimate_continuation_duration(values, {}, "CALL", 10)
        self.assertEqual(result["duration_support"][0]["direction"], "PUT")

    def test_supporting_indicators_never_return_a_direction(self):
        values = {"vortex_spread": -0.4, "williams_r": -70, "williams_r_prev": -60}
        result = estimate_continuation_duration(values, {}, "CALL", 10)
        self.assertNotIn("signal", result)
        self.assertEqual(result["duration_confidence"], 0.0)
        self.assertEqual(result["expected_duration_candles"], 1)

    def test_aligned_readings_extend_estimated_window(self):
        values = {
            "vortex_spread": 0.4, "vortex_velocity": 0.1,
            "fractal_last_arrow_side": "CALL", "fractal_last_arrow_age": 0,
            "williams_r": -20, "williams_r_prev": -30,
            "bulls_power": 1.0, "bulls_power_prev": 0.5,
            "buyer_seller_wick_pressure": 0.35,
            "volatility_expanding": True,
        }
        future = {
            "ready": True, "dominance": 0.8, "momentum_acceleration": 0.7,
            "swing_structure": 0.6, "wick_rejection": 0.5,
            "breakout_pressure": 0.7, "reversal_continuation": 0.8,
        }
        result = estimate_continuation_duration(values, future, "CALL", 10)
        self.assertEqual(result["duration_confidence"], 100.0)
        self.assertEqual(result["expected_duration_candles"], 5)
        self.assertEqual(result["recommended_duration_seconds"], 50)

    def test_approaching_opposite_vortex_cross_shortens_duration(self):
        values = {
            "vortex_spread": 0.3, "vortex_projected_side": "PUT",
            "vortex_cross_eta_candles": 1.0,
            "williams_r": -30, "williams_r_prev": -40,
            "bulls_power": 1.0, "bulls_power_prev": 0.5,
            "buyer_seller_wick_pressure": 0.2,
        }
        future = {
            "ready": True, "dominance": 0.8, "momentum_acceleration": 0.7,
            "swing_structure": 0.6, "wick_rejection": 0.5,
            "breakout_pressure": 0.7, "reversal_continuation": 0.8,
        }
        result = estimate_continuation_duration(values, future, "CALL", 10)
        self.assertLess(result["expected_duration_candles"], 5)


if __name__ == "__main__":
    unittest.main()
