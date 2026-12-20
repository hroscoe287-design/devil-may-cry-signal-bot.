import time
import unittest

from indicators import calculate


def candles_with_final_direction(direction="CALL"):
    now = int(time.time()) - 3600
    rows = []
    price = 100.0
    for i in range(45):
        if direction == "CALL":
            open_price = price
            close = price + 0.15
            high = close + 0.05
            low = open_price - 0.05
        else:
            open_price = price
            close = price - 0.15
            high = open_price + 0.05
            low = close - 0.05
        rows.append({
            "ts": now + i * 60,
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": 1.0,
        })
        price = close
    # Make the final completed bar a decisive close beyond the prior bar's range.
    last = rows[-1]
    prior = rows[-2]
    if direction == "CALL":
        last["open"] = prior["close"]
        last["close"] = prior["high"] + 0.20
        last["high"] = last["close"] + 0.05
        last["low"] = last["open"] - 0.05
    else:
        last["open"] = prior["close"]
        last["close"] = prior["low"] - 0.20
        last["low"] = last["close"] - 0.05
        last["high"] = last["open"] + 0.05
    return rows


class SupremeCandlePredictorTests(unittest.TestCase):
    def test_bullish_candle_sequence_is_detected(self):
        result = calculate(candles_with_final_direction("CALL"), 60)
        self.assertTrue(result["ready"])
        values = result["values"]
        self.assertTrue(values["future_sight_ready"])
        self.assertEqual(values["future_sight_candles_used"], 30)
        self.assertGreater(values["future_sight"]["dominance"], 0)
        self.assertGreater(values["supreme_candle_pressure"], 0.15)
        self.assertEqual(values["supreme_candle_pressure_side"], "CALL")
        self.assertEqual(values["supreme_candle_pattern"], "BULLISH BREAKOUT")
        self.assertEqual(values["williams_period"], 9)
        self.assertEqual(values["bulls_power_ema_period"], 11)
        self.assertEqual(values["vortex_period"], 10)
        self.assertIn("vortex_cross_approaching", values)
        self.assertIn("vortex_projected_spread", values)
        self.assertIsNotNone(values["williams_r"])
        self.assertIsNotNone(values["bulls_power"])
        self.assertIsNotNone(values["supreme_roc"])
        self.assertGreater(values["supreme_components"]["di_persistence"], 0.0)

    def test_bearish_candle_sequence_is_detected(self):
        result = calculate(candles_with_final_direction("PUT"), 60)
        self.assertTrue(result["ready"])
        values = result["values"]
        self.assertTrue(values["future_sight_ready"])
        self.assertEqual(values["future_sight_candles_used"], 30)
        self.assertLess(values["future_sight"]["dominance"], 0)
        self.assertLess(values["supreme_candle_pressure"], -0.15)
        self.assertEqual(values["supreme_candle_pressure_side"], "PUT")
        self.assertEqual(values["supreme_candle_pattern"], "BEARISH BREAKDOWN")


if __name__ == "__main__":
    unittest.main()
