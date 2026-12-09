import unittest

from engine import DMCSignalEngine


def sample_values(**overrides):
    values = {
        "plus_di": 30.0, "minus_di": 5.0, "adx": 25.0,
        "adx_prev": 23.5, "adx_prev2": 22.5,
        "di_spread_prev": 24.0, "di_spread_prev2": 22.0,
        "di_velocity": 2.5, "di_acceleration": 1.5,
        "fractal_up_arrow": False, "fractal_down_arrow": True,
        "fractal_early_up_arrow": False, "fractal_early_down_arrow": False,
        "aroon_up": 100.0, "aroon_down": 0.0, "aroon_spread_prev": 90.0,
        "osma_hist": 1.2, "osma_hist_prev": 0.8,
        "jaw": 1.0, "teeth": 2.0, "lips": 3.0,
        "alligator_mouth_prev": 1.5,
        "vortex_plus": 1.5, "vortex_minus": 1.0, "vortex_period": 10,
        "williams_r": -10.0, "williams_r_prev": -15.0, "williams_period": 9,
        "bulls_power": 0.8, "bulls_power_prev": 0.5, "bulls_power_ema_period": 11,
        "bollinger_upper": 108.0, "bollinger_middle": 105.0,
        "bollinger_lower": 102.0, "bollinger_close": 110.0,
        "bollinger_middle_slope": 0.5, "bollinger_position": "ABOVE_UPPER",
        "bollinger_expanding": True, "bollinger_squeeze": False,
        "bollinger_false_breakout_side": None,
        "ema9": 3.0, "ema21": 2.0, "macd_hist": 0.9,
        "candle_direction": "CALL", "candle_body_ratio": 0.65,
        "opposing_wick_ratio": 0.10,
        "supreme_side": "CALL", "supreme_strength": 1.0, "supreme_stage": "WIDE X CONFIRMED",
        "supreme_cross_approaching": True, "supreme_cross_eta_candles": 1.0,
        "supreme_projected_di_spread": 1.0,
        "supreme_candle_pressure": 0.8, "supreme_candle_pressure_side": "CALL",
        "supreme_candle_pattern": "BULLISH BREAKOUT",
        "supreme_separation_continuation_score": 0.8,
        "supreme_spread_macd": 1.0, "supreme_roc": 0.1, "aroon_spread": 100.0,
        "supreme_early_threshold": 0.15, "atr_period": 7,
        "atr_expansion_ratio": 1.35, "volatility_score": 0.0,
        "volatility_state": "NORMAL", "volatility_expanding": False,
        "flow_efficiency_ratio": 0.8, "flow_choppiness": 35.0,
        "flow_side": "CALL", "flow_momentum_exhaustion": False,
        "flow_er_period": 10, "flow_chop_period": 14,
        "fractal_period": 3, "aroon_period": 5,
        "osma_fast": 2, "osma_slow": 3, "osma_signal_period": 2,
        "bollinger_period": 10, "bollinger_deviation": 1.9,
    }
    values.update(overrides)
    return values


class DanteTwoHundredPointTests(unittest.TestCase):
    def evaluate(self, **overrides):
        return DMCSignalEngine().evaluate({
            "ready": True, "values": sample_values(**overrides)
        })

    def test_weight_budget_is_exactly_200(self):
        self.assertEqual(sum(DMCSignalEngine.WEIGHTS.values()), 200)

    def test_flow_detector_has_twenty_one_points_and_primary_strategy_stays_59(self):
        self.assertEqual(DMCSignalEngine.WEIGHTS["SUPREME FLOW DETECTOR"], 20)
        primary = sum(DMCSignalEngine.WEIGHTS[k] for k in (
            "SUPREME DI VOTE", "Fractal"))
        self.assertEqual(primary, 59)
        self.assertEqual(sum(DMCSignalEngine.WEIGHTS.values()), 200)

    def test_primary_fractal_di_strategy_is_59_points(self):
        primary = sum(DMCSignalEngine.WEIGHTS[k] for k in (
            "SUPREME DI VOTE", "Fractal"))
        self.assertEqual(primary, 59)

    def test_early_fractal_gets_half_credit_when_aligned_with_di(self):
        result = self.evaluate(
            fractal_down_arrow=False, fractal_early_down_arrow=True,
            fractal_early_up_arrow=False,
        )
        vote = next(v for v in result["votes"] if v["indicator"] == "Fractal")
        self.assertEqual(vote["direction"], "CALL")
        self.assertEqual(vote["points"], 7)
        self.assertEqual(vote["max_points"], 14)
        self.assertIn("EARLY / PROVISIONAL", vote["detail"])

    def test_confirmed_fractal_supersedes_early_candidate_for_full_credit(self):
        result = self.evaluate(
            fractal_down_arrow=True, fractal_early_down_arrow=True,
        )
        vote = next(v for v in result["votes"] if v["indicator"] == "Fractal")
        self.assertEqual(vote["direction"], "CALL")
        self.assertEqual(vote["points"], 14)
        self.assertIn("CONFIRMED pivot", vote["detail"])

    def test_di_only_direction_strength_uses_direction_dominance_and_persistence(self):
        result = self.evaluate(adx=0.0, adx_prev=99.0, adx_prev2=100.0)
        vote = next(v for v in result["votes"] if v["indicator"] == "SUPREME DI VOTE")
        self.assertEqual(vote["points"], 45.0)
        self.assertIn("direction/strength 20.0/20", vote["detail"])
        self.assertIn("separation 15.0/15", vote["detail"])
        self.assertIn("DI persistence 4.0/4", vote["detail"])
        self.assertNotIn("ADX strength", vote["detail"])

    def test_main_adx_values_do_not_change_di_direction_strength_score(self):
        high = self.evaluate(adx=50.0, adx_prev=48.0)
        low = self.evaluate(adx=5.0, adx_prev=30.0)
        get_vote = lambda result: next(v for v in result["votes"]
                                       if v["indicator"] == "SUPREME DI VOTE")
        self.assertEqual(get_vote(high)["points"], get_vote(low)["points"])

    def test_opposing_di_velocity_and_acceleration_warn_of_reversal(self):
        result = self.evaluate(di_velocity=-1.0, di_acceleration=-0.5)
        vote = next(v for v in result["votes"] if v["indicator"] == "SUPREME DI VOTE")
        self.assertIn("reversal penalty 12.0/12", vote["detail"])

    def test_opposing_di_velocity_warns_even_before_di_lines_cross(self):
        result = self.evaluate(di_velocity=-1.0, di_acceleration=0.5)
        vote = next(v for v in result["votes"] if v["indicator"] == "SUPREME DI VOTE")
        self.assertIn("reversal penalty 8.0/12", vote["detail"])
        self.assertIn("reversal penalty 8.0/12", vote["detail"])
        self.assertIn("velocity", vote["detail"])

    def test_flow_detector_rewards_clean_directional_market(self):
        result = self.evaluate()
        vote = next(v for v in result["votes"] if v["indicator"] == "SUPREME FLOW DETECTOR")
        self.assertEqual(vote["max_points"], 20)
        self.assertEqual(vote["points"], 20)
        self.assertIn("ALIGNED", vote["detail"])

    def test_flow_detector_does_not_veto_when_market_is_choppy(self):
        result = self.evaluate(flow_choppiness=75.0, flow_efficiency_ratio=0.10)
        vote = next(v for v in result["votes"] if v["indicator"] == "SUPREME FLOW DETECTOR")
        self.assertAlmostEqual(vote["points"], 9.17, places=2)
        self.assertEqual(result["signal"], "CALL")

    def test_flow_detector_withholds_stability_point_on_exhaustion(self):
        result = self.evaluate(flow_momentum_exhaustion=True)
        vote = next(v for v in result["votes"] if v["indicator"] == "SUPREME FLOW DETECTOR")
        self.assertAlmostEqual(vote["points"], 17.0, places=2)
        self.assertIn("WARNING", vote["detail"])

    def test_full_aligned_setup_scores_200_raw_and_100_normalized(self):
        result = self.evaluate()
        self.assertEqual(result["signal"], "CALL")
        self.assertEqual(result["score"], 100)
        self.assertEqual(result["score_max"], 200)
        self.assertEqual(sum(v["max_points"] for v in result["votes"]), 200)
        supreme = next(v for v in result["votes"] if v["indicator"] == "SUPREME INDICATOR")
        self.assertEqual(supreme["max_points"], 15)
        self.assertFalse(result["automatic_execution"])

    def test_bollinger_uses_fifteen_point_confirmation_budget(self):
        result = self.evaluate()
        vote = next(v for v in result["votes"] if v["indicator"] == "Bollinger Bands")
        self.assertEqual(vote["max_points"], 15)
        self.assertEqual(vote["points"], 15)
        self.assertEqual(result["bollinger_dynamic_adjustment"], 0)
        self.assertLessEqual(result["score"], 100)
        self.assertEqual(result["raw_score"], 200)

    def test_aroon_and_osma_only_score_when_the_pair_agrees(self):
        result = self.evaluate(aroon_up=10.0, aroon_down=90.0)
        aroon = next(v for v in result["votes"] if v["indicator"] == "Aroon Up / Down")
        osma = next(v for v in result["votes"] if v["indicator"] == "OsMA")
        self.assertEqual(aroon["points"], 0)
        self.assertEqual(osma["points"], 0)
        self.assertIn("MIXED / NO POINTS", aroon["detail"])

    def test_williams_and_bulls_settings_and_points_are_added(self):
        result = self.evaluate()
        williams = next(v for v in result["votes"] if v["indicator"] == "Williams %R")
        bulls = next(v for v in result["votes"] if v["indicator"] == "Bulls Power")
        self.assertEqual(williams["max_points"], 10)
        self.assertEqual(williams["points"], 10)
        self.assertEqual(bulls["max_points"], 10)
        self.assertEqual(bulls["points"], 10)
        self.assertIn("Williams %R(9)", williams["detail"])
        self.assertIn("EMA(11)", bulls["detail"])
        self.assertEqual(sum(v["max_points"] for v in result["votes"]), 200)

    def test_vortex_has_twenty_five_points_and_uses_spread_strength(self):
        result = self.evaluate(vortex_plus=1.2, vortex_minus=1.0)
        vote = next(v for v in result["votes"] if v["indicator"] == "Vortex")
        self.assertEqual(vote["max_points"], 25)
        self.assertAlmostEqual(vote["points"], 10.0)

    def test_vortex_full_twenty_five_point_score_at_strong_spread(self):
        result = self.evaluate(vortex_plus=1.5, vortex_minus=1.0)
        vote = next(v for v in result["votes"] if v["indicator"] == "Vortex")
        self.assertEqual(vote["points"], 25)

    def test_opposing_indicators_do_not_add_to_leading_side(self):
        result = self.evaluate(vortex_plus=1.0, vortex_minus=1.5,
                               ema9=1.0, ema21=2.0, macd_hist=-0.5)
        self.assertEqual(result["signal"], "CALL")
        self.assertLessEqual(result["score"], 100)
        self.assertGreater(result["call_score"], result["put_score"])

    def test_doji_is_blocked_without_bonus_or_penalty_points(self):
        result = self.evaluate(candle_body_ratio=0.05)
        self.assertEqual(result["signal"], "WAIT")
        self.assertEqual(result["fakeout_protection"], "BLOCKED")
        self.assertEqual(result["score"], 100)

    def test_extreme_rejection_wick_is_blocked(self):
        result = self.evaluate(opposing_wick_ratio=0.90)
        self.assertEqual(result["signal"], "WAIT")
        self.assertEqual(result["fakeout_protection"], "BLOCKED")


    def test_supreme_predicts_call_before_di_cross_when_velocity_supports(self):
        result = self.evaluate(
            plus_di=5.0, minus_di=30.0,
            di_velocity=2.5, di_acceleration=1.5,
            fractal_up_arrow=True, fractal_down_arrow=False,
        )
        self.assertEqual(result["di_direction"], "PUT")
        self.assertEqual(result["signal"], "CALL")
        self.assertTrue(result["early_prediction"])
        velocity = next(v for v in result["votes"] if v["indicator"] == "SUPREME DI VOTE")
        acceleration = next(v for v in result["votes"] if v["indicator"] == "SUPREME DI VOTE")
        self.assertEqual(velocity["direction"], "PUT")
        self.assertIn("velocity 7.0/7 (CALL", velocity["detail"])
        self.assertIn("acceleration 3.0/3 (CALL", velocity["detail"])

    def test_supreme_will_not_early_signal_without_candle_confirmation(self):
        result = self.evaluate(
            plus_di=5.0, minus_di=30.0,
            di_velocity=2.5, di_acceleration=1.5,
            supreme_side="CALL", supreme_strength=0.9,
            supreme_cross_approaching=True,
            supreme_candle_pressure=-0.6,
            supreme_candle_pressure_side="PUT",
            supreme_early_threshold=0.11,
        )
        self.assertFalse(result["early_prediction"])
        self.assertNotEqual(result["signal"], "CALL")

    def test_supreme_will_not_early_signal_if_cross_is_not_approaching(self):
        result = self.evaluate(
            plus_di=5.0, minus_di=30.0,
            di_velocity=2.5, di_acceleration=1.5,
            supreme_side="CALL", supreme_strength=0.9,
            supreme_cross_approaching=False,
            supreme_early_threshold=0.11,
        )
        self.assertFalse(result["early_prediction"])
        self.assertNotEqual(result["signal"], "CALL")

    def test_volatility_expansion_allows_earlier_di_led_reversal_prediction(self):
        result = self.evaluate(
            plus_di=5.0, minus_di=30.0,
            di_velocity=2.5, di_acceleration=1.5,
            supreme_side="CALL", supreme_strength=0.30,
            supreme_early_threshold=0.11,
            volatility_state="EXPANDING", volatility_expanding=True,
            atr_expansion_ratio=1.18, volatility_score=0.45,
        )
        self.assertEqual(result["signal"], "CALL")
        self.assertTrue(result["early_prediction"])
        supreme = next(v for v in result["votes"] if v["indicator"] == "SUPREME INDICATOR")
        self.assertIn("ATR(7) EXPANDING", supreme["detail"])

    def test_volatility_alone_cannot_create_directional_early_signal(self):
        result = self.evaluate(
            plus_di=5.0, minus_di=30.0,
            di_velocity=-2.5, di_acceleration=-1.5,
            supreme_side="CALL", supreme_strength=0.9,
            supreme_early_threshold=0.11,
            volatility_state="RAPID EXPANSION", volatility_expanding=True,
        )
        self.assertNotEqual(result["signal"], "CALL")
        self.assertFalse(result["early_prediction"])
        self.assertIn(result["signal"], ("PUT", "WAIT"))

    def test_di_direction_is_authoritative_over_opposing_support(self):
        result = self.evaluate(
            plus_di=5.0, minus_di=30.0,
            di_velocity=-2.5, di_acceleration=-1.5,
            fractal_up_arrow=True, fractal_down_arrow=False,
            vortex_plus=1.5, vortex_minus=1.0,
            ema9=3.0, ema21=2.0, macd_hist=0.9,
        )
        self.assertEqual(result["di_direction"], "PUT")
        self.assertEqual(result["signal"], "PUT")
        self.assertEqual(result["di_direction"], "PUT")
        self.assertEqual(result["call_score"], 0)
        self.assertGreater(result["put_score"], 0)


    def test_acceleration_cannot_reward_a_converging_di_spread(self):
        result = self.evaluate(
            plus_di=30.0, minus_di=5.0,
            di_velocity=-1.0, di_acceleration=2.0,
            fractal_up_arrow=False, fractal_down_arrow=False,
        )
        velocity = next(v for v in result["votes"] if v["indicator"] == "SUPREME DI VOTE")
        acceleration = next(v for v in result["votes"] if v["indicator"] == "SUPREME DI VOTE")
        self.assertIn("velocity 2.8/7 (PUT", velocity["detail"])
        self.assertIn("acceleration 0.0/3 (WAIT", acceleration["detail"])

    def test_wide_x_stage_requires_widening(self):
        result = self.evaluate(di_velocity=2.5, di_acceleration=1.5)
        self.assertEqual(result["setup_stage"], "WIDE X CONFIRMED")
        self.assertTrue(result["wide_x"])
        self.assertTrue(result["fractal_confirms_di"])

    def test_signal_only_is_always_preserved(self):
        result = self.evaluate()
        self.assertFalse(result["automatic_execution"])
        self.assertEqual(result["mode"], "SIGNAL_ONLY")


if __name__ == "__main__":
    unittest.main()
