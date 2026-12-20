import unittest

from tick_features import TickFeatureTracker


class TickFeatureTests(unittest.TestCase):
    def test_windows_velocity_reversal_and_realized_volatility_use_ticks(self):
        tracker = TickFeatureTracker()
        tracker.update(100.0, 100.0)
        tracker.update(101.0, 101.0)
        tracker.update(102.0, 102.0)
        tracker.update(101.0, 103.0)
        features = tracker.snapshot(now=103.0)
        self.assertEqual(features["tick_up_ratio_5s"], 2 / 3)
        self.assertEqual(features["tick_up_ratio_10s"], 2 / 3)
        self.assertAlmostEqual(features["tick_velocity_per_second"], 1 / 3)
        self.assertEqual(features["seconds_since_direction_reversal"], 0.0)
        self.assertIsNotNone(features["tick_realized_volatility_20"])

    def test_empty_tracker_reports_unavailable_not_synthetic_values(self):
        features = TickFeatureTracker().snapshot(now=10.0)
        self.assertIsNone(features["tick_up_ratio_5s"])
        self.assertIsNone(features["tick_velocity_per_second"])
        self.assertIsNone(features["tick_realized_volatility_20"])


if __name__ == "__main__":
    unittest.main()
