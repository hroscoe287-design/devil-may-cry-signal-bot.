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
    "DANTE_SUPREME_DI",
    "DANTE_SUPER_X",
    "DANTE_BUYER_SELLER",
    "DANTE_FUTURE_SIGHT",
    "DANTE_ZIGZAG_STRUCTURE",
    "DANTE_CUSTOM_FAMILY",
)


def to_frame(candles) -> pd.DataFrame:
    df = pd.DataFrame(candles).copy(deep=True)
    required = ["open", "high", "low", "close"]
    missing = [key for key in required if key not in df.columns]
    if missing:
        raise ValueError("Missing OHLC columns: " + ", ".join(missing))
    # Build converted columns in one assignment to avoid chained-assignment
    # behavior and remain compatible with pandas Copy-on-Write.
    df = df.assign(**{
        key: pd.to_numeric(df[key], errors="coerce")
        for key in required
    })
    df = df.dropna(subset=required).reset_index(drop=True)
    # Future Sight uses a 30-bar trailing window; 40 bars provide a
    # conservative warm-up without blocking valid 40-79 bar live snapshots.
    if len(df) < 40:
        raise ValueError(f"Need at least 40 completed real candles; received {len(df)}")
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
    # Use NumPy buffers for sequential state updates; scalar writes through
    # Series.iloc can trigger pandas chained-assignment warnings.
    low_age_values = np.full(len(df), np.nan, dtype=float)
    high_age_values = np.full(len(df), np.nan, dtype=float)
    last_low = last_high = None
    low_pivot_values = low_pivot.to_numpy(dtype=bool)
    high_pivot_values = high_pivot.to_numpy(dtype=bool)
    for i in range(len(df)):
        if low_pivot_values[i]:
            last_low = i
        if high_pivot_values[i]:
            last_high = i
        low_age_values[i] = i - last_low if last_low is not None else np.nan
        high_age_values[i] = i - last_high if last_high is not None else np.nan
    low_event_age = pd.Series(low_age_values, index=df.index)
    high_event_age = pd.Series(high_age_values, index=df.index)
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

    # Dante custom DI family: leader + expanding spread + rising leading DI line.
    gap_growth = di_gap - di_gap.shift(3)
    plus_rising = plus_di.diff(3) > 0
    minus_rising = minus_di.diff(3) > 0
    supreme_di = pd.Series(np.where((dante_di == "CALL") & (gap_growth > 0) & plus_rising, "CALL",
                           np.where((dante_di == "PUT") & (gap_growth > 0) & minus_rising, "PUT", "WAIT")),
                           index=df.index)
    leading_line_rising = ((dante_di == "CALL") & plus_rising) | ((dante_di == "PUT") & minus_rising)
    normalized_push = ((c - c.shift(3)) / atr).replace([np.inf, -np.inf], np.nan)
    super_x = supreme_di.where(leading_line_rising &
                               (((supreme_di == "CALL") & (normalized_push > .25) & (candle_pressure == "CALL")) |
                                ((supreme_di == "PUT") & (normalized_push < -.25) & (candle_pressure == "PUT"))), "WAIT")

    # Buyer/Seller Dominance: independent Bulls Power and Bears Power pressures,
    # normalized by ATR. ADX main is not used.
    ema11 = c.ewm(span=11, adjust=False).mean()
    bull_force = ((h - ema11) / atr).clip(lower=0).rolling(3, min_periods=2).mean()
    bear_force = ((ema11 - l) / atr).clip(lower=0).rolling(3, min_periods=2).mean()
    buyer_seller = pd.Series(np.where(bull_force > bear_force + .05, "CALL",
                             np.where(bear_force > bull_force + .05, "PUT", "WAIT")),
                             index=df.index)

    # Future Sight: six trailing-window readings, all available at the signal bar.
    # This intentionally mirrors Dante's candle/acceleration/swing/wick/breakout
    # concepts while remaining causal for historical walk-forward comparisons.
    future_sight = []
    zigzag_structure = []
    seen_highs, seen_lows = [], []
    for i in range(len(df)):
        if bool(high_pivot.iloc[i]):
            seen_highs.append((i - 2, float(h.iloc[i - 2])))
        if bool(low_pivot.iloc[i]):
            seen_lows.append((i - 2, float(l.iloc[i - 2])))
        if len(seen_highs) >= 2 and len(seen_lows) >= 2:
            hh = seen_highs[-1][1] > seen_highs[-2][1]
            hl = seen_lows[-1][1] > seen_lows[-2][1]
            lh = seen_highs[-1][1] < seen_highs[-2][1]
            ll = seen_lows[-1][1] < seen_lows[-2][1]
            zigzag_structure.append("CALL" if hh and hl else "PUT" if lh and ll else "WAIT")
        else:
            zigzag_structure.append("WAIT")
        if i < 29:
            future_sight.append("WAIT")
            continue
        sl = slice(i - 29, i + 1)
        fo, fh, fl, fc = (x.iloc[sl].to_numpy(float) for x in (o, h, l, c))
        rr = np.maximum(fh - fl, 1e-12)
        br = np.clip((fc - fo) / rr, -1, 1)
        clv = np.clip((2 * fc - fh - fl) / rr, -1, 1)
        weights = np.linspace(.55, 1.65, 30); weights /= weights.sum()
        mean_range = max(float(np.median(rr)), 1e-12)
        dominance = .65 * float(np.sum(br * weights)) + .35 * float(np.sum(clv * weights))
        r3 = (fc[-1] - fc[-4]) / (3 * mean_range)
        prior6 = (fc[-7] - fc[-13]) / (6 * mean_range)
        acceleration = .55 * np.tanh((r3 - prior6) / 1.8) + .45 * np.tanh(((fc[-1]-fc[-7])/(6*mean_range)-prior6)/2.5)
        ph, pl = [], []
        for j in range(2, 28):
            if fh[j] > np.max(fh[j-2:j]) and fh[j] >= np.max(fh[j+1:j+3]): ph.append(float(fh[j]))
            if fl[j] < np.min(fl[j-2:j]) and fl[j] <= np.min(fl[j+1:j+3]): pl.append(float(fl[j]))
        structure = .5 * (np.tanh((ph[-1]-ph[-2])/(2*mean_range)) if len(ph)>=2 else 0.0) + \
                    .5 * (np.tanh((pl[-1]-pl[-2])/(2*mean_range)) if len(pl)>=2 else 0.0)
        upper_wick = np.maximum(0, fh - np.maximum(fo, fc)) / rr
        lower_wick = np.maximum(0, np.minimum(fo, fc) - fl) / rr
        wick = float(np.sum(np.clip((lower_wick-upper_wick)+.25*clv,-1,1)*weights))
        prior_hi, prior_lo = float(np.max(fh[:24])), float(np.min(fl[:24]))
        band = max(prior_hi-prior_lo, mean_range)
        up_break = max(0.0, (fc[-1]-prior_hi)/band)
        dn_break = max(0.0, (prior_lo-fc[-1])/band)
        breakout_read = .50*np.tanh(4*(up_break-dn_break)) + .30*np.tanh((fc[-1]-fc[-4])/(3*mean_range)) + .20*(2*np.clip((fc[-1]-prior_lo)/band,0,1)-1)
        recent_pressure, prior_pressure = float(np.mean(br[-5:])), float(np.mean(br[-10:-5]))
        reversal = 0.0
        impulse = recent_pressure-prior_pressure
        if prior_pressure>.12 and impulse<-.12 and fc[-1]<np.mean(fc[-6:-1]): reversal=-min(1.0,abs(impulse)*2.2)
        elif prior_pressure<-.12 and impulse>.12 and fc[-1]>np.mean(fc[-6:-1]): reversal=min(1.0,abs(impulse)*2.2)
        continuation = float(np.tanh(np.sum(br[-12:]*np.linspace(.5,1.5,12))/12*2))
        reversal_continuation = .60*reversal + .40*continuation
        readings = np.asarray([dominance, acceleration, structure, wick, breakout_read, reversal_continuation])
        active_readings = readings[np.abs(readings)>=.12]
        net = float(active_readings.sum()) if len(active_readings) >= 3 else 0.0
        future_sight.append("CALL" if net > 0 else "PUT" if net < 0 else "WAIT")
    future_sight = pd.Series(future_sight, index=df.index)
    zigzag_structure = pd.Series(zigzag_structure, index=df.index)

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

    output = pd.DataFrame({
        "DANTE_DI": dante_di,
        "DANTE_DI_FRACTAL": di_fractal,
        "EMA_TREND": ema_trend,
        "SUPERTREND": supertrend_signal,
        "DONCHIAN_BREAKOUT": breakout,
        "MEAN_REVERSION": mean_reversion,
        "CANDLE_PRESSURE": candle_pressure,
        "REGIME_ROUTER": router,
        "FAMILY_ENSEMBLE": ensemble,
        "DANTE_SUPREME_DI": supreme_di,
        "DANTE_SUPER_X": super_x,
        "DANTE_BUYER_SELLER": buyer_seller,
        "DANTE_FUTURE_SIGHT": future_sight,
        "DANTE_ZIGZAG_STRUCTURE": zigzag_structure,
        "REGIME": regime,
        "DI_GAP": di_gap,
        "DI_SPREAD": spread,
        "EFFICIENCY_RATIO": efficiency,
        "VARIANCE_RATIO": variance_ratio,
        "ATR": atr,
    }, index=df.index)
    custom_family = []
    for i in range(len(df)):
        family_votes = [output["DANTE_SUPREME_DI"].iloc[i],
                        output["DANTE_FUTURE_SIGHT"].iloc[i],
                        output["DANTE_BUYER_SELLER"].iloc[i],
                        output["DANTE_ZIGZAG_STRUCTURE"].iloc[i]]
        family_votes = [x for x in family_votes if x in ("CALL", "PUT")]
        if len(family_votes) >= 3:
            calls, puts = family_votes.count("CALL"), family_votes.count("PUT")
            winner, count = ("CALL", calls) if calls > puts else ("PUT", puts)
            custom_family.append(winner if count / len(family_votes) >= .75 else "WAIT")
        else:
            custom_family.append("WAIT")
    output["DANTE_CUSTOM_FAMILY"] = custom_family
    return output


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
