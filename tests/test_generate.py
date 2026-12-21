import asyncio
import math
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from apex_indicator import drop_forming
from apex_runtime import ApexRuntime, expire_generated


def sample_candles(n=5000, tf=10):
    rng = np.random.default_rng(91)
    ret = rng.normal(0.0, 0.0001, n)
    close = 1.08 * np.exp(np.cumsum(ret))
    open_ = np.r_[close[0], close[:-1]]
    wick = np.abs(rng.normal(0.00004, 0.00001, n))
    high = np.maximum(open_, close) + wick
    low = np.minimum(open_, close) - wick
    start = 1_700_000_000
    return [{"ts": start + i * tf, "open": float(open_[i]),
             "high": float(high[i]), "low": float(low[i]), "close": float(close[i])}
            for i in range(n)]


class GenerateTests(unittest.TestCase):
    def test_drop_forming_removes_in_progress_candle(self):
        candles = sample_candles(3, 10)
        closed = drop_forming(candles, 10, candles[-1]["ts"] + 9)
        self.assertEqual(len(closed), 2)
        self.assertEqual(closed[-1]["ts"], candles[-2]["ts"])

    def test_runtime_warms_up_with_64_real_closed_candles(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = ApexRuntime(str(Path(tmp) / "warmup.db"))
            runtime.configure("EURUSD_otc", "10s", 10)
            candles = sample_candles(64, 10)
            async def run():
                return await runtime.generate(candles, candles[-1]["ts"] + 10, None,
                                              "EURUSD_otc", "10s")
            result = asyncio.run(run())
            self.assertEqual(result["closed_candles"], 64)
            self.assertNotIn("WARM-UP", result["reason"])

    def test_runtime_rejects_signal_when_deadline_expires_during_analysis(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = ApexRuntime(str(Path(tmp) / "deadline.db"))
            runtime.configure("EURUSD_otc", "10s", 10)
            now_ts = time.time()
            candles = sample_candles(2, 10)

            def slow_evaluate(_candles, now_ts=None):
                time.sleep(0.04)
                return {
                    "signal": "CALL", "score": 82, "confidence": 82,
                    "entry_window": "OPEN", "entry_deadline_ts": now_ts + 0.01,
                    "valid_for_seconds": 10, "automatic_execution": False,
                    "mode": "SIGNAL_ONLY",
                }

            with patch.object(runtime.apex, "evaluate", side_effect=slow_evaluate):
                async def run():
                    return await runtime.generate(candles, now_ts, 1.08,
                                                  "EURUSD_otc", "10s", record_signal=False)
                result = asyncio.run(run())

            self.assertEqual(result["signal"], "WAIT")
            self.assertEqual(result["entry_window"], "LATE")
            self.assertEqual(result["probability_label"], "EXPIRED ENTRY WINDOW")

    def test_runtime_rejects_direction_without_broker_entry_deadline(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = ApexRuntime(str(Path(tmp) / "missing-deadline.db"))
            runtime.configure("EURUSD_otc", "10s", 10)
            candles = sample_candles(2, 10)

            def evaluate_without_deadline(_candles, now_ts=None):
                return {
                    "signal": "PUT", "score": 78, "confidence": 78,
                    "entry_window": "OPEN", "valid_for_seconds": 10,
                    "automatic_execution": False, "mode": "SIGNAL_ONLY",
                }

            with patch.object(runtime.apex, "evaluate", side_effect=evaluate_without_deadline):
                async def run():
                    return await runtime.generate(candles, time.time(), 1.08,
                                                  "EURUSD_otc", "10s", record_signal=False)
                result = asyncio.run(run())

            self.assertEqual(result["signal"], "WAIT")
            self.assertEqual(result["probability_label"], "NO SYNCHRONIZED ENTRY DEADLINE")

    def test_runtime_warmup_counter_matches_feature_ready_minimum(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = ApexRuntime(str(Path(tmp) / "minimum.db"))
            runtime.configure("EURUSD_otc", "10s", 10)
            candles = sample_candles(63, 10)
            async def run():
                return await runtime.generate(candles, candles[-1]["ts"] + 10, None,
                                              "EURUSD_otc", "10s")
            result = asyncio.run(run())
            self.assertIn("WARM-UP: 63/64", result["reason"])

    def test_expired_generated_signal_is_wait(self):
        signal = {"signal": "CALL", "score": 82, "valid_until": 1000.0}
        expired = expire_generated(signal, 1000.01)
        self.assertEqual(expired["signal"], "WAIT")
        self.assertEqual(expired["reason"], "expired - press GENERATE")
        self.assertIsNone(expired["win_probability"])

    def test_generate_does_not_request_broker_or_sleep(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = ApexRuntime(str(Path(tmp) / "signals.db"))
            runtime.configure("EURUSD_otc", "10s", 10)
            candles = sample_candles(180, 10)
            with patch("time.sleep", side_effect=AssertionError("sleep called")):
                async def run():
                    return await runtime.generate(candles, candles[-1]["ts"] + 10, None,
                                                  "EURUSD_otc", "10s")
                result = asyncio.run(run())
            self.assertFalse(result["automatic_execution"])
        source = Path("main.py").read_text()
        route = source.split('@app.post("/api/generate")', 1)[1].split('@app.post("/api/apex/train")', 1)[0]
        self.assertNotIn("request_history", route)
        self.assertNotIn("asyncio.sleep", route)
        self.assertNotIn("time.sleep", route)

    def test_generate_5000_candles_p95_under_100ms(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = ApexRuntime(str(Path(tmp) / "perf.db"))
            runtime.configure("EURUSD_otc", "10s", 10)
            candles = sample_candles(5000, 10)
            now_ts = candles[-1]["ts"] + 10

            async def run():
                timings = []
                for _ in range(25):
                    start = time.perf_counter()
                    result = await runtime.generate(candles, now_ts, None, "EURUSD_otc", "10s")
                    timings.append((time.perf_counter() - start) * 1000)
                    self.assertFalse(result["automatic_execution"])
                return sorted(timings)

            timings = asyncio.run(run())
            p95 = timings[math.ceil(0.95 * len(timings)) - 1]
            print("APEX 5,000-candle Generate p50={:.2f}ms p95={:.2f}ms max={:.2f}ms".format(
                float(np.median(timings)), p95, max(timings)))
            self.assertLess(p95, 100.0)

    def test_apex_selftest_passes(self):
        result = subprocess.run([sys.executable, "apex_indicator.py", "selftest"],
                                capture_output=True, text=True, timeout=60)
        print(result.stdout)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SELFTEST PASSED", result.stdout)


if __name__ == "__main__":
    unittest.main()
