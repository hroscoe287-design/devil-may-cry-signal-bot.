"""Causal, real-candle strategy-family benchmark for Dante.

This is a research harness, not a live signal engine. It never changes the
production decision path. Every signal at bar i uses data available through i;
the simulated entry is next-bar open and exit is the close after expiry_bars.
Use real, completed Pocket Option candles for any performance conclusion.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd


STRATEGIES = (
    "DANTE_DI",
    "DANTE_DI_FRACTAL",
    "EMA_TREND",
    "SUPERTREND",
    "DONCHIAN_BREAKOUT",
    "MEAN_REVERSION",
    "CANDLE_PRESSURE",
    "REGIME_ROUTER",
    "FAMILY_ENSEMBLE",
)


def to_frame(candles) -> pd.DataFrame:
    df = pd.DataFrame(candles).copy()
    required = ["open", "high", "low", "close"]
    missing = [key for key in required if key not in df.columns]
    if missing:
        raise ValueError("Missing OHLC columns: " + ", ".join(missing))
    for key in required:
        df[key] = pd.to_numeric(df[key], errors="coerce")
    df = df.dropna(subset=required).reset_index(drop=True)
    if len(df) < 80:
        raise ValueError(f"Need at least 80 completed real candles; received {len(df)}")
    if (df["high"] < df[["open", "close", "low"]].max(axis=1)).any():
        raise ValueError("Invalid candle: high is below open, close, or low")
    if (df["low"] > df[["open", "close", "high"]].min(axis=1)).any():
        raise ValueError("Invalid candle: low is above open, close, or high")
    return df


def _wilder(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(alpha=1.0 / max(1, int(period)), adjust=False,
                      min_periods=max(1, int(period))).mean()


def _atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    previous = df["close"].shift(1)
    tr = pd.concat([
        df["high"] - df["low"],
        (df["high"] - previous).abs(),
        (df["low"] - previous).abs(),
    ], axis=1).max(axis=1)
    return _wilder(tr, period).replace(0, np.nan)


def _rsi(close: pd.Series, period: int = 3) -> pd.Series:
    delta = close.diff()
    up = _wilder(delta.clip(lower=0), period)
    down = _wilder((-delta).clip(lower=0), period)
    rs = up / down.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).replace([np.inf, -np.inf], np.nan)


def _side(value: float, threshold: float = 0.0) -> str:
    if not np.isfinite(value) or abs(value) <= threshold:
        return "WAIT"
    return "CALL" if value > 0 else "PUT"


def _supertrend_side(df: pd.DataFrame, period: int = 10,
                     multiplier: float = 2.5) -> pd.Series:
    atr = _atr(df, period)
    mid = (df["high"] + df["low"]) / 2.0
    upper = (mid + multiplier * atr).to_numpy(float)
    lower = (mid - multiplier * atr).to_numpy(float)
    close = df["close"].to_numpy(float)
    out = np.zeros(len(df), dtype=int)
    final_upper = np.full(len(df), np.nan)
    final_lower = np.full(len(df), np.nan)
    for i in range(len(df)):
        if not np.isfinite(upper[i]) or not np.isfinite(lower[i]):
            continue
        if i == 0 or not np.isfinite(final_upper[i - 1]):
            final_upper[i], final_lower[i], out[i] = upper[i], lower[i], 1
            continue
        prev_close = close[i - 1]
        final_upper[i] = (upper[i] if upper[i] < final_upper[i - 1]
                          or prev_close > final_upper[i - 1] else final_upper[i - 1])
        final_lower[i] = (lower[i] if lower[i] > final_lower[i - 1]
                          or prev_close < final_lower[i - 1] else final_lower[i - 1])
        prev_side = out[i - 1] or 1
        if prev_side < 0 and close[i] > final_upper[i]:
            out[i] = 1
        elif prev_side > 0 and close[i] < final_lower[i]:
            out[i] = -1
        else:
            out[i] = prev_side
    return pd.Series(out, index=df.index).replace(0, np.nan)


def build_signals(candles, min_di_gap: float = 3.0) -> pd.DataFrame:
    """Build independent strategy-family signals from completed OHLC bars."""
    df = to_frame(candles)
    o, h, l, c = (df[k].astype(float) for k in ("open", "high", "low", "close"))
    atr = _atr(df, 14)
    up, down = h.diff(), -l.diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)
    plus_di = 100 * _wilder(plus_dm, 14) / atr
    minus_di = 100 * _wilder(minus_dm, 14) / atr
    spread = (plus_di - minus_di).replace([np.inf, -np.inf], np.nan)
    di_gap = spread.abs()
    di_side = pd.Series(np.where(spread > 0, "CALL",
                        np.where(spread < 0, "PUT", "WAIT")), index=df.index)
    dante_di = di_side.where(di_gap >= float(min_di_gap), "WAIT")

    # Period-2 confirmed fractal: pivot at i-2 is only known after bar i closes.
    low_pivot = ((l.shift(2) < l.shift(3)) & (l.shift(2) < l.shift(4))
                 & (l.shift(2) < l.shift(1)) & (l.shift(2) < l))
    high_pivot = ((h.shift(2) > h.shift(3)) & (h.shift(2) > h.shift(4))
                  & (h.shift(2) > h.shift(1)) & (h.shift(2) > h))
    low_event_age = pd.Series(np.nan, index=df.index)
    high_event_age = pd.Series(np.nan, index=df.index)
    last_low = last_high = None
    for i in range(len(df)):
        if bool(low_pivot.iloc[i]):
            last_low = i
        if bool(high_pivot.iloc[i]):
            last_high = i
        low_event_age.iloc[i] = i - last_low if last_low is not None else np.nan
        high_event_age.iloc[i] = i - last_high if last_high is not None else np.nan
    # Dante's established mapping: confirmed lower-fractal/down arrow = CALL;
    # confirmed upper-fractal/up arrow = PUT. Fractals support, not reverse, DI.
    matching_fractal = ((dante_di == "CALL") & (low_event_age <= 4)
                        | (dante_di == "PUT") & (high_event_age <= 4))
    di_fractal = dante_di.where(matching_fractal, "WAIT")

    ema8, ema21, ema55 = c.ewm(span=8, adjust=False).mean(), c.ewm(span=21, adjust=False).mean(), c.ewm(span=55, adjust=False).mean()
    ema_slope = (ema21 - ema21.shift(3)) / atr
    ema_trend = pd.Series(np.where((ema8 > ema21) & (ema21 > ema55) & (ema_slope > 0), "CALL",
                          np.where((ema8 < ema21) & (ema21 < ema55) & (ema_slope < 0), "PUT", "WAIT")),
                          index=df.index)

    supertrend = _supertrend_side(df)
    supertrend_signal = supertrend.map({1: "CALL", -1: "PUT"}).fillna("WAIT")

    # Channel levels are shifted: current candle is never part of its own breakout threshold.
    prior_high = h.rolling(20, min_periods=20).max().shift(1)
    prior_low = l.rolling(20, min_periods=20).min().shift(1)
    candle_range = (h - l).replace(0, np.nan)
    close_location = ((2 * c - h - l) / candle_range).clip(-1, 1)
    body_ratio = ((c - o).abs() / candle_range).clip(0, 1)
    breakout = pd.Series(np.where((c > prior_high) & (close_location > .25) & (body_ratio > .25), "CALL",
                          np.where((c < prior_low) & (close_location < -.25) & (body_ratio > .25), "PUT", "WAIT")),
                          index=df.index)

    # Mean reversion is only eligible in a low-efficiency/range regime.
    path = c.diff().abs().rolling(20, min_periods=20).sum()
    efficiency = ((c - c.shift(20)).abs() / path.replace(0, np.nan)).clip(0, 1)
    logc = np.log(c.where(c > 0))
    zscore = (logc - logc.rolling(20, min_periods=20).mean()) / logc.rolling(20, min_periods=20).std(ddof=0)
    rsi3 = _rsi(c, 3)
    mean_reversion = pd.Series(np.where((efficiency < .30) & (zscore < -1.5) & (rsi3 < 25) & (c > c.shift(1)), "CALL",
                               np.where((efficiency < .30) & (zscore > 1.5) & (rsi3 > 75) & (c < c.shift(1)), "PUT", "WAIT")),
                               index=df.index)

    pressure = close_location.rolling(3, min_periods=2).mean()
    candle_pressure = pd.Series(np.where((pressure > .30) & (body_ratio > .25), "CALL",
                                np.where((pressure < -.30) & (body_ratio > .25), "PUT", "WAIT")),
                                index=df.index)

    # Regime classifier uses efficiency + variance ratio, not ADX main line.
    one_bar_var = c.pct_change().rolling(20, min_periods=20).var()
    four_bar_var = c.pct_change(4).rolling(20, min_periods=20).var()
    variance_ratio = four_bar_var / (4.0 * one_bar_var.replace(0, np.nan))
    regime = pd.Series(np.where((efficiency >= .35) & (variance_ratio > 1.05), "TREND",
                       np.where((efficiency <= .25) & (variance_ratio < .95), "MEAN_REVERT", "MIXED")),
                       index=df.index)

    # Independent family layer: DI, trend stack, breakout, mean reversion, price pressure.
    trend_family = pd.Series(np.where((ema_trend == supertrend_signal) & (ema_trend != "WAIT"),
                                      ema_trend, "WAIT"), index=df.index)
    router = []
    ensemble = []
    for i in range(len(df)):
        active = []
        if regime.iloc[i] == "TREND":
            active = [dante_di.iloc[i], trend_family.iloc[i], breakout.iloc[i], candle_pressure.iloc[i]]
        elif regime.iloc[i] == "MEAN_REVERT":
            active = [mean_reversion.iloc[i], candle_pressure.iloc[i]]
        active = [x for x in active if x in ("CALL", "PUT")]
        if len(active) >= 2:
            call_n, put_n = active.count("CALL"), active.count("PUT")
            winner, count = ("CALL", call_n) if call_n > put_n else ("PUT", put_n)
            router.append(winner if count / len(active) >= .67 else "WAIT")
        else:
            router.append("WAIT")

        families = [dante_di.iloc[i], trend_family.iloc[i], breakout.iloc[i],
                    mean_reversion.iloc[i], candle_pressure.iloc[i]]
        families = [x for x in families if x in ("CALL", "PUT")]
        if len(families) >= 2:
            call_n, put_n = families.count("CALL"), families.count("PUT")
            winner, count = ("CALL", call_n) if call_n > put_n else ("PUT", put_n)
            ensemble.append(winner if count / len(families) >= .67 else "WAIT")
        else:
            ensemble.append("WAIT")

    return pd.DataFrame({
        "DANTE_DI": dante_di,
        "DANTE_DI_FRACTAL": di_fractal,
        "EMA_TREND": ema_trend,
        "SUPERTREND": supertrend_signal,
        "DONCHIAN_BREAKOUT": breakout,
        "MEAN_REVERSION": mean_reversion,
        "CANDLE_PRESSURE": candle_pressure,
        "REGIME_ROUTER": router,
        "FAMILY_ENSEMBLE": ensemble,
        "REGIME": regime,
        "DI_GAP": di_gap,
        "DI_SPREAD": spread,
        "EFFICIENCY_RATIO": efficiency,
        "VARIANCE_RATIO": variance_ratio,
        "ATR": atr,
    }, index=df.index)


def wilson_interval(wins: int, trades: int, z: float = 1.959963984540054):
    if trades <= 0:
        return None, None
    p = wins / trades
    den = 1 + z * z / trades
    center = (p + z * z / (2 * trades)) / den
    margin = z * math.sqrt(p * (1 - p) / trades + z * z / (4 * trades * trades)) / den
    return max(0.0, center - margin), min(1.0, center + margin)


def _metrics(df: pd.DataFrame, signals: pd.Series, expiry_bars: int,
             payout: float, start: int = 0, end: int | None = None):
    end = len(df) if end is None else min(len(df), int(end))
    rows = []
    for i in range(max(0, int(start)), min(end, len(df) - expiry_bars)):
        side = str(signals.iloc[i])
        if side not in ("CALL", "PUT"):
            continue
        entry = float(df.open.iloc[i + 1])
        exit_price = float(df.close.iloc[i + expiry_bars])
        if not np.isfinite(entry) or not np.isfinite(exit_price):
            continue
        won = (exit_price > entry) if side == "CALL" else (exit_price < entry)
        rows.append((i, side, bool(won), str(df["__regime"].iloc[i])))
    n = len(rows)
    wins = sum(int(x[2]) for x in rows)
    lo, hi = wilson_interval(wins, n)
    win_rate = wins / n if n else None
    ev = (win_rate * payout - (1 - win_rate)) if n else None
    pnl = np.asarray([payout if x[2] else -1.0 for x in rows], dtype=float)
    equity = np.r_[0.0, pnl.cumsum()]
    peak = np.maximum.accumulate(equity)
    max_drawdown = float((peak - equity).max()) if len(equity) else 0.0
    by_regime = {}
    for regime in ("TREND", "MEAN_REVERT", "MIXED"):
        selected = [x for x in rows if x[3] == regime]
        if selected:
            by_regime[regime] = {
                "trades": len(selected),
                "wins": sum(int(x[2]) for x in selected),
                "win_rate": round(sum(int(x[2]) for x in selected) / len(selected), 4),
            }
    return {
        "trades": n, "wins": wins, "losses": n - wins,
        "win_rate": round(win_rate, 4) if win_rate is not None else None,
        "wilson_95": [round(lo, 4), round(hi, 4)] if lo is not None else None,
        "break_even_win_rate": round(1 / (1 + payout), 4),
        "expected_value_per_unit": round(ev, 5) if ev is not None else None,
        "net_units": round(float(pnl.sum()), 3),
        "max_drawdown_units": round(max_drawdown, 3),
        "coverage_pct": round(100 * n / max(1, end - start), 2),
        "by_regime": by_regime,
        "entry_model": "NEXT BAR OPEN",
        "exit_model": f"CLOSE AFTER {expiry_bars} BAR(S)",
        "tie_is_loss": True,
    }


def benchmark(candles, expiry_bars: int = 1, payout: float = .85,
              min_di_gap: float = 3.0, oos_fraction: float = .30):
    if expiry_bars < 1:
        raise ValueError("expiry_bars must be at least 1")
    if not 0 < payout <= 1:
        raise ValueError("payout must be in (0, 1]")
    if not 0.1 <= oos_fraction <= .5:
        raise ValueError("oos_fraction must be between 0.1 and 0.5")
    df = to_frame(candles)
    signals = build_signals(df, min_di_gap=min_di_gap)
    scored = df.copy()
    scored["__regime"] = signals["REGIME"]
    split = int(len(df) * (1 - oos_fraction))
    results = {}
    for name in STRATEGIES:
        series = signals[name]
        results[name] = {
            "all": _metrics(scored, series, expiry_bars, payout),
            "out_of_sample": _metrics(scored, series, expiry_bars, payout,
                                      start=split, end=len(df) - expiry_bars),
        }
    return {
        "status": "RESEARCH ONLY • REAL CANDLES REQUIRED",
        "candles": len(df), "expiry_bars": expiry_bars, "payout": payout,
        "min_di_gap": min_di_gap, "oos_start_index": split,
        "oos_fraction": oos_fraction,
        "outcome_method": "Next-bar open entry; close after selected bar horizon; ties count as losses.",
        "warning": ("OHLC candle proxy, not exact Pocket Option expiry-tick settlement. "
                    "Do not promote a strategy without tick-level outcome validation."),
        "strategies": results,
    }


def main():
    parser = argparse.ArgumentParser(description="Benchmark Dante and public strategy families on real OHLC candles.")
    parser.add_argument("csv", help="CSV containing completed real candles with open,high,low,close")
    parser.add_argument("--expiry-bars", type=int, default=1)
    parser.add_argument("--payout", type=float, default=.85)
    parser.add_argument("--min-di-gap", type=float, default=3.0)
    parser.add_argument("--output", default="")
    args = parser.parse_args()
    candles = pd.read_csv(args.csv)
    report = benchmark(candles, args.expiry_bars, args.payout, args.min_di_gap)
    rendered = json.dumps(report, indent=2)
    if args.output:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
