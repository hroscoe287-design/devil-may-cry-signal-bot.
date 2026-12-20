import time
import unittest

from indicators import calculate_future_sight


class BrokerTimestampTests(unittest.TestCase):
    def test_future_sight_uses_supplied_broker_time_for_candle_closure(self):
        start = int(time.time()) + 1000
        candles = []
        for index in range(30):
            opening = 1.1000 + index * 0.0001
            candles.append({
                "ts": start + index * 10,
                "open": opening,
                "high": opening + 0.0002,
                "low": opening - 0.0001,
                "close": opening + 0.0001,
            })
        broker_now = start + 30 * 10
        result = calculate_future_sight(candles, 10, now_ts=broker_now)
        self.assertEqual(result["candles_used"], 30)
        self.assertTrue(result["ready"])


if __name__ == "__main__":
    unittest.main()
