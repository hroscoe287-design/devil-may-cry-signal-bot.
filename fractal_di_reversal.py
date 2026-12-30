"""Confirmed-fractal + DI-cross + strong reversal-candle setup.

Only completed OHLC candles are accepted. The current signal candle must close
before the setup can be emitted; the intended entry is the following candle.
ADX main-line values are deliberately ignored.
"""
from __future__ import annotations

import pandas as pd

from di_fractal_filter import dmi


def analyze_fractal_di_reversal(
    candles,
    di_period: int = 14,
    fractal_period: int = 3,
    average_body_period: int = 30,
    cross_lookback: int = 3,
    max_pivot_age: int = 12,
):
    """Return a confirmed CALL/PUT setup or a transparent WAIT diagnostic."""
    empty = {
        "trigger": False, "direction": "WAIT",
        "status": "NO QUALIFIED FRACTAL + DI + REVERSAL-CANDLE SETUP",
        "entry_timing": "WAIT FOR NEXT CANDLE AFTER SIGNAL CANDLE CLOSE",
    }
    if candles is None:
        return {**empty, "reason": "No completed candle history."}
    df = pd.DataFrame(candles).copy()
    required = {"open", "high", "low", "close"}
    if not required.issubset(df.columns):
        return {**empty, "reason": "OHLC fields are missing."}
    df = df.dropna(subset=list(required)).reset_index(drop=True)
    p = max(2, int(fractal_period))
    avg_n = max(2, int(average_body_period))
    cross_n = max(1, int(cross_lookback))
    if len(df) < max(avg_n + 1, 2 * p + cross_n + 2, di_period + 2):
        return {**empty, "reason": f"Need at least {max(avg_n + 1, 2 * p + cross_n + 2, di_period + 2)} completed candles."}

    op = df["open"].astype(float)
    hi = df["high"].astype(float)
    lo = df["low"].astype(float)
    cl = df["close"].astype(float)
    body = (cl - op).abs()
    average_body = body.shift(1).rolling(avg_n, min_periods=avg_n).mean().iloc[-1]
    latest_body = float(body.iloc[-1])
    if pd.isna(average_body) or latest_body <= float(average_body):
        return {**empty, "reason": "Latest closed candle body is not larger than the prior 30-candle average.",
                "body_size": latest_body,
                "average_body": None if pd.isna(average_body) else float(average_body),
                "average_period": avg_n}

    plus, minus, _adx_ignored = dmi(df, di_period)
    cross_start = max(1, len(df) - cross_n)
    cross_up = (plus > minus) & (plus.shift(1) <= minus.shift(1))
    cross_down = (minus > plus) & (minus.shift(1) <= plus.shift(1))
    recent_up = [i for i in range(cross_start, len(df)) if bool(cross_up.iloc[i])]
    recent_down = [i for i in range(cross_start, len(df)) if bool(cross_down.iloc[i])]

    # The pivot is confirmed only after fractal_period candles have closed to
    # its right. The forming candle is never supplied to this function.
    last_confirmable = len(df) - 1 - p
    first_pivot = max(p, last_confirmable - max(1, int(max_pivot_age)) + 1)
    low_pivots, high_pivots = [], []
    for i in range(first_pivot, last_confirmable + 1):
        left = slice(i - p, i)
        right = slice(i + 1, i + p + 1)
        if float(lo.iloc[i]) < float(lo.iloc[left].min()) and float(lo.iloc[i]) < float(lo.iloc[right].min()):
            low_pivots.append(i)
        if float(hi.iloc[i]) > float(hi.iloc[left].max()) and float(hi.iloc[i]) > float(hi.iloc[right].max()):
            high_pivots.append(i)

    candle_side = "CALL" if cl.iloc[-1] > op.iloc[-1] else "PUT" if cl.iloc[-1] < op.iloc[-1] else "WAIT"
    current_di_side = "CALL" if plus.iloc[-1] > minus.iloc[-1] else "PUT" if minus.iloc[-1] > plus.iloc[-1] else "WAIT"
    candidates = []
    if candle_side == "CALL" and current_di_side == "CALL" and low_pivots:
        pivot = low_pivots[-1]
        crosses = [i for i in recent_up if i >= pivot + p]
        if crosses:
            candidates.append(("CALL", pivot, crosses[-1]))
    if candle_side == "PUT" and current_di_side == "PUT" and high_pivots:
        pivot = high_pivots[-1]
        crosses = [i for i in recent_down if i >= pivot + p]
        if crosses:
            candidates.append(("PUT", pivot, crosses[-1]))

    if not candidates:
        return {
            **empty,
            "reason": "Missing one or more conditions: confirmed period-3 fractal, matching DI cross within last 3 closed candles, or matching strong reversal candle.",
            "body_size": latest_body, "average_body": float(average_body),
            "average_period": avg_n, "candle_direction": candle_side,
            "di_direction": current_di_side, "confirmed_low_fractals": len(low_pivots),
            "confirmed_high_fractals": len(high_pivots),
        }

    direction, pivot_index, cross_index = candidates[-1]
    return {
        "trigger": True, "direction": direction,
        "status": "CONFIRMED STRONG REVERSAL CANDLE SETUP",
        "reason": (
            f"{direction}: confirmed period-{p} {'bottom' if direction == 'CALL' else 'top'} fractal, "
            f"matching +DI/-DI crossover {len(df) - 1 - cross_index} candle(s) ago, "
            f"and latest closed candle body {latest_body:.8g} exceeds the prior "
            f"{avg_n}-candle average {float(average_body):.8g}."
        ),
        "fractal_period": p, "fractal_pivot_age": len(df) - 1 - pivot_index,
        "di_cross_age": len(df) - 1 - cross_index,
        "body_size": latest_body, "average_body": float(average_body),
        "average_period": avg_n, "candle_direction": candle_side,
        "di_direction": current_di_side,
        "entry_timing": "ENTER ON THE NEXT CANDLE ONLY; NEVER ON THE SIGNAL CANDLE",
        "uses_adx_main_line": False,
    }
