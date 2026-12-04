import unittest

from engine import DMCSignalEngine


def sample_values(**overrides):
    values = {
        "plus_di": 30.0, "minus_di": 10.0, "adx": 30.0,
        "di_velocity": 0.8, "di_acceleration": 0.1,
        "di_spread_prev": 18.0,
        "fractal_up_arrow": False, "fractal_down_arrow": True,
        "fractal_early_up_arrow": False, "fractal_early_down_arrow": False,
        "osma_hist": 1.2, "osma_hist_prev": 0.8,
        "aroon_up": 90.0, "aroon_down": 10.0, "aroon_spread_prev": 70.0,
        "jaw": 1.0, "teeth": 2.0, "lips": 3.0,
        "alligator_mouth_prev": 1.5, "price": 4.0,
        "candle_direction": "CALL", "candle_body_ratio": 0.6,
        "opposing_wick_ratio": 0.2,
        "ema9": 3.0, "ema21": 2.0,
        "macd_hist": 0.9, "macd_hist_prev": 0.4,
        "selected_timeframe_seconds": 10,
        "vortex_plus": 1.2, "vortex_minus": 0.8,
        "vortex_plus_prev": 0.9, "vortex_minus_prev": 0.8, "vortex_period": 9,
    }
    values.update(overrides)
    return values


class DanteAgreementJudgmentTests(unittest.TestCase):
    def evaluate(self, **overrides):
        return DMCSignalEngine().evaluate({
            "ready": True, "values": sample_values(**overrides)
        })

    def test_unanimous_eight_of_eight_is_100(self):
        result = self.evaluate()
        self.assertEqual(result["signal"], "CALL")
        self.assertEqual(result["agreement_count"], 8)
        self.assertEqual(result["score"], 100.0)

    def test_seven_of_eight_is_87_5(self):
        result = self.evaluate(vortex_plus=0.7, vortex_minus=1.3)
        self.assertEqual(result["signal"], "CALL")
        self.assertEqual(result["agreement_count"], 7)
        self.assertEqual(result["score"], 87.5)

    def test_five_of_eight_is_62_5_and_eligible(self):
        result = self.evaluate(aroon_up=10.0, aroon_down=90.0,
                               osma_hist=-1.2, macd_hist=-0.9, vortex_plus=1.2, vortex_minus=0.8)
        self.assertEqual(result["signal"], "CALL")
        self.assertEqual(result["agreement_count"], 5)
        self.assertEqual(result["score"], 62.5)

    def test_four_of_eight_waits(self):
        result = self.evaluate(aroon_up=10.0, aroon_down=90.0,
                               osma_hist=-1.2, vortex_plus=0.7, vortex_minus=1.3,
                               macd_hist=-0.9)
        self.assertEqual(result["signal"], "WAIT")
        self.assertEqual(result["agreement_count"], 4)
        self.assertEqual(result["score"], 50.0)

    def test_opposite_di_direction_does_not_flip_vote_majority(self):
        result = self.evaluate(plus_di=10.0, minus_di=30.0,
                               fractal_up_arrow=True,
                               fractal_down_arrow=False,
                               aroon_up=10.0, aroon_down=90.0,
                               osma_hist=-1.2, osma_hist_prev=-0.8,
                               jaw=3.0, teeth=2.0, lips=1.0,
                               price=0.5, ema9=2.0, ema21=3.0,
                               macd_hist=-0.9, macd_hist_prev=-0.4,
                               vortex_plus=0.7, vortex_minus=1.3, candle_direction="PUT")
        self.assertEqual(result["signal"], "PUT")
        self.assertEqual(result["agreement_count"], 8)
        self.assertFalse(result["automatic_execution"])

    def test_vortex_is_the_eighth_core_vote(self):
        result = self.evaluate()
        vortex = next(v for v in result["votes"] if v["indicator"] == "Vortex")
        self.assertEqual(len(result["votes"]), 8)
        self.assertEqual(result["agreement_count"], 8)
        self.assertEqual(result["agreement_total"], 8)
        self.assertEqual(result["score"], 100.0)
        self.assertEqual(vortex["points"], 12.5)

    def test_opposing_vortex_reduces_agreement_by_one(self):
        result = self.evaluate(vortex_plus=0.7, vortex_minus=1.3,
                               vortex_plus_prev=0.8, vortex_minus_prev=1.2)
        self.assertEqual(result["agreement_count"], 7)
        self.assertEqual(result["score"], 87.5)
        self.assertEqual(result["vortex_direction"], "PUT")

    def test_candle_quality_blocks_doji_fakeout(self):
        result = self.evaluate(candle_body_ratio=0.05)
        self.assertEqual(result["signal"], "WAIT")
        self.assertEqual(result["fakeout_protection"], "BLOCKED")
        self.assertEqual(result["fakeout_risk"], "HIGH")

    def test_candle_quality_blocks_extreme_rejection_wick(self):
        result = self.evaluate(opposing_wick_ratio=0.90)
        self.assertEqual(result["signal"], "WAIT")
        self.assertEqual(result["fakeout_protection"], "BLOCKED")

    def test_clean_aligned_candle_passes_quality_filter(self):
        result = self.evaluate(candle_body_ratio=0.65,
                               opposing_wick_ratio=0.10,
                               candle_direction="CALL")
        self.assertEqual(result["signal"], "CALL")
        self.assertEqual(result["candle_quality"], "HIGH")
        self.assertEqual(result["fakeout_protection"], "CLEAR")

    def test_signal_only_is_always_preserved(self):
        result = self.evaluate()
        self.assertFalse(result["automatic_execution"])
        self.assertEqual(result["mode"], "SIGNAL_ONLY")


if __name__ == "__main__":
    unittest.main()
