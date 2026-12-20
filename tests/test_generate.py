import asyncio
import inspect
import math
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from apex_indicator import ApexConfig, drop_forming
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


def test_drop_forming_removes_in_progress_candle():
    candles = sample_candles(3, 10)
    closed = drop_forming(candles, 10, candles[-1]["ts"] + 9)
    assert len(closed) == 2
    assert closed[-1]["ts"] == candles[-2]["ts"]


def test_expired_generated_signal_is_wait():
    signal = {"signal": "CALL", "score": 82, "valid_until": 1000.0}
    expired = expire_generated(signal, 1000.01)
    assert expired["signal"] == "WAIT"
    assert expired["reason"] == "expired - press GENERATE"
    assert expired["win_probability"] is None


def test_generate_does_not_request_broker_or_sleep(tmp_path, monkeypatch):
    runtime = ApexRuntime(str(tmp_path / "signals.db"))
    runtime.configure("EURUSD_otc", "10s", 10)
    candles = sample_candles(180, 10)
    monkeypatch.setattr(time, "sleep", lambda *_: (_ for _ in ()).throw(AssertionError("sleep called")))

    async def run():
        return await runtime.generate(candles, candles[-1]["ts"] + 10, None,
                                      "EURUSD_otc", "10s")

    result = asyncio.run(run())
    assert result["automatic_execution"] is False
    source = Path("main.py").read_text()
    route = source.split('@app.post("/api/generate")', 1)[1].split('@app.post("/api/apex/train")', 1)[0]
    assert "request_history" not in route
    assert "asyncio.sleep" not in route
    assert "time.sleep" not in route


def test_generate_5000_candles_p95_under_100ms(tmp_path):
    runtime = ApexRuntime(str(tmp_path / "perf.db"))
    runtime.configure("EURUSD_otc", "10s", 10)
    candles = sample_candles(5000, 10)
    now_ts = candles[-1]["ts"] + 10

    async def run():
        timings = []
        for _ in range(25):
            start = time.perf_counter()
            result = await runtime.generate(candles, now_ts, None, "EURUSD_otc", "10s")
            timings.append((time.perf_counter() - start) * 1000)
            assert result["automatic_execution"] is False
        return sorted(timings)

    timings = asyncio.run(run())
    p95 = timings[math.ceil(0.95 * len(timings)) - 1]
    print(f"APEX 5,000-candle Generate p50={np.median(timings):.2f}ms p95={p95:.2f}ms max={max(timings):.2f}ms")
    assert p95 < 100.0


def test_apex_selftest_passes():
    result = subprocess.run([sys.executable, "apex_indicator.py", "selftest"],
                            capture_output=True, text=True, timeout=60)
    print(result.stdout)
    assert result.returncode == 0, result.stderr
    assert "SELFTEST PASSED" in result.stdout
