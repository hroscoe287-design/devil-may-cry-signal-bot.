import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from outcomes import OutcomeLogger
from backtest import run_backtest


class OutcomeLoggerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.logger = OutcomeLogger(Path(self.temp.name) / "test.db")

    def tearDown(self):
        self.logger.conn.close()
        self.temp.cleanup()

    def test_deduplicates_and_ties_are_losses_using_broker_time(self):
        first = self.logger.log_signal("EURUSD_otc", "10s", "CALL", 75, 1.25,
                                       20, [], candle_ts=100, expires_at=130)
        second = self.logger.log_signal("EURUSD_otc", "10s", "CALL", 75, 1.25,
                                        20, [], candle_ts=100, expires_at=130)
        self.assertEqual(first, second)
        _, inserted = self.logger.log_signal(
            "EURUSD_otc", "10s", "CALL", 75, 1.25, 20, [],
            candle_ts=100, expires_at=130, return_created=True)
        self.assertFalse(inserted)
        _, inserted_new = self.logger.log_signal(
            "EURUSD_otc", "10s", "CALL", 75, 1.25, 20, [],
            candle_ts=110, expires_at=140, return_created=True)
        self.assertTrue(inserted_new)
        self.assertEqual(self.logger.resolve_due("EURUSD_otc", 1.25, now_ts=129), 0)
        self.assertEqual(self.logger.resolve_due("EURUSD_otc", 1.25, now_ts=130), 1)
        stats = self.logger.stats_by_bucket("EURUSD_otc", "10s")
        self.assertEqual(stats["buckets"]["70-79"]["count"], 1)
        self.assertEqual(stats["buckets"]["70-79"]["wins"], 0)
        self.assertAlmostEqual(stats["break_even_rate"], 1 / 1.85)

    def test_call_and_put_resolve_against_entry(self):
        self.logger.log_signal("EURUSD_otc", "10s", "CALL", 82, 1.20, 10, [],
                               candle_ts=100, expires_at=110)
        self.logger.log_signal("EURUSD_otc", "10s", "PUT", 65, 1.30, 10, [],
                               candle_ts=101, expires_at=110)
        self.assertEqual(self.logger.resolve_due("EURUSD_otc", 1.25, now_ts=110), 2)
        stats = self.logger.stats_by_bucket("EURUSD_otc", "10s")
        self.assertEqual(stats["overall"]["count"], 2)
        self.assertEqual(stats["overall"]["wins"], 2)

    def test_candle_storage_is_deduplicated(self):
        candle = {"ts": 100, "open": 1.0, "high": 1.2, "low": 0.9, "close": 1.1}
        self.assertTrue(self.logger.save_candle("EURUSD_otc", "10s", candle))
        self.assertTrue(self.logger.save_candle("EURUSD_otc", "10s", candle))
        self.assertEqual(len(self.logger.candles("EURUSD_otc", "10s")), 1)

    def test_batch_candle_storage_is_idempotent(self):
        candles = [
            {"ts": 100, "open": 1.0, "high": 1.2, "low": 0.9, "close": 1.1},
            {"ts": 110, "open": 1.1, "high": 1.3, "low": 1.0, "close": 1.2},
        ]
        self.assertEqual(self.logger.save_candles("EURUSD_otc", "10s", candles), 2)
        self.assertEqual(self.logger.save_candles("EURUSD_otc", "10s", candles), 2)
        self.assertEqual(len(self.logger.candles("EURUSD_otc", "10s")), 2)


class BacktestTests(unittest.TestCase):
    def test_replay_includes_last_valid_expiry_candle(self):
        candles = [
            {"ts": i * 10, "open": opening, "high": high, "low": low, "close": close}
            for i, (opening, high, low, close) in enumerate([
                (10.0, 11.0, 9.0, 10.5),
                (10.0, 11.0, 9.0, 10.5),
                (10.0, 11.0, 9.0, 11.0),
                (10.0, 11.0, 9.0, 9.0),
            ])
        ]

        class FakeEngine:
            WEIGHTS = {"TEST VOTE": 10}

            def evaluate(self, result, persistence=None):
                return {"signal": "CALL", "score": 75}

        with patch("backtest.calculate", return_value={"ready": True, "values": {}}), \
             patch("backtest.DMCSignalEngine", return_value=FakeEngine()):
            result = run_backtest(candles, timeframe_seconds=10, expiry=2)

        self.assertEqual(result["70-79"]["signals"], 2)
        self.assertEqual(result["70-79"]["wins"], 1)


if __name__ == "__main__":
    unittest.main()
