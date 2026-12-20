import json
import os
import sqlite3
import tempfile
import unittest

from train_model import load_dataset, walk_forward


class OfflineModelTrainingTests(unittest.TestCase):
    def test_labels_use_i_plus_2_close_and_walk_forward_is_purged(self):
        handle, path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        try:
            with sqlite3.connect(path) as con:
                con.execute("""CREATE TABLE candle_features (
                    candle_ts INTEGER, asset TEXT, timeframe TEXT,
                    open REAL, close REAL, features_json TEXT)""")
                rows = []
                for i in range(140):
                    close = 100.1 if i % 2 == 0 else 99.9
                    features = json.dumps({
                        "indicator_strength": float(i % 9),
                        "tick_velocity_per_second": float((i % 5) - 2),
                    })
                    rows.append((i * 60, "EURUSD_otc", "60s", 100.0, close, features))
                con.executemany("INSERT INTO candle_features VALUES (?,?,?,?,?,?)", rows)
            X, y, meta = load_dataset(path)
            self.assertEqual(len(y), 138)
            self.assertEqual(int(y[0]), 1)  # close of candle 2 > open of candle 1
            self.assertIn("tick_velocity_per_second", X.columns)
            results = walk_forward(X, y, meta, min_train=20, folds=3)
            self.assertEqual(set(results), {"logistic_regression", "gradient_boosting"})
            for result in results.values():
                self.assertEqual(result["final_offline_fit_rows"], len(y))
                self.assertFalse(result["final_model_saved"])
                self.assertTrue(result["calibration"])
                self.assertEqual(result["break_even_reference"], 0.541)
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
