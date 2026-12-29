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


    def test_correlated_flow_and_pressure_readings_count_as_two_families(self):
        values = {
            "vortex_spread": 0.10,
            "flow_side": "CALL",
            "buyer_seller_wick_pressure": 0.40,
            "supreme_candle_pressure_side": "CALL",
            "supreme_candle_pressure": 0.50,
        }
        result = estimate_continuation_duration(values, {}, "CALL", 10)
        self.assertEqual(result["duration_active_families"], 2)
        self.assertEqual(result["duration_raw_active_readings"], 4)
        self.assertEqual(
            {x["indicator"] for x in result["duration_family_support"]},
            {"FLOW", "PRICE PRESSURE"},
        )

    def test_two_oscillators_cannot_count_as_two_independent_families(self):
        values = {
            "williams_r": -30.0, "williams_r_prev": -35.0,
            "bulls_power": 0.8, "bulls_power_prev": 0.5,
        }
        result = estimate_continuation_duration(values, {}, "CALL", 10)
        self.assertEqual(result["duration_active_families"], 1)
        self.assertEqual(result["duration_family_support"][0]["indicator"], "MOMENTUM")

    def test_fractal_and_zigzag_are_one_structure_family(self):
        values = {
            "fractal_last_arrow_side": "CALL", "fractal_last_arrow_age": 2,
            "zigzag_direction": "CALL", "zigzag_last_age": 3,
        }
        result = estimate_continuation_duration(values, {}, "CALL", 10)
        self.assertEqual(result["duration_active_families"], 1)
        self.assertEqual(result["duration_family_support"][0]["indicator"], "STRUCTURE")

    def test_conflicting_members_do_not_create_a_false_family_vote(self):
        values = {
            "williams_r": -30.0, "williams_r_prev": -35.0,
            "bulls_power": 0.2, "bulls_power_prev": 0.7,
        }
        result = estimate_continuation_duration(values, {}, "CALL", 10)
        self.assertEqual(result["duration_active_families"], 0)

    def test_atr_or_adx_alone_cannot_create_directional_continuation(self):
        result = estimate_continuation_duration(
            {"atr_expansion_ratio": 2.0, "adx": 99.0}, {}, "CALL", 10
        )
        self.assertEqual(result["duration_active_families"], 0)
        self.assertEqual(result["duration_active_readings"], 0)
        self.assertEqual(result["continuation_score"], 0.0)

    def test_opposing_families_remain_support_only_and_do_not_flip_di(self):
        values = {
            "vortex_spread": -0.10, "flow_side": "PUT",
            "fractal_last_arrow_side": "PUT", "fractal_last_arrow_age": 1,
            "zigzag_direction": "PUT", "zigzag_last_age": 1,
        }
        result = estimate_continuation_duration(values, {}, "CALL", 10)
        self.assertEqual(result["duration_active_families"], 2)
        self.assertEqual(result["duration_opposing_weight"], 2.0)
        self.assertEqual(result["duration_alignment"], 0.0)
        self.assertNotIn("signal", result)


if __name__ == "__main__":
    unittest.main()
