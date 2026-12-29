import unittest

from engine import DMCSignalEngine


def sample_values(**overrides):
    values = {
        "plus_di": 30.0, "minus_di": 5.0, "plus_di_prev": 28.0, "minus_di_prev": 4.0, "adx": 25.0,
        "adx_prev": 23.5, "adx_prev2": 22.5,
        "di_spread_prev": 24.0, "di_spread_prev2": 22.0,
        "di_velocity": 2.5, "di_acceleration": 1.5,
        "fractal_up_arrow": False, "fractal_down_arrow": True,
        "fractal_early_up_arrow": False, "fractal_early_down_arrow": False,
        "fractal_last_arrow_side": "CALL", "fractal_last_arrow_age": 2,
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
        "supreme_early_threshold": 0.15, "atr_period": 14,
        "atr_expansion_ratio": 1.40, "di_spread_strength": 100.0,
        "di_spread_strength_state": "WIDENING",
        "di_spread_strength_components": {"gap_size": 35, "expansion": 25, "acceleration": 15, "stability": 15, "gap_retention": 10},
        "volatility_score": 0.0,
        "volatility_state": "NORMAL", "volatility_expanding": False,
        "flow_efficiency_ratio": 0.8, "flow_choppiness": 35.0,
        "flow_side": "CALL", "flow_momentum_exhaustion": False,
        "flow_er_period": 10, "flow_chop_period": 14,
        "fractal_period": 2, "aroon_period": 5,
        "osma_fast": 2, "osma_slow": 3, "osma_signal_period": 2,
        "bollinger_period": 10, "bollinger_deviation": 1.9,
        "bbw_period": 20, "bbw_deviation": 2.0, "bbw_width": 4.0,
        "bbw_change_5_pct": 25.0, "bbw_slope": 0.4, "bbw_slope_pct": 10.0,
        "bbw_acceleration": 0.2, "bbw_expanding": True,
        "bbw_accelerating": True, "bbw_squeeze": False, "bbw_squeeze_release": True,
    }
    values.update(overrides)
    return values



class DanteSixHundredSeventyPointTests(unittest.TestCase):
    def evaluate(self, **overrides):
        return DMCSignalEngine().evaluate({
            "ready": True, "values": sample_values(**overrides)
        })

    def vote(self, result, name):
        return next(v for v in result["votes"] if v["indicator"] == name)

    def test_full_indicator_budget_includes_ai_super_x_and_buyer_seller_ai(self):
        weights = DMCSignalEngine.WEIGHTS
        self.assertEqual(weights["SUPREME DI VOTE"], 110)
        self.assertEqual(weights["DI Spread Strength"], 85)
        self.assertEqual(weights["Vortex"], 50)
        self.assertEqual(weights["Fractal"], 40)
        self.assertEqual(weights["Williams %R"], 40)
        self.assertEqual(weights["Bulls Power"], 40)
        self.assertEqual(weights['ATR'], 20)
        self.assertEqual(weights["DIRECTION DOMINATOR"], 200)
        self.assertEqual(weights["AI SUPER X"], 300)
        self.assertEqual(weights["BUYER vs SELLER DOMINANCE AI"], 150)
        self.assertEqual(sum(weights.values()), 2360)
        self.assertEqual({key for key, value in weights.items() if value > 0},
                         {"SUPREME DI VOTE", "DI Spread Strength", "Vortex", "Fractal",
                          "Williams %R", "Bulls Power", "ATR", "Bollinger Bandwidth",
                          "LOGOS • MARKET STRUCTURE", "LOGOS • MOMENTUM",
                          "LOGOS • VOLATILITY", "LOGOS • PRICE ACTION",
                          "DIRECTION DOMINATOR", "DI DOMINATOR",
                          "FUTURE SIGHT • CANDLE DOMINANCE",
                          "FUTURE SIGHT • MOMENTUM ACCELERATION",
                          "FUTURE SIGHT • SWING STRUCTURE",
                          "FUTURE SIGHT • WICK REJECTION",
                          "FUTURE SIGHT • BREAKOUT PRESSURE",
                          "FUTURE SIGHT • REVERSAL / CONTINUATION", "MOMENTUM PERSISTENCE",
                           "DI FRACTAL CONTINUATION AI", "BUYER vs SELLER DOMINANCE AI", "AI SUPER X", "ZigZag", "APEX • ADAPTIVE MARKET MODEL"})

    def test_all_scored_votes_include_direction_dominator(self):
        result = self.evaluate()
        self.assertEqual({v["indicator"] for v in result["votes"]},
                         {"SUPREME DI VOTE", "DI Spread Strength", "Fractal", "Vortex",
                          "Williams %R", "Bulls Power", "ATR", "Bollinger Bandwidth",
                          "LOGOS • MARKET STRUCTURE", "LOGOS • MOMENTUM",
                          "LOGOS • VOLATILITY", "LOGOS • PRICE ACTION",
                          "DIRECTION DOMINATOR", "DI DOMINATOR",
                          "FUTURE SIGHT • CANDLE DOMINANCE",
                          "FUTURE SIGHT • MOMENTUM ACCELERATION",
                          "FUTURE SIGHT • SWING STRUCTURE",
                          "FUTURE SIGHT • WICK REJECTION",
                          "FUTURE SIGHT • BREAKOUT PRESSURE",
                          "FUTURE SIGHT • REVERSAL / CONTINUATION", "MOMENTUM PERSISTENCE",
                          "DI FRACTAL CONTINUATION AI", "BUYER vs SELLER DOMINANCE AI", "AI SUPER X", "ZigZag", "APEX • ADAPTIVE MARKET MODEL"})
        self.assertEqual(sum(v["max_points"] for v in result["votes"]), 1560)
        self.assertEqual(sum(v["indicator"] == "DIRECTION DOMINATOR" for v in result["votes"]), 1)


    def test_ai_super_x_scores_300_points_and_reports_selected_timeframe_hold(self):
        result = self.evaluate(
            selected_timeframe_seconds=15,
            di_expected_hold_seconds=45,
            di_velocity=5.0,
            di_acceleration=3.0,
            atr_expansion_ratio=2.0,
        )
        vote = self.vote(result, "AI SUPER X")
        self.assertEqual(vote["direction"], "CALL")
        self.assertEqual(vote["max_points"], 300)
        self.assertGreater(vote["points"], 0)
        sx = result["wide_x_momentum"]
        self.assertEqual(sx["selected_timeframe_seconds"], 15)
        self.assertEqual(sx["expected_hold_seconds"], 45)
        self.assertIn("CALL", sx["verdict"])
        self.assertIn("45s", vote["detail"])

    def test_super_x_direction_follows_rising_di_leader_and_stays_weak_if_not_rising(self):
        rising_call = self.evaluate(
            plus_di=30.0, minus_di=5.0, plus_di_prev=28.0, minus_di_prev=4.0,
            di_velocity=2.0, di_acceleration=1.0,
            selected_timeframe_seconds=15,
        )
        call_vote = self.vote(rising_call, "AI SUPER X")
        self.assertEqual(call_vote["direction"], "CALL")
        self.assertTrue(rising_call["wide_x_momentum"]["leading_di_rising"])
        self.assertEqual(rising_call["wide_x_momentum"]["leading_di_line"], "+DI")

        falling_call_leader = self.evaluate(
            plus_di=30.0, minus_di=5.0, plus_di_prev=31.0, minus_di_prev=4.0,
            di_velocity=2.0, di_acceleration=1.0,
            selected_timeframe_seconds=15,
        )
        weak_vote = self.vote(falling_call_leader, "AI SUPER X")
        self.assertEqual(weak_vote["direction"], "CALL")
        self.assertIn("WEAK", falling_call_leader["wide_x_momentum"]["verdict"])
        self.assertLessEqual(weak_vote["points"], 104.7)

        rising_put = self.evaluate(
            plus_di=5.0, minus_di=30.0, plus_di_prev=4.0, minus_di_prev=28.0,
            di_velocity=-2.0, di_acceleration=-1.0,
            selected_timeframe_seconds=15,
        )
        put_vote = self.vote(rising_put, "AI SUPER X")
        self.assertEqual(put_vote["direction"], "PUT")
        self.assertEqual(rising_put["wide_x_momentum"]["leading_di_line"], "-DI")
        self.assertTrue(rising_put["wide_x_momentum"]["leading_di_rising"])

    def test_di_fractal_ai_only_scores_when_trained_and_aligned_with_di(self):
        result = self.evaluate(di_fractal_ai={
            "trained": True, "trigger": True, "direction": "CALL",
            "p_continue": 0.75, "take": True, "events": 120,
            "status": "TRAINED"
        })
        vote = self.vote(result, "DI FRACTAL CONTINUATION AI")
        self.assertEqual(vote["direction"], "CALL")
        self.assertEqual(vote["points"], 45.0)
        self.assertEqual(vote["max_points"], 60)

        result = self.evaluate(plus_di=5.0, minus_di=30.0, di_fractal_ai={
            "trained": True, "trigger": True, "direction": "CALL",
            "p_continue": 0.99, "take": True, "events": 120,
            "status": "TRAINED"
        })
        vote = self.vote(result, "DI FRACTAL CONTINUATION AI")
        self.assertEqual(vote["direction"], "WAIT")
        self.assertEqual(vote["points"], 0.0)

    def test_di_fractal_ai_untrained_never_scores(self):
        result = self.evaluate(di_fractal_ai={
            "trained": False, "trigger": True, "direction": "CALL",
            "p_continue": 0.99, "take": True, "events": 0,
            "status": "NOT TRAINED"
        })
        vote = self.vote(result, "DI FRACTAL CONTINUATION AI")
        self.assertEqual(vote["direction"], "WAIT")
        self.assertEqual(vote["points"], 0.0)

    def test_full_aligned_setup_normalizes_to_100(self):
        result = self.evaluate(di_spread_prev=20.0)
        self.assertEqual(result["signal"], "CALL")
        self.assertAlmostEqual(result["raw_score"], sum(v["points"] for v in result["votes"] if v["direction"] == "CALL"), places=1)
        consensus_names = set(result["consensus_vote_indicators"])
        qualifying_call = sum(1 for v in result["votes"]
                              if v["indicator"] in consensus_names and v["direction"] == "CALL")
        active_directional = sum(1 for v in result["votes"]
                                 if v["indicator"] in consensus_names
                                 and v["direction"] in ("CALL", "PUT"))
        self.assertEqual(result["score"], round(qualifying_call * 100 / active_directional, 1))
        self.assertEqual(result["consensus_denominator"], active_directional)
        self.assertEqual(result["agreement_total"], active_directional)
        self.assertEqual(result["vote_agreement_minimum_points_ratio"], 0.25)
        self.assertEqual(result["score_max"], 2360)
        future_votes = [v for v in result["votes"] if v["indicator"].startswith("FUTURE SIGHT")]
        self.assertEqual(len(future_votes), 6)
        self.assertEqual(sum(v["max_points"] for v in future_votes), 180)
        self.assertFalse(result["automatic_execution"])

    def test_wait_votes_are_excluded_from_directional_consensus_denominator(self):
        result = self.evaluate(ema9=2.0, ema21=1.0, di_spread_prev=20.0)
        self.assertEqual(result["consensus_denominator"], result["active_directional_votes"])
        self.assertGreater(result["wait_vote_count"], 0)
        qualifying = sum(1 for v in result["votes"]
                         if v["direction"] == "CALL"
                         and v["points"] >= 0.25 * v["max_points"])
        active = sum(1 for v in result["votes"]
                     if v["direction"] in ("CALL", "PUT")
                     and v["points"] >= 0.25 * v["max_points"])
        self.assertEqual(result["score"], round(100.0 * qualifying / active, 1))

    def test_bbw_expansion_gets_15_points_and_does_not_choose_direction(self):
        result = self.evaluate()
        vote = self.vote(result, "Bollinger Bandwidth")
        self.assertEqual(vote["points"], 15.0)
        self.assertEqual(vote["direction"], "CALL")
        result = self.evaluate(plus_di=5.0, minus_di=30.0)
        vote = self.vote(result, "Bollinger Bandwidth")
        self.assertEqual(vote["direction"], "PUT")
        self.assertEqual(result["di_direction"], "PUT")

    def test_di_line_on_top_is_the_only_supreme_di_vote(self):
        result = self.evaluate(di_velocity=-1.0, di_acceleration=-0.5)
        vote = self.vote(result, "SUPREME DI VOTE")
        self.assertEqual(result["di_direction"], "CALL")
        self.assertEqual(vote["direction"], "CALL")
        self.assertIn("DI LEADER ONLY", vote["detail"])
        self.assertNotIn("velocity", vote["detail"].lower())
        self.assertIn("/110", vote["detail"])

    def test_minus_di_on_top_means_put_even_if_supreme_predicts_call(self):
        result = self.evaluate(
            plus_di=5.0, minus_di=30.0,
            di_spread_prev=-20.0, di_spread_prev2=-15.0,
            di_velocity=-2.5, di_acceleration=-1.5,
            fractal_up_arrow=True, fractal_down_arrow=False,
            supreme_side="CALL", supreme_strength=1.0,
            supreme_cross_approaching=True,
            supreme_candle_pressure_side="CALL",
        )
        self.assertEqual(result["di_direction"], "PUT")
        self.assertEqual(self.vote(result, "SUPREME DI VOTE")["direction"], "PUT")
        self.assertNotEqual(result["signal"], "CALL")

    def test_main_adx_values_do_not_change_di_vote(self):
        high = self.evaluate(adx=50.0, adx_prev=48.0)
        low = self.evaluate(adx=5.0, adx_prev=30.0)
        self.assertEqual(self.vote(high, "SUPREME DI VOTE")["points"],
                         self.vote(low, "SUPREME DI VOTE")["points"])

    def test_confirmed_fractal_arrow_is_full_40_point_independent_vote(self):
        result = self.evaluate(
            fractal_last_arrow_side="PUT", fractal_last_arrow_age=4,
            fractal_up_arrow=False, fractal_down_arrow=False,
        )
        vote = self.vote(result, "Fractal")
        self.assertEqual(vote["direction"], "PUT")
        self.assertEqual(vote["points"], 40)
        self.assertEqual(vote["max_points"], 40)
        self.assertIn("PERSISTENT", vote["detail"])

    def test_stale_confirmed_fractal_loses_directional_credit(self):
        result = self.evaluate(
            fractal_last_arrow_side="PUT", fractal_last_arrow_age=12,
            fractal_up_arrow=False, fractal_down_arrow=False,
        )
        vote = self.vote(result, "Fractal")
        self.assertEqual(vote["direction"], "PUT")
        self.assertEqual(vote["points"], 0)
        self.assertEqual(vote["max_points"], 40)

    def test_provisional_fractal_arrow_gets_zero_credit(self):
        result = self.evaluate(
            fractal_last_arrow_side="WAIT", fractal_last_arrow_age=None,
            fractal_down_arrow=False, fractal_early_down_arrow=True,
            fractal_early_up_arrow=False,
        )
        vote = self.vote(result, "Fractal")
        self.assertEqual(vote["direction"], "WAIT")
        self.assertEqual(vote["points"], 0)
        self.assertEqual(vote["max_points"], 40)

    def test_fractal_vote_is_not_vetoed_by_di_disagreement(self):
        result = self.evaluate(
            fractal_last_arrow_side="PUT", fractal_last_arrow_age=5,
        )
        vote = self.vote(result, "Fractal")
        self.assertEqual(vote["direction"], "PUT")
        self.assertEqual(vote["points"], 40)
        self.assertFalse(result["fractal_confirms_di"])

    def test_di_spread_strength_rewards_gap_size_and_widening(self):
        result = self.evaluate(plus_di=30.0, minus_di=5.0, di_spread_prev=20.0)
        vote = self.vote(result, "DI Spread Strength")
        self.assertEqual(vote["direction"], "CALL")
        self.assertEqual(vote["max_points"], 85)
        self.assertEqual(vote["points"], 85.0)
        self.assertIn("WIDENING", vote["detail"])

    def test_di_spread_strength_gives_no_expansion_points_when_gap_shrinks(self):
        result = self.evaluate(plus_di=30.0, minus_di=5.0, di_spread_prev=30.0,
                               di_spread_strength=80.0, di_spread_strength_state="SHRINKING")
        vote = self.vote(result, "DI Spread Strength")
        self.assertEqual(vote["direction"], "CALL")
        self.assertEqual(vote["points"], 68.0)
        self.assertIn("SHRINKING", vote["detail"])

    def test_di_spread_strength_follows_the_line_on_top_for_direction(self):
        result = self.evaluate(plus_di=5.0, minus_di=30.0, di_spread_prev=-20.0)
        vote = self.vote(result, "DI Spread Strength")
        self.assertEqual(vote["direction"], "PUT")

    def test_vortex_spread_strength_scales_to_50_points(self):
        result = self.evaluate(vortex_plus=1.2, vortex_minus=1.0)
        vote = self.vote(result, "Vortex")
        self.assertEqual(vote["max_points"], 50)
        self.assertAlmostEqual(vote["points"], 20.0)

    def test_vortex_full_score_at_strong_aligned_spread(self):
        result = self.evaluate(vortex_plus=1.5, vortex_minus=1.0)
        self.assertEqual(self.vote(result, "Vortex")["points"], 50)

    def test_vortex_conflict_with_di_earns_no_points(self):
        result = self.evaluate(vortex_plus=1.0, vortex_minus=1.5)
        vote = self.vote(result, "Vortex")
        self.assertEqual(vote["direction"], "WAIT")
        self.assertEqual(vote["points"], 0)

    def test_candle_fakeout_filter_blocks_signal_without_changing_points(self):
        result = self.evaluate(candle_body_ratio=0.05)
        self.assertEqual(result["signal"], "WAIT")
        self.assertEqual(result["fakeout_protection"], "BLOCKED")
        self.assertAlmostEqual(result["raw_score"], sum(v["points"] for v in result["votes"] if v["direction"] == "CALL"), places=1)

    def test_extreme_rejection_wick_blocks_signal(self):
        result = self.evaluate(opposing_wick_ratio=0.90)
        self.assertEqual(result["signal"], "WAIT")
        self.assertEqual(result["fakeout_protection"], "BLOCKED")

    def test_direction_dominator_is_structure_led_with_weighted_confirmations(self):
        result = self.evaluate()
        vote = self.vote(result, "DIRECTION DOMINATOR")
        self.assertEqual(vote["max_points"], 200)
        self.assertEqual(len(result["direction_dominator"]["components"]), 6)
        self.assertEqual(vote["direction"], "CALL")
        self.assertIn("STRUCTURE-LED", vote["detail"])
        self.assertIn("STRUCTURE 50%", vote["detail"])

    def test_direction_dominator_structure_cannot_be_overruled_by_five_confirmations(self):
        result = self.evaluate(
            ema9=1.0, ema21=2.0,
            bulls_power=-2.0, supreme_candle_pressure=-1.0,
            supreme_roc=-0.10,
            vortex_velocity=-0.10, vortex_acceleration=-0.05, di_velocity=-2.5,
            williams_r=-20.0, williams_r_prev=-10.0,
            candle_direction="PUT",
            supreme_components={"di_persistence": -1.0},
            flow_efficiency_ratio=0.8,
        )
        vote = self.vote(result, "DIRECTION DOMINATOR")
        self.assertEqual(vote["direction"], "PUT")
        self.assertEqual(result["direction_dominator"]["signal"], "PUT")

    def test_direction_dominator_waits_when_structure_has_no_direction(self):
        result = self.evaluate(ema9=2.0, ema21=2.0)
        vote = self.vote(result, "DIRECTION DOMINATOR")
        self.assertEqual(vote["direction"], "WAIT")
        self.assertEqual(vote["points"], 0.0)


    def test_momentum_persistence_scores_live_diagnostic_without_fresh_trigger(self):
        result = DMCSignalEngine().evaluate({
            "ready": True, "values": sample_values(plus_di=5.0, minus_di=30.0)
        }, persistence={"trigger": False, "direction": "PUT", "mpi": 75.0,
                        "take": False, "regime_hit_rate": None})
        vote = self.vote(result, "MOMENTUM PERSISTENCE")
        self.assertEqual(vote["direction"], "PUT")
        self.assertEqual(vote["points"], 45.0)
        self.assertEqual(vote["max_points"], 60)
        self.assertIn("fresh setup=False", vote["detail"])

    def test_momentum_persistence_cannot_score_against_di_leader(self):
        result = DMCSignalEngine().evaluate({
            "ready": True, "values": sample_values(plus_di=5.0, minus_di=30.0)
        }, persistence={"trigger": False, "direction": "CALL", "mpi": 90.0,
                        "take": False, "regime_hit_rate": None})
        vote = self.vote(result, "MOMENTUM PERSISTENCE")
        self.assertEqual(vote["direction"], "WAIT")
        self.assertEqual(vote["points"], 0.0)

    def test_future_sight_tied_opposition_blocks_directional_action_without_changing_budget(self):
        result = self.evaluate(future_sight={
            "candles_used": 30, "dominance": 0.40,
            "momentum_acceleration": 0.35, "swing_structure": 0.0,
            "wick_rejection": 0.0, "breakout_pressure": -0.40,
            "reversal_continuation": -0.35,
        })
        self.assertEqual(result["di_direction"], "CALL")
        self.assertTrue(result["future_sight_conflict_blocked"])
        self.assertEqual(result["future_sight_aligned_votes"], 2)
        self.assertEqual(result["future_sight_opposing_votes"], 2)
        self.assertEqual(result["signal"], "WAIT")
        self.assertEqual(result["score_max"], 2360)
        self.assertFalse(result["automatic_execution"])

    def test_future_sight_conflict_does_not_block_when_aligned_votes_dominate(self):
        result = self.evaluate(future_sight={
            "candles_used": 30, "dominance": 0.70,
            "momentum_acceleration": 0.55, "swing_structure": 0.40,
            "wick_rejection": 0.0, "breakout_pressure": -0.20,
            "reversal_continuation": -0.15,
        })
        self.assertFalse(result["future_sight_conflict_blocked"])
        self.assertEqual(result["signal"], "CALL")

    def test_signal_only_mode_is_preserved(self):
        result = self.evaluate()
        self.assertFalse(result["automatic_execution"])
        self.assertEqual(result["mode"], "SIGNAL_ONLY")


if __name__ == "__main__":
    unittest.main()

class LogosLayerTests(unittest.TestCase):
    def test_four_logos_stages_add_exactly_120_maximum_points(self):
        result = DMCSignalEngine().evaluate({
            "ready": True,
            "values": sample_values(
                plus_di=30.0, minus_di=5.0, di_spread_prev=20.0,
                di_velocity=2.5, di_acceleration=1.5,
                vortex_plus=1.5, vortex_minus=1.0,
                vortex_velocity=0.10, vortex_acceleration=0.05,
                atr_expansion_ratio=1.40, bbw_expanding=True,
                bbw_slope_pct=10.0, bbw_change_5_pct=25.0,
                fractal_last_arrow_side="CALL", fractal_last_arrow_age=0,
                candle_body_ratio=0.65, opposing_wick_ratio=0.10,
            )
        })
        logos = [v for v in result["votes"] if v["indicator"].startswith("LOGOS")]
        self.assertEqual(len(logos), 4)
        self.assertEqual(sum(v["max_points"] for v in logos), 120)
        self.assertTrue(all(v["direction"] == "CALL" for v in logos))
        self.assertTrue(all(v["points"] <= v["max_points"] for v in logos))

    def test_logos_never_overrides_di_direction_or_execution_safety(self):
        result = DMCSignalEngine().evaluate({
            "ready": True,
            "values": sample_values(
                plus_di=5.0, minus_di=30.0,
                vortex_plus=1.5, vortex_minus=1.0,
                fractal_last_arrow_side="CALL", fractal_last_arrow_age=4,
            )
        })
        self.assertEqual(result["di_direction"], "PUT")
        self.assertNotEqual(result["signal"], "CALL")
        self.assertFalse(result["automatic_execution"])
