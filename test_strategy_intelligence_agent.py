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
    def test_requires_real_candle_history(self):
        result = StrategyIntelligenceAgent().analyze(make_candles(40), {"plus_di": 30, "minus_di": 10})
        self.assertEqual(result["decision"], "WAIT")
        self.assertEqual(result["status"], "WARMING UP")

    def test_does_not_choose_without_di_values(self):
        result = StrategyIntelligenceAgent().analyze(make_candles(), {})
        self.assertEqual(result["decision"], "WAIT")
        self.assertEqual(result["direction"], "WAIT")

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

    def test_automatic_execution_always_off(self):
        result = StrategyIntelligenceAgent().analyze(
            make_candles(), {"plus_di": 25, "minus_di": 10})
        self.assertFalse(result["automatic_execution"])


if __name__ == "__main__":
    unittest.main()
