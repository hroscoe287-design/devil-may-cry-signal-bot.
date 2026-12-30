"""Evelyn Morgan playbook adaptations for Dante.

The source playbook documents market structure, supply/demand, candlesticks,
SMA, MACD, Bollinger Bands and RSI. Only RSI(14) with 30/70 levels is explicit.
SMA(50) appears as an educational example. MACD(12,26,9) and Bollinger(20,2)
are conventional research defaults, NOT verified personal settings.

This module is deliberately causal: it receives completed real OHLC candles
only. It emits one evidence item per independent setup family and diagnostics;
it does not execute trades or claim a win probability.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


SETTINGS = {
    "rsi": {
        "period": 14, "oversold": 30, "overbought": 70,
        "provenance": "EXPLICIT IN EVELYN PLAYBOOK",
    },
    "sma": {
        "period": 50,
        "provenance": "50-PERIOD EXAMPLE IN PLAYBOOK; NOT CONFIRMED AS REQUIRED ENTRY SETTING",
    },
    "macd": {
        "fast": 12, "slow": 26, "signal": 9,
        "provenance": "STANDARD RESEARCH DEFAULT; PLAYBOOK DOES NOT SPECIFY PERIODS",
    },
    "bollinger": {
        "period": 20, "deviations": 2.0,
        "provenance": "STANDARD RESEARCH DEFAULT; PLAYBOOK DOES NOT SPECIFY PERIOD OR MULTIPLIER",
    },
    "atr_internal": {
        "period": 14,
        "provenance": "INTERNAL NORMALIZATION ONLY; NOT ATTRIBUTED TO EVELYN",
    },
}


def _atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    prev = df["close"].shift(1)
    tr = pd.concat([
        df["high"] - df["low"],
        (df["high"] - prev).abs(),
        (df["low"] - prev).abs(),
    ], axis=1).max(axis=1)
    return tr.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0).ewm(
        alpha=1.0 / period, adjust=False, min_periods=period
    ).mean()
    loss = (-delta.clip(upper=0.0)).ewm(
        alpha=1.0 / period, adjust=False, min_periods=period
    ).mean()
    rs = gain / loss.replace(0.0, np.nan)
    out = 100.0 - 100.0 / (1.0 + rs)
    out = out.where(loss > 0.0, 100.0)
    out = out.where(gain > 0.0, 0.0)
    return out


def _market_structure(df: pd.DataFrame) -> str:
    highs, lows = [], []
    h = df["high"].to_numpy(float)
    l = df["low"].to_numpy(float)
    # A pivot is recorded only after two right-hand candles have closed.
    for i in range(2, len(df) - 2):
        if h[i] > max(h[i - 2:i]) and h[i] > max(h[i + 1:i + 3]):
            highs.append((i, h[i]))
        if l[i] < min(l[i - 2:i]) and l[i] < min(l[i + 1:i + 3]):
            lows.append((i, l[i]))
    if len(highs) < 2 or len(lows) < 2:
        return "WAIT"
    higher_highs = highs[-1][1] > highs[-2][1]
    higher_lows = lows[-1][1] > lows[-2][1]
    lower_highs = highs[-1][1] < highs[-2][1]
    lower_lows = lows[-1][1] < lows[-2][1]
    if higher_highs and higher_lows:
        return "CALL"
    if lower_highs and lower_lows:
        return "PUT"
    return "WAIT"


def _supply_demand_retest(df: pd.DataFrame, atr: pd.Series):
    """Find a prior base + impulse, then require a confirmed retest/rejection."""
    n = len(df)
    if n < 12 or not np.isfinite(atr.iloc[-1]) or atr.iloc[-1] <= 0:
        return "WAIT", None
    o = df["open"].to_numpy(float)
    h = df["high"].to_numpy(float)
    l = df["low"].to_numpy(float)
    c = df["close"].to_numpy(float)
    candidates = []
    start = max(3, n - 80)
    # Current bar is reserved exclusively for the retest, never for zone creation.
    for base_start in range(start, n - 3):
        for base_len in (1, 2, 3):
            base_end = base_start + base_len - 1
            impulse_idx = base_end + 1
            if impulse_idx >= n - 1:
                continue
            base_atr = float(atr.iloc[base_end]) if np.isfinite(atr.iloc[base_end]) else 0.0
            impulse_atr = float(atr.iloc[impulse_idx]) if np.isfinite(atr.iloc[impulse_idx]) else 0.0
            if base_atr <= 0 or impulse_atr <= 0:
                continue
            zone_low = float(np.min(l[base_start:base_end + 1]))
            zone_high = float(np.max(h[base_start:base_end + 1]))
            if zone_high - zone_low > 0.90 * base_atr:
                continue
            body = abs(c[impulse_idx] - o[impulse_idx])
            candle_range = max(h[impulse_idx] - l[impulse_idx], 1e-12)
            if body < 1.10 * impulse_atr or body / candle_range < 0.55:
                continue
            if c[impulse_idx] > o[impulse_idx]:
                side = "CALL"
                touched = l[-1] <= zone_high + 0.15 * float(atr.iloc[-1])
                rejected = c[-1] >= (zone_low + zone_high) / 2.0 and c[-1] > o[-1]
                approached = c[-2] > zone_high
            elif c[impulse_idx] < o[impulse_idx]:
                side = "PUT"
                touched = h[-1] >= zone_low - 0.15 * float(atr.iloc[-1])
                rejected = c[-1] <= (zone_low + zone_high) / 2.0 and c[-1] < o[-1]
                approached = c[-2] < zone_low
            else:
                continue
            if touched and rejected and approached:
                candidates.append((impulse_idx, side, {
                    "zone_low": round(zone_low, 8),
                    "zone_high": round(zone_high, 8),
                    "base_bars": base_len,
                    "impulse_atr": round(body / impulse_atr, 2),
                }))
    if not candidates:
        return "WAIT", None
    _, side, detail = max(candidates, key=lambda x: x[0])
    return side, detail


def _candle_confirmation(df: pd.DataFrame, zone_side: str) -> tuple[str, str | None]:
    if len(df) < 3:
        return "WAIT", None
    o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    i = len(df) - 1
    body = abs(c[i] - o[i])
    span = max(h[i] - l[i], 1e-12)
    lower_wick = min(o[i], c[i]) - l[i]
    upper_wick = h[i] - max(o[i], c[i])
    bullish_engulf = (
        c[i] > o[i] and c[i - 1] < o[i - 1]
        and o[i] <= c[i - 1] and c[i] >= o[i - 1]
    )
    bearish_engulf = (
        c[i] < o[i] and c[i - 1] > o[i - 1]
        and o[i] >= c[i - 1] and c[i] <= o[i - 1]
    )
    hammer = body > 0 and lower_wick >= 2.0 * body and upper_wick <= body and c[i] > o[i]
    shooting_star = body > 0 and upper_wick >= 2.0 * body and lower_wick <= body and c[i] < o[i]
    recent_low = float(np.min(l[-11:-1]))
    recent_high = float(np.max(h[-11:-1]))
    near_support = l[i] <= recent_low + 0.10 * span
    near_resistance = h[i] >= recent_high - 0.10 * span
    if (bullish_engulf or hammer) and (zone_side == "CALL" or near_support):
        return "CALL", "BULLISH ENGULFING" if bullish_engulf else "HAMMER"
    if (bearish_engulf or shooting_star) and (zone_side == "PUT" or near_resistance):
        return "PUT", "BEARISH ENGULFING" if bearish_engulf else "SHOOTING STAR"
    return "WAIT", None



def _support_resistance_reaction(df, atr):
    if len(df) < 20 or not np.isfinite(atr.iloc[-1]) or atr.iloc[-1] <= 0: return 'WAIT', None
    h,l,o,c=(df[k].to_numpy(float) for k in ('high','low','open','close'))
    resistance,support=float(np.max(h[-21:-1])),float(np.min(l[-21:-1]))
    tol,span=.18*float(atr.iloc[-1]),max(h[-1]-l[-1],1e-12)
    lower=min(o[-1],c[-1])-l[-1]; upper=h[-1]-max(o[-1],c[-1])
    if l[-1]<=support+tol and c[-1]>support and c[-1]>o[-1] and lower>=.25*span: return 'CALL',{'type':'SUPPORT BOUNCE','level':round(support,8)}
    if h[-1]>=resistance-tol and c[-1]<resistance and c[-1]<o[-1] and upper>=.25*span: return 'PUT',{'type':'RESISTANCE REJECTION','level':round(resistance,8)}
    if c[-2]>resistance and l[-1]<=resistance+tol and c[-1]>resistance and c[-1]>o[-1]: return 'CALL',{'type':'RESISTANCE BREAKOUT RETEST','level':round(resistance,8)}
    if c[-2]<support and h[-1]>=support-tol and c[-1]<support and c[-1]<o[-1]: return 'PUT',{'type':'SUPPORT BREAKDOWN RETEST','level':round(support,8)}
    return 'WAIT',None

def _chart_pattern(df, atr):
    if len(df)<35 or not np.isfinite(atr.iloc[-1]) or atr.iloc[-1]<=0: return 'WAIT',None
    h,l,c=(df[k].to_numpy(float) for k in ('high','low','close')); highs=[]; lows=[]
    for i in range(max(2,len(df)-45),len(df)-2):
        if h[i]>max(h[i-2:i]) and h[i]>max(h[i+1:i+3]): highs.append((i,h[i]))
        if l[i]<min(l[i-2:i]) and l[i]<min(l[i+1:i+3]): lows.append((i,l[i]))
    tol=.35*float(atr.iloc[-1])
    if len(highs)>=2:
        a,b=highs[-2],highs[-1]
        if b[0]-a[0]>=5 and abs(b[1]-a[1])<=tol:
            neck=float(np.min(l[a[0]:b[0]+1]))
            if c[-1]<neck: return 'PUT',{'type':'DOUBLE TOP','neckline':round(neck,8)}
    if len(lows)>=2:
        a,b=lows[-2],lows[-1]
        if b[0]-a[0]>=5 and abs(b[1]-a[1])<=tol:
            neck=float(np.max(h[a[0]:b[0]+1]))
            if c[-1]>neck: return 'CALL',{'type':'DOUBLE BOTTOM','neckline':round(neck,8)}
    return 'WAIT',None


def analyze_evelyn_strategy(candles) -> dict:
    """Return independent setup evidence plus transparent indicator diagnostics."""
    empty = {
        "status": "INSUFFICIENT CLOSED CANDLES",
        "settings": SETTINGS,
        "indicators": {},
        "market_structure": "WAIT",
        "supply_demand": {"direction": "WAIT", "zone": None},
        "candle_confirmation": {"direction": "WAIT", "pattern": None},
        "evidence": [],
        "note": "Uses completed real OHLC candles only; live forming candle is excluded.",
    }
    try:
        df = pd.DataFrame(candles).copy(deep=True)
        required = ["open", "high", "low", "close"]
        if any(key not in df.columns for key in required):
            return {**empty, "status": "INVALID OHLC INPUT"}
        # Convert all OHLC columns in one operation so this remains safe under
        # pandas Copy-on-Write and does not rely on chained assignment.
        df = df.assign(**{
            key: pd.to_numeric(df[key], errors="coerce")
            for key in required
        })
        df = df.dropna(subset=required).reset_index(drop=True)
        if len(df) < 55:
            return {**empty, "candles_used": len(df)}
        if (df["high"] < df[["open", "close", "low"]].max(axis=1)).any():
            return {**empty, "status": "INVALID OHLC RANGE", "candles_used": len(df)}
        if (df["low"] > df[["open", "close", "high"]].min(axis=1)).any():
            return {**empty, "status": "INVALID OHLC RANGE", "candles_used": len(df)}

        close = df["close"].astype(float)
        atr = _atr(df)
        sma50 = close.rolling(50, min_periods=50).mean()
        sma_slope = float(sma50.iloc[-1] - sma50.iloc[-4]) if sma50.iloc[-4:].notna().all() else 0.0
        ema_fast = close.ewm(span=12, adjust=False).mean()
        ema_slow = close.ewm(span=26, adjust=False).mean()
        macd_line = ema_fast - ema_slow
        macd_signal = macd_line.ewm(span=9, adjust=False).mean()
        macd_hist = macd_line - macd_signal
        rsi = _rsi(close, 14)
        bb_mid = close.rolling(20, min_periods=20).mean()
        bb_std = close.rolling(20, min_periods=20).std(ddof=0)
        bb_upper = bb_mid + 2.0 * bb_std
        bb_lower = bb_mid - 2.0 * bb_std
        bb_width = (bb_upper - bb_lower) / bb_mid.replace(0.0, np.nan)

        structure_side = _market_structure(df)
        zone_side, zone_detail = _supply_demand_retest(df, atr)
        candle_side, candle_pattern = _candle_confirmation(df, zone_side)
        support_resistance_side, support_resistance_detail = _support_resistance_reaction(df, atr)
        chart_pattern_side, chart_pattern_detail = _chart_pattern(df, atr)

        # Trend confirmation requires BOTH the SMA50 context and MACD histogram.
        trend_side = "WAIT"
        if len(df) >= 55 and np.isfinite(sma50.iloc[-1]) and np.isfinite(macd_hist.iloc[-1]):
            if close.iloc[-1] > sma50.iloc[-1] and sma_slope > 0 and macd_hist.iloc[-1] > 0 and macd_hist.iloc[-1] > macd_hist.iloc[-2]:
                trend_side = "CALL"
            elif close.iloc[-1] < sma50.iloc[-1] and sma_slope < 0 and macd_hist.iloc[-1] < 0 and macd_hist.iloc[-1] < macd_hist.iloc[-2]:
                trend_side = "PUT"

        # Efficiency ratio gates RSI reversal so it is not used to fade a strong trend.
        path = close.diff().abs().rolling(20, min_periods=20).sum()
        efficiency = (close - close.shift(20)).abs() / path.replace(0.0, np.nan)
        range_regime = bool(np.isfinite(efficiency.iloc[-1]) and efficiency.iloc[-1] < 0.30)
        rsi_side = "WAIT"
        if range_regime and rsi.iloc[-2:].notna().all():
            if rsi.iloc[-2] <= 30.0 < rsi.iloc[-1] and close.iloc[-1] > close.iloc[-2]:
                rsi_side = "CALL"
            elif rsi.iloc[-2] >= 70.0 > rsi.iloc[-1] and close.iloc[-1] < close.iloc[-2]:
                rsi_side = "PUT"

        # Bollinger expansion is a volatility/breakout observation, not a raw direction vote.
        bollinger_side = "WAIT"
        if bb_width.iloc[-4:].notna().all() and sma50.iloc[-1:].notna().all():
            expanding = bb_width.iloc[-1] > bb_width.iloc[-3]
            if expanding and close.iloc[-1] > bb_upper.iloc[-1] and sma_slope > 0:
                bollinger_side = "CALL"
            elif expanding and close.iloc[-1] < bb_lower.iloc[-1] and sma_slope < 0:
                bollinger_side = "PUT"

        evidence = []
        for name, side, family, weight, detail in (
            ("EVELYN MARKET STRUCTURE", structure_side, "MARKET STRUCTURE", 0.68,
             "Two confirmed swing highs and lows must agree: HH+HL for CALL, LH+LL for PUT."),
            ("EVELYN SUPPLY DEMAND RETEST", zone_side, "MARKET STRUCTURE", 0.78,
             "Prior compact base + ATR-normalized impulse + current closed-candle retest/rejection."),
            ("EVELYN CANDLE CONFIRMATION", candle_side, "BUYER / SELLER PRESSURE", 0.62,
             candle_pattern or "No qualifying reversal candle at a nearby zone/structure level."),
            ("EVELYN SUPPORT RESISTANCE", support_resistance_side, "MARKET STRUCTURE", 0.60,
             "Confirmed support/resistance bounce, rejection or breakout retest."),
            ("EVELYN CHART PATTERN", chart_pattern_side, "MARKET STRUCTURE", 0.58,
             "Double top/bottom requires confirmed swing tests and neckline close."),
            ("EVELYN SMA50 MACD TREND", trend_side, "TREND FOLLOWING", 0.66,
             "Price and SMA50 slope must agree with MACD histogram direction and acceleration."),
            ("EVELYN RSI14 RANGE REVERSAL", rsi_side, "MOMENTUM", 0.56,
             "RSI 14 crosses back through 30/70 with price confirmation, only in a range regime."),
            ("EVELYN BOLLINGER BREAKOUT", bollinger_side, "BREAKOUT / VOLATILITY", 0.58,
             "Close outside 20-period, 2-deviation bands while bandwidth expands and SMA50 slope agrees."),
        ):
            if side in ("CALL", "PUT"):
                evidence.append({
                    "name": name, "direction": side, "family": family,
                    "weight": weight, "source": "EVELYN PLAYBOOK RULE ADAPTATION",
                    "detail": detail,
                })

        def val(series):
            x = series.iloc[-1] if len(series) else np.nan
            return round(float(x), 5) if np.isfinite(x) else None

        return {
            "status": "ANALYZED",
            "rules_version": "EVELYN-PLAYBOOK-ADAPTATION-v1",
            "candles_used": len(df),
            "settings": SETTINGS,
            "indicators": {
                "rsi14": val(rsi), "sma50": val(sma50),
                "macd": {"line": val(macd_line), "signal": val(macd_signal),
                         "histogram": val(macd_hist)},
                "bollinger": {"upper": val(bb_upper), "middle": val(bb_mid),
                              "lower": val(bb_lower), "bandwidth": val(bb_width)},
                "atr_internal": val(atr),
                "efficiency_ratio_20": val(efficiency),
                "range_regime": range_regime,
            },
            "market_structure": structure_side,
            "supply_demand": {"direction": zone_side, "zone": zone_detail},
            "candle_confirmation": {"direction": candle_side, "pattern": candle_pattern},
            "support_resistance": {"direction": support_resistance_side, "detail": support_resistance_detail},
            "chart_pattern": {"direction": chart_pattern_side, "detail": chart_pattern_detail},
            "trend_confirmation": trend_side,
            "rsi_reversal": rsi_side,
            "bollinger_breakout": bollinger_side,
            "evidence": evidence,
            "note": "Closed-candle strategy evidence only. Indicator settings marked as standard defaults are not verified Evelyn-specific settings.",
        }
    except Exception as exc:
        return {
            **empty,
            "status": "ANALYSIS ERROR",
            "error": f"{type(exc).__name__}: {exc}",
        }
