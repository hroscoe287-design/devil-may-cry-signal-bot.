import unittest

from engine import DMCSignalEngine
from test_engine import sample_values


class SignalSafetyRegressionTests(unittest.TestCase):
    def evaluate(self, **overrides):
        values = sample_values(**overrides)
        return DMCSignalEngine().evaluate({"ready": True, "values": values})

    def test_missing_di_returns_wait_with_dashboard_schema(self):
        result = self.evaluate(plus_di=None)
        self.assertEqual(result["signal"], "WAIT")
        self.assertIn("+DI/-DI unavailable", result["reason"])
        for key in ("direction_dominator", "future_sight", "bollinger_squeeze",
                    "fakeout_protection", "settings", "automatic_execution", "mode"):
            self.assertIn(key, result)
        self.assertFalse(result["automatic_execution"])
        self.assertEqual(result["mode"], "SIGNAL_ONLY")

    def test_vote_below_minimum_fraction_keeps_points_but_counts_as_wait(self):
        result = self.evaluate(di_fractal_ai={
            "trained": True, "trigger": True, "direction": "CALL",
            "p_continue": 0.20, "take": True,
        })
        vote = next(v for v in result["votes"]
                    if v["indicator"] == "DI FRACTAL CONTINUATION AI")
        self.assertEqual(vote["points"], 12.0)
        self.assertEqual(vote["direction"], "WAIT")

    def test_confirmed_fractal_expires_after_maximum_age(self):
        result = self.evaluate(fractal_last_arrow_side="CALL",
                               fractal_last_arrow_age=6)
        vote = next(v for v in result["votes"] if v["indicator"] == "Fractal")
        self.assertEqual(vote["points"], 0)
        self.assertEqual(vote["direction"], "WAIT")

    def test_probability_requires_at_least_one_hundred_resolved_signals(self):
        baseline = self.evaluate()
        score = baseline["score"]
        bucket = ("50-59" if 50 <= score < 60 else "60-69" if score < 70 else
                  "70-79" if score < 80 else "80-89" if score < 90 else "90-100")
        stats = {"buckets": {bucket: {"count": 99, "hit_rate": 0.80}}}
        insufficient = self.evaluate(outcome_stats=stats)
        self.assertIsNone(insufficient["win_probability"])
        self.assertEqual(insufficient["probability_label"], "INSUFFICIENT DATA")
        stats["buckets"][bucket]["count"] = 100
        sufficient = self.evaluate(outcome_stats=stats)
        self.assertEqual(sufficient["win_probability"], 80.0)

    def test_raw_score_reports_points_for_di_final_side(self):
        result = self.evaluate()
        self.assertEqual(result["di_direction"], "CALL")
        self.assertEqual(result["raw_score"], result["raw_call_score"])


if __name__ == "__main__":
    unittest.main()
