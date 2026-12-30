"""Maddie.HFX screenshot-derived dual-ZigZag and market-structure strategy.

The visible chart labels provide the two parameter sets (5, 12, 3) and
(2, 4, 3). The source screenshot does not define platform-specific point units,
so deviation is normalized as a fraction of ATR (deviation / 10). All pivots
and pattern breakouts are confirmed from completed candles only.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

SETTINGS = {
    "zigzag_primary": {"depth": 5, "deviation": 12, "backstep": 3},
    "zigzag_secondary": {"depth": 2, "deviation": 4, "backstep": 3},
    "deviation_interpretation": "ATR-normalized fraction: deviation / 10; platform point units are not specified in the screenshot",
    "pivot_confirmation": "completed candles only; depth right-side candles required",
}


def _atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    prev = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"],
                    (df["high"] - prev).abs(),
                    (df["low"] - prev).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()


def _pivots(df: pd.DataFrame, depth: int, deviation: int, backstep: int):
    h = df["high"].to_numpy(float)
    l = df["low"].to_numpy(float)
    atr = _atr(df).to_numpy(float)
    raw = []
    # The last depth bars cannot be confirmed pivots because their right wing
    # has not closed. The active broker candle is never passed into this module.
    for i in range(depth, len(df) - depth):
        hi_window = h[i-depth:i+depth+1]
        lo_window = l[i-depth:i+depth+1]
        if h[i] == np.max(hi_window) and np.count_nonzero(hi_window == h[i]) == 1:
            raw.append((i, "HIGH", h[i]))
        if l[i] == np.min(lo_window) and np.count_nonzero(lo_window == l[i]) == 1:
            raw.append((i, "LOW", l[i]))
    raw.sort(key=lambda x: x[0])
    filtered = []
    for item in raw:
        i, kind, price = item
        threshold = (atr[i] if np.isfinite(atr[i]) and atr[i] > 0 else 0.0) * (float(deviation) / 10.0)
        if filtered and filtered[-1][1] == kind:
            prior = filtered[-1]
            more_extreme = price > prior[2] if kind == "HIGH" else price < prior[2]
            if i - prior[0] <= backstep or more_extreme:
                if more_extreme:
                    filtered[-1] = item
            continue
        if filtered:
            prior = filtered[-1]
            if abs(price - prior[2]) < threshold:
                continue
        filtered.append(item)
    return [{"index": int(i), "type": kind, "price": float(price),
             "age": int(len(df) - 1 - i)} for i, kind, price in filtered[-12:]]


def _structure(pivots):
    highs = [p["price"] for p in pivots if p["type"] == "HIGH"]
    lows = [p["price"] for p in pivots if p["type"] == "LOW"]
    if len(highs) < 2 or len(lows) < 2:
        return "WAIT", "INSUFFICIENT CONFIRMED SWINGS"
    hh, hl = highs[-1] > highs[-2], lows[-1] > lows[-2]
    lh, ll = highs[-1] < highs[-2], lows[-1] < lows[-2]
    if hh and hl:
        return "CALL", "HIGHER HIGH + HIGHER LOW"
    if lh and ll:
        return "PUT", "LOWER HIGH + LOWER LOW"
    return "WAIT", "MIXED / TRANSITIONING SWINGS"


def _shoulder_pattern(pivots, close, atr_now):
    # A classic head-and-shoulders requires three confirmed highs, with the
    # middle peak higher than similar shoulders; inverse H&S mirrors this.
    tol = max(float(atr_now or 0.0) * 0.55, 1e-12)
    highs = [p for p in pivots if p["type"] == "HIGH"][-3:]
    lows = [p for p in pivots if p["type"] == "LOW"][-3:]
    if len(highs) == 3 and highs[0]["index"] < highs[1]["index"] < highs[2]["index"]:
        left, head, right = highs
        if (head["price"] > max(left["price"], right["price"])
                and abs(left["price"] - right["price"]) <= tol):
            between = [p["price"] for p in pivots
                       if p["type"] == "LOW" and left["index"] < p["index"] < right["index"]]
            if len(between) >= 2:
                neckline = float(np.mean(between[-2:]))
                if close < neckline:
                    return "PUT", {"type": "HEAD_AND_SHOULDERS", "neckline": neckline}
    if len(lows) == 3 and lows[0]["index"] < lows[1]["index"] < lows[2]["index"]:
        left, head, right = lows
        if (head["price"] < min(left["price"], right["price"])
                and abs(left["price"] - right["price"]) <= tol):
            between = [p["price"] for p in pivots
                       if p["type"] == "HIGH" and left["index"] < p["index"] < right["index"]]
            if len(between) >= 2:
                neckline = float(np.mean(between[-2:]))
                if close > neckline:
                    return "CALL", {"type": "INVERTED_HEAD_AND_SHOULDERS", "neckline": neckline}
    return "WAIT", None


def _zones_and_reaction(df, pivots, atr_now):
    if not pivots or not np.isfinite(atr_now) or atr_now <= 0:
        return {"support": None, "resistance": None, "reaction": "WAIT"}
    close = float(df["close"].iloc[-1])
    tol = 0.25 * float(atr_now)
    lows = [p["price"] for p in pivots if p["type"] == "LOW"]
    highs = [p["price"] for p in pivots if p["type"] == "HIGH"]
    support = min(lows[-3:]) if lows else None
    resistance = max(highs[-3:]) if highs else None
    o, h, l = (float(df[k].iloc[-1]) for k in ("open", "high", "low"))
    reaction = "WAIT"
    if support is not None and l <= support + tol and close > support and close > o:
        reaction = "CALL"
    elif resistance is not None and h >= resistance - tol and close < resistance and close < o:
        reaction = "PUT"
    return {
        "support": {"low": round(support - tol, 8), "high": round(support + tol, 8)} if support is not None else None,
        "resistance": {"low": round(resistance - tol, 8), "high": round(resistance + tol, 8)} if resistance is not None else None,
        "reaction": reaction,
    }


def analyze_maddie_strategy(candles) -> dict:
    empty = {"status": "INSUFFICIENT CLOSED CANDLES", "settings": SETTINGS,
             "evidence": [], "zigzag": {}, "market_structure": "WAIT",
             "chart_pattern": {"direction": "WAIT", "pattern": None},
             "zones": {"support": None, "resistance": None, "reaction": "WAIT"}}
    try:
        df = pd.DataFrame(candles).copy()
        required = ("open", "high", "low", "close")
        if any(k not in df.columns for k in required):
            return {**empty, "status": "INVALID OHLC INPUT"}
        for key in required:
            df[key] = pd.to_numeric(df[key], errors="coerce")
        df = df.dropna(subset=list(required)).reset_index(drop=True)
        if len(df) < 40:
            return {**empty, "candles_used": len(df)}
        if (df["high"] < df[["open", "close", "low"]].max(axis=1)).any() or (df["low"] > df[["open", "close", "high"]].min(axis=1)).any():
            return {**empty, "status": "INVALID OHLC RANGE", "candles_used": len(df)}
        primary_cfg = SETTINGS["zigzag_primary"]
        secondary_cfg = SETTINGS["zigzag_secondary"]
        primary = _pivots(df, **primary_cfg)
        secondary = _pivots(df, **secondary_cfg)
        primary_side, primary_status = _structure(primary)
        secondary_side, secondary_status = _structure(secondary)
        # Dual ZigZag only creates directional evidence when both time-scale
        # readings agree; otherwise the faster line is diagnostic, not a vote.
        dual_side = primary_side if primary_side == secondary_side else "WAIT"
        close = float(df["close"].iloc[-1])
        atr_now = float(_atr(df).iloc[-1]) if np.isfinite(_atr(df).iloc[-1]) else 0.0
        pattern_side, pattern = _shoulder_pattern(primary, close, atr_now)
        zones = _zones_and_reaction(df, primary, atr_now)
        evidence = []
        if dual_side in ("CALL", "PUT"):
            evidence.append({
                "name": "MADDIE HFX DUAL ZIGZAG STRUCTURE",
                "direction": dual_side, "family": "MARKET STRUCTURE",
                "weight": 0.90, "source": "MADDIE.HFX SCREENSHOT SETTINGS",
                "detail": f"Primary {primary_cfg} = {primary_status}; secondary {secondary_cfg} = {secondary_status}. Both confirmed structures agree.",
            })
        if pattern_side in ("CALL", "PUT"):
            evidence.append({
                "name": "MADDIE HFX HEAD AND SHOULDERS",
                "direction": pattern_side, "family": "MARKET STRUCTURE",
                "weight": 0.90, "source": "MADDIE.HFX SCREENSHOT PATTERN",
                "detail": f"{pattern['type']} confirmed by a completed-candle neckline close at {pattern['neckline']:.8f}.",
            })
        if zones["reaction"] in ("CALL", "PUT"):
            evidence.append({
                "name": "MADDIE HFX MARKED ZONE REACTION",
                "direction": zones["reaction"], "family": "MARKET STRUCTURE",
                "weight": 0.75, "source": "MADDIE.HFX SCREENSHOT CAPTION",
                "detail": f"Confirmed support/resistance zone retest and rejection; zones={zones}.",
            })
        return {
            "status": "ANALYZED", "settings": SETTINGS, "candles_used": len(df),
            "zigzag": {
                "primary": {"settings": primary_cfg, "direction": primary_side,
                            "status": primary_status, "pivots": primary},
                "secondary": {"settings": secondary_cfg, "direction": secondary_side,
                              "status": secondary_status, "pivots": secondary},
                "dual_direction": dual_side,
            },
            "market_structure": dual_side,
            "chart_pattern": {"direction": pattern_side, "pattern": pattern},
            "zones": zones, "evidence": evidence,
            "note": "Screenshot confirms the displayed parameter triplets and concepts; deviation units are unspecified, so the engine uses ATR normalization. All swing and neckline confirmations use closed candles.",
        }
    except Exception as exc:
        return {**empty, "status": "ANALYSIS ERROR", "error": f"{type(exc).__name__}: {exc}"}
