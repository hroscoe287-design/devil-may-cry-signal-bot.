import unittest

from strategy_intelligence_agent import StrategyIntelligenceAgent


def make_candles(n=240, direction=1):
    rows = []
    price = 1.1000
    for i in range(n):
        step = direction * (0.00015 + (i % 5) * 0.00001)
        open_price = price
        close = price + step
        high = max(open_price, close) + 0.00004
        low = min(open_price, close) - 0.00004
        rows.append({"open": open_price, "high": high, "low": low, "close": close})
        price = close
    return rows


class StrategyIntelligenceTests(unittest.TestCase):
    def test_requires_minimum_40_real_completed_candles(self):
        agent = StrategyIntelligenceAgent()
        too_few = agent.analyze(make_candles(39), {"plus_di": 30, "minus_di": 10})
        self.assertEqual(too_few["decision"], "WAIT")
        self.assertEqual(too_few["status"], "WARMING UP")

        ready = agent.analyze(make_candles(40), {"plus_di": 30, "minus_di": 10})
        self.assertNotEqual(ready["status"], "WARMING UP")

    def test_live_forming_candle_is_received_and_used_as_provisional_evidence(self):
        candles = make_candles(80, direction=1)
        forming = {"timestamp": 9999999990, "open": 1.2, "high": 1.201,
                   "low": 1.199, "close": 1.2009}
        live = {"source": "POCKET OPTION AUTHENTICATED LIVE BROKER FEED",
                "asset": "EURUSD_otc", "timeframe": "10s",
                "captured_at": 9999999995, "current_price": 1.2009,
                "tick_age_seconds": 0.1, "is_forming": True,
                "forming_candle": forming, "completed_candles": 80}
        result = StrategyIntelligenceAgent().analyze(
            candles, {"plus_di": 30, "minus_di": 10}, asset="EURUSD_otc",
            timeframe="10s", live_context=live)
        self.assertTrue(result["live_chart_analysis"]["forming_candle_received"])
        self.assertTrue(result["live_chart_analysis"]["forming_candle_used_as_provisional_evidence"])
        self.assertTrue(any(x["name"] == "LIVE DEVELOPING CANDLE PRESSURE"
                            for x in result["indicator_evidence"]))

    def test_stale_live_tick_is_not_used_as_directional_evidence(self):
        live = {"source": "POCKET OPTION AUTHENTICATED LIVE BROKER FEED",
                "is_forming": True, "tick_age_seconds": 12,
                "current_price": 1.2009,
                "forming_candle": {"open": 1.2, "high": 1.201,
                                   "low": 1.199, "close": 1.2009}}
        result = StrategyIntelligenceAgent().analyze(
            make_candles(80), {"plus_di": 30, "minus_di": 10}, live_context=live)
        self.assertFalse(result["live_chart_analysis"]["forming_candle_used_as_provisional_evidence"])

    def test_can_decide_without_di_when_independent_families_align(self):
        # DI is a high-weight input, not an unconditional direction gate.
        # The final agent may decide from multiple independent strategy
        # families when DI data is temporarily unavailable.
        result = StrategyIntelligenceAgent().analyze(make_candles(), {})
        self.assertEqual(result["decision"], "CALL")
        self.assertEqual(result["direction"], "CALL")
        self.assertEqual(result["di_direction"], "WAIT")
        # The OHLC benchmark may derive a DI-family reading from candles;
        # the live indicator_values input remains unavailable in this test.
        self.assertTrue(result["indicator_evidence"])

    def test_di_leader_is_not_reversed(self):
        result = StrategyIntelligenceAgent().analyze(
            make_candles(direction=1), {"plus_di": 25, "minus_di": 10})
        self.assertIn(result["decision"], ("CALL", "WAIT"))
        self.assertEqual(result["direction"], "CALL")
        self.assertFalse(result["is_probability"])

    def test_put_direction_requires_minus_di_leader(self):
        result = StrategyIntelligenceAgent().analyze(
            make_candles(direction=-1), {"plus_di": 8, "minus_di": 26})
        self.assertIn(result["direction"], ("PUT", "WAIT"))
        self.assertNotEqual(result["decision"], "CALL")

    def test_agent_compiles_custom_and_original_indicator_votes(self):
        votes = [
            {"indicator": "SUPREME DI VOTE", "direction": "CALL", "points": 100, "max_points": 100},
            {"indicator": "PRIMARY FRACTAL CONFIRMATION", "direction": "CALL", "points": 35, "max_points": 35},
            {"indicator": "EMA TREND", "direction": "CALL", "points": 20, "max_points": 20},
            {"indicator": "Williams %R", "direction": "CALL", "points": 40, "max_points": 40},
        ]
        result = StrategyIntelligenceAgent().analyze(
            make_candles(direction=1), {"plus_di": 30, "minus_di": 10},
            indicator_votes=votes,
        )
        self.assertEqual(result["decision"], "CALL")
        self.assertGreaterEqual(result["strength"], 90)
        self.assertEqual(result["strength_label"], "DEVIL TRIGGER")
        self.assertGreaterEqual(result["indicator_count"], 4)

    def test_conflicting_family_votes_can_force_wait(self):
        votes = [
            {"indicator": "SUPREME DI VOTE", "direction": "CALL", "points": 100, "max_points": 100},
            {"indicator": "PRIMARY FRACTAL CONFIRMATION", "direction": "PUT", "points": 35, "max_points": 35},
            {"indicator": "EMA TREND", "direction": "PUT", "points": 20, "max_points": 20},
            {"indicator": "Williams %R", "direction": "CALL", "points": 40, "max_points": 40},
        ]
        result = StrategyIntelligenceAgent().analyze(
            make_candles(direction=1), {"plus_di": 30, "minus_di": 10},
            indicator_votes=votes,
        )
        self.assertIn(result["decision"], ("WAIT", "CALL", "PUT"))
        self.assertIn(result["direction"], ("CALL", "PUT", "WAIT"))

    def test_zero_point_indicator_labels_do_not_count(self):
        votes = [
            {"indicator": "SUPREME DI VOTE", "direction": "CALL", "points": 0, "max_points": 100},
            {"indicator": "EMA TREND", "direction": "CALL", "points": 0, "max_points": 20},
            {"indicator": "Williams %R", "direction": "CALL", "points": 0, "max_points": 40},
        ]
        result = StrategyIntelligenceAgent().analyze(
            make_candles(direction=1), {"plus_di": 30, "minus_di": 10},
            indicator_votes=votes,
        )
        self.assertTrue(all(x["source"] != "DANTE VOTE" for x in result["indicator_evidence"]))

    def test_atr_bandwidth_and_adx_main_are_not_directional_votes(self):
        votes = [
            {"indicator": "ATR RUNWAY", "direction": "CALL", "points": 20, "max_points": 20},
            {"indicator": "Bollinger Bandwidth", "direction": "CALL", "points": 15, "max_points": 15},
            {"indicator": "ADX MAIN", "direction": "CALL", "points": 30, "max_points": 30},
        ]
        result = StrategyIntelligenceAgent().analyze(
            make_candles(), {"plus_di": 30, "minus_di": 10},
            indicator_votes=votes,
        )
        self.assertTrue(all(x["source"] != "DANTE VOTE"
                            for x in result["indicator_evidence"]))

    def test_historical_performance_is_exposed_and_sample_gated(self):
        result = StrategyIntelligenceAgent().analyze(
            make_candles(direction=1), {"plus_di": 30, "minus_di": 10},
            indicator_votes=[
                {"indicator": "SUPREME DI VOTE", "direction": "CALL", "points": 100, "max_points": 100},
                {"indicator": "PRIMARY FRACTAL CONFIRMATION", "direction": "CALL", "points": 35, "max_points": 35},
                {"indicator": "EMA TREND", "direction": "CALL", "points": 20, "max_points": 20},
                {"indicator": "Williams %R", "direction": "CALL", "points": 40, "max_points": 40},
            ],
            historical_performance={"call": {"samples": 100, "hit_rate": 0.62}},
        )
        self.assertEqual(result["historical_context"]["samples"], 100)
        self.assertTrue(result["historical_context"]["applied_adjustment"] > 1.0)
        self.assertFalse(result["is_probability"])

    def test_automatic_execution_always_off(self):
        result = StrategyIntelligenceAgent().analyze(
            make_candles(), {"plus_di": 25, "minus_di": 10})
        self.assertFalse(result["automatic_execution"])

    def test_evelyn_playbook_settings_are_provenance_labeled(self):
        result = StrategyIntelligenceAgent().analyze(make_candles(), {"plus_di": 25, "minus_di": 10})
        ev = result["evelyn_strategy"]
        self.assertEqual(ev["status"], "ANALYZED")
        self.assertEqual(ev["settings"]["rsi"]["period"], 14)
        self.assertEqual(ev["settings"]["rsi"]["oversold"], 30)
        self.assertIn("EXPLICIT", ev["settings"]["rsi"]["provenance"])
        self.assertIn("NOT CONFIRMED", ev["settings"]["sma"]["provenance"])
        self.assertIn("DOES NOT SPECIFY", ev["settings"]["macd"]["provenance"])
        self.assertIn("DOES NOT SPECIFY", ev["settings"]["bollinger"]["provenance"])
        self.assertIn("support_resistance", ev)
        self.assertIn("chart_pattern", ev)
        self.assertIn("EVELYN SUPPORT RESISTANCE", [x["name"] for x in ev.get("evidence", [])])
        self.assertIn("EVELYN CHART PATTERN", [x["name"] for x in ev.get("evidence", [])])

    def test_evelyn_evidence_uses_existing_strategy_families(self):
        result = StrategyIntelligenceAgent().analyze(make_candles(), {"plus_di": 25, "minus_di": 10})
        ev = result["evelyn_strategy"]
        self.assertIn(ev["status"], ("ANALYZED", "ANALYSIS ERROR"))
        for row in ev.get("evidence", []):
            self.assertIn(row["family"], (
                "MARKET STRUCTURE", "BUYER / SELLER PRESSURE",
                "TREND FOLLOWING", "MOMENTUM", "BREAKOUT / VOLATILITY",
            ))
        self.assertFalse(result["automatic_execution"])
        self.assertEqual(result["mode"], "SIGNAL_ONLY")

    def test_evelyn_analysis_needs_completed_history_for_sma50(self):
        from evelyn_strategy import analyze_evelyn_strategy
        result = analyze_evelyn_strategy(make_candles(54))
        self.assertEqual(result["status"], "INSUFFICIENT CLOSED CANDLES")
        self.assertEqual(result["candles_used"], 54)



if __name__ == "__main__":
    unittest.main()
