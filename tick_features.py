"""Websocket-only rolling tick features for Dante.

Timestamps are local receipt times so broker clock skew cannot distort windows.
No candle OHLC data is read by this module.
"""
from collections import deque
import math
import time


class TickFeatureTracker:
    def __init__(self, max_age_seconds=30.0):
        self.max_age_seconds = float(max_age_seconds)
        self.samples = deque(maxlen=2000)
        self.last_direction = 0
        self.last_reversal_at = None

    def update(self, price, received_at=None):
        now = float(received_at if received_at is not None else time.time())
        value = float(price)
        if not math.isfinite(value) or value <= 0:
            return
        previous = self.samples[-1][1] if self.samples else None
        direction = 0 if previous is None or value == previous else (1 if value > previous else -1)
        if direction and self.last_direction and direction != self.last_direction:
            self.last_reversal_at = now
        if direction:
            self.last_direction = direction
        self.samples.append((now, value, direction))
        cutoff = now - self.max_age_seconds
        while self.samples and self.samples[0][0] < cutoff:
            self.samples.popleft()

    def snapshot(self, now=None):
        now = float(now if now is not None else time.time())
        rows = list(self.samples)
        def ratio(seconds):
            selected = [x for x in rows if x[0] >= now-seconds and x[2] != 0]
            return (sum(1 for x in selected if x[2] > 0) / len(selected)) if selected else None
        last20 = rows[-20:]
        returns = []
        for (_, p0, _), (_, p1, _) in zip(last20, last20[1:]):
            if p0 > 0 and p1 > 0:
                returns.append(math.log(p1/p0))
        rv = math.sqrt(sum(x*x for x in returns)) if returns else None
        if len(rows) >= 2:
            elapsed = max(1e-6, rows[-1][0] - rows[0][0])
            velocity = (rows[-1][1] - rows[0][1]) / elapsed
        else:
            velocity = None
        return {
            "tick_up_ratio_5s": ratio(5.0),
            "tick_up_ratio_10s": ratio(10.0),
            "tick_velocity_per_second": velocity,
            "seconds_since_direction_reversal": (max(0.0, now-self.last_reversal_at)
                                                   if self.last_reversal_at is not None else None),
            "tick_realized_volatility_20": rv,
            "tick_samples_20": len(last20),
            "tick_samples_10s": sum(1 for x in rows if x[0] >= now-10.0),
        }
