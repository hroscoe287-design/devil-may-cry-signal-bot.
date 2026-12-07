import numpy as np
import pandas as pd
import time

def ema(s, n): return s.ewm(span=n, adjust=False).mean()

def smma(s, n):
    out = pd.Series(np.nan, index=s.index, dtype=float)
    if len(s) < n: return out
    out.iloc[n-1] = s.iloc[:n].mean()
    for i in range(n, len(s)): out.iloc[i] = (out.iloc[i-1]*(n-1)+s.iloc[i])/n
    return out

def alligator(df):
    median = (df.high.astype(float) + df.low.astype(float)) / 2
    return smma(median, 13), smma(median, 8), smma(median, 5)

def aroon(df, period):
    hi, lo = df.high.astype(float), df.low.astype(float)
    up = hi.rolling(period+1).apply(lambda x: 100*(np.argmax(x)/period), raw=True)
    down = lo.rolling(period+1).apply(lambda x: 100*(np.argmin(x)/period), raw=True)
    return up, down

def osma(close, fast, slow, signal):
    osc = ema(close, fast)-ema(close, slow)
    sig = ema(osc, signal)
    return osc, sig, osc-sig

def macd(close, fast=12, slow=26, signal=9):
    line = ema(close, fast)-ema(close, slow)
    signal_line = ema(line, signal)
    return line, signal_line, line-signal_line

def atr(df, n=14):
    pc = df.close.shift()
    tr = pd.concat([df.high-df.low, (df.high-pc).abs(), (df.low-pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1/n, adjust=False, min_periods=n).mean()

def directional_indicators(df, n=14):
    high, low = df.high.astype(float), df.low.astype(float)
    up_move, down_move = high.diff(), -low.diff()
    plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=df.index)
    previous_close = df.close.astype(float).shift()
    tr = pd.concat([high-low, (high-previous_close).abs(), (low-previous_close).abs()], axis=1).max(axis=1)
    smooth_tr = tr.ewm(alpha=1/n, adjust=False, min_periods=n).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1/n, adjust=False, min_periods=n).mean() / smooth_tr.replace(0, np.nan)
    minus_di = 100 * minus_dm.ewm(alpha=1/n, adjust=False, min_periods=n).mean() / smooth_tr.replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    adx = dx.ewm(alpha=1/n, adjust=False, min_periods=n).mean()
    return plus_di, minus_di, adx

def fractals(df, period=3):
    # A period of 3 means three candles on each side: a seven-candle pivot.
    # The pivot is confirmed only after all three right-side candles close.
    up_arrow = down_arrow = False
    period = max(1, int(period))
    if len(df) >= (2 * period + 2):
        pivot = len(df) - 2 - period
        start, end = pivot - period, pivot + period + 1
        window_high = df.high.astype(float).iloc[start:end]
        window_low = df.low.astype(float).iloc[start:end]
        pivot_high, pivot_low = float(df.high.iloc[pivot]), float(df.low.iloc[pivot])
        up_arrow = bool(pivot_high == window_high.max() and (window_high == pivot_high).sum() == 1)
        down_arrow = bool(pivot_low == window_low.min() and (window_low == pivot_low).sum() == 1)
    return up_arrow, down_arrow

def early_fractals(df, period=3):
    # Provisional candidate: same three-candle left wing, only one closed
    # right-side candle. It is not a confirmed fractal and can disappear.
    period = max(1, int(period))
    up_arrow = down_arrow = False
    right = 1
    if len(df) >= period + right + 2:
        pivot = len(df) - 2 - right
        start, end = pivot - period, pivot + right + 1
        highs = df.high.astype(float).iloc[start:end]
        lows = df.low.astype(float).iloc[start:end]
        ph, pl = float(df.high.iloc[pivot]), float(df.low.iloc[pivot])
        up_arrow = bool(ph == highs.max() and (highs == ph).sum() == 1)
        down_arrow = bool(pl == lows.min() and (lows == pl).sum() == 1)
    return up_arrow, down_arrow

def bollinger(close, period=10, deviation=1.9):
    """Bollinger Bands using a 10-period SMA and population standard deviation."""
    middle = close.rolling(period, min_periods=period).mean()
    sigma = close.rolling(period, min_periods=period).std(ddof=0)
    upper = middle + deviation * sigma
    lower = middle - deviation * sigma
    return upper, middle, lower


def vortex(df, period=9):
    """Vortex Indicator: rolling positive/negative movement over true range."""
    high, low = df.high.astype(float), df.low.astype(float)
    close = df.close.astype(float)
    previous_high, previous_low, previous_close = high.shift(), low.shift(), close.shift()
    true_range = pd.concat([
        high - low,
        (high - previous_close).abs(),
        (low - previous_close).abs(),
    ], axis=1).max(axis=1)
    vm_plus = (high - previous_low).abs()
    vm_minus = (low - previous_high).abs()
    tr_sum = true_range.rolling(period, min_periods=period).sum().replace(0, np.nan)
    vi_plus = vm_plus.rolling(period, min_periods=period).sum() / tr_sum
    vi_minus = vm_minus.rolling(period, min_periods=period).sum() / tr_sum
    return vi_plus, vi_minus

def calculate(candles, tf):
    # Preserve the original 1-minute settings and scale periods proportionally
    # with chart candle duration so each setting covers a similar wall-clock span.
    # Aroon is fixed at period 5 on every chart timeframe; OsMA scales from its 1m baseline.
    selected_tf_seconds = max(1.0, float(tf))
    reference_tf_seconds = 60.0
    scale = selected_tf_seconds / reference_tf_seconds
    available = len(candles)
    scaled_period = lambda base: max(2, int(base * scale + 0.5))
    aroon_n = 5
    osma_fast = scaled_period(10)
    osma_slow = max(osma_fast + 1, scaled_period(20))
    osma_signal = scaled_period(10)
    # Keep the 25-candle floor for the other fixed-lookback indicators
    # (DI/ATR and Alligator); Aroon/OsMA requirements grow with timeframe.
    vortex_n = 9
    required_candles = max(25, aroon_n + 1, osma_slow + osma_signal + 5, vortex_n + 1)
    settings = {
        "aroon_period": aroon_n,
        "osma_fast": osma_fast,
        "osma_slow": osma_slow,
        "osma_signal_period": osma_signal,
        "vortex_period": vortex_n,
        "selected_timeframe_seconds": selected_tf_seconds,
        "reference_timeframe_seconds": reference_tf_seconds,
        "indicator_scale_factor": scale,
        "required_candles": required_candles,
        "available_candles": available,
        "history_ready": available >= required_candles,
    }
    if available < required_candles:
        return {
            "ready": False,
            "reason": f"Waiting for {required_candles} real candles for {selected_tf_seconds:g}s settings; received {available}",
            "values": settings,
        }
    df = pd.DataFrame(candles)
    c = df.close.astype(float)
    jaw, teeth, lips = alligator(df)
    au, ad = aroon(df, aroon_n)
    om, oms, oh = osma(c, osma_fast, osma_slow, osma_signal)
    macd_line, macd_signal, macd_hist = macd(c, 12, 26, 9)
    ema9, ema21 = ema(c, 9), ema(c, 21)
    plus_di, minus_di, adx = directional_indicators(df)
    vi_plus, vi_minus = vortex(df, vortex_n)
    bb_period, bb_deviation = 10, 1.9
    bb_upper, bb_middle, bb_lower = bollinger(c, bb_period, bb_deviation)
    bb_width_series = (bb_upper - bb_lower) / bb_middle.abs().replace(0, np.nan)
    bb_width_median = bb_width_series.rolling(20, min_periods=10).median()
    fractal_period = 3
    atrv = atr(df)
    # Score the most recent CLOSED candle. The last candle in the live feed may
    # still be forming, so all indicator votes and fractal confirmation use the
    # same closed-candle snapshot.
    now_bucket = int(time.time() // selected_tf_seconds) * selected_tf_seconds
    closed_idx = -2 if int(float(df.ts.iloc[-1]) // selected_tf_seconds) * selected_tf_seconds >= now_bucket else -1
    # DI, Supreme, and supporting indicator calculations use the live forming
    # candle for early momentum detection. Candle-quality protection and fractals
    # remain based on the latest fully closed candle.
    quality_idx = -1
    closed_df = df.iloc[:len(df) + closed_idx + 1].copy()
    up_arrow, down_arrow = fractals(closed_df, fractal_period)
    early_up_arrow, early_down_arrow = early_fractals(closed_df, fractal_period)
    q_open = float(df.open.iloc[closed_idx])
    q_high = float(df.high.iloc[closed_idx])
    q_low = float(df.low.iloc[closed_idx])
    q_close = float(df.close.iloc[closed_idx])
    candle_range = max(1e-12, q_high-q_low)
    body_ratio = abs(q_close-q_open)/candle_range
    direction = "CALL" if q_close > q_open else "PUT" if q_close < q_open else "WAIT"
    if direction == "CALL":
        opposing_wick = max(0.0, q_high-max(q_open, q_close))
    elif direction == "PUT":
        opposing_wick = max(0.0, min(q_open, q_close)-q_low)
    else:
        opposing_wick = candle_range
    wick_ratio = opposing_wick/candle_range

    # All indicators use this same closed-candle index to avoid live-candle flicker.
    last = lambda s: float(s.iloc[quality_idx]) if pd.notna(s.iloc[quality_idx]) else None
    prev = lambda s: float(s.iloc[quality_idx - 1]) if pd.notna(s.iloc[quality_idx - 1]) else None
    prev2 = lambda s: float(s.iloc[quality_idx - 2]) if pd.notna(s.iloc[quality_idx - 2]) else None

    # Bollinger state uses the latest closed candle, matching candle-quality timing.
    bb_close = float(c.iloc[quality_idx])
    bb_upper_now = float(bb_upper.iloc[quality_idx]) if pd.notna(bb_upper.iloc[quality_idx]) else None
    bb_middle_now = float(bb_middle.iloc[quality_idx]) if pd.notna(bb_middle.iloc[quality_idx]) else None
    bb_lower_now = float(bb_lower.iloc[quality_idx]) if pd.notna(bb_lower.iloc[quality_idx]) else None
    bb_width_now = float(bb_width_series.iloc[quality_idx]) if pd.notna(bb_width_series.iloc[quality_idx]) else None
    bb_prev_idx = quality_idx - 1
    bb_width_prev = float(bb_width_series.iloc[bb_prev_idx]) if pd.notna(bb_width_series.iloc[bb_prev_idx]) else None
    bb_middle_prev = float(bb_middle.iloc[bb_prev_idx]) if pd.notna(bb_middle.iloc[bb_prev_idx]) else None
    bb_upper_prev = float(bb_upper.iloc[bb_prev_idx]) if pd.notna(bb_upper.iloc[bb_prev_idx]) else None
    bb_lower_prev = float(bb_lower.iloc[bb_prev_idx]) if pd.notna(bb_lower.iloc[bb_prev_idx]) else None
    bb_close_prev = float(c.iloc[bb_prev_idx])
    bb_middle_slope = (bb_middle_now - bb_middle_prev) if bb_middle_now is not None and bb_middle_prev is not None else None
    bb_expanding = bool(bb_width_now is not None and bb_width_prev is not None and bb_width_now > bb_width_prev * 1.05)
    bb_median_now = float(bb_width_median.iloc[quality_idx]) if pd.notna(bb_width_median.iloc[quality_idx]) else None
    bb_squeeze = bool(bb_width_now is not None and bb_median_now is not None and bb_width_now <= bb_median_now * 0.75)
    bb_false_breakout_side = None
    if bb_upper_prev is not None and bb_lower_prev is not None and bb_upper_now is not None and bb_lower_now is not None:
        if bb_close_prev > bb_upper_prev and bb_close <= bb_upper_now:
            bb_false_breakout_side = "PUT"
        elif bb_close_prev < bb_lower_prev and bb_close >= bb_lower_now:
            bb_false_breakout_side = "CALL"
    if bb_upper_now is not None and bb_close > bb_upper_now:
        bb_position = "ABOVE_UPPER"
    elif bb_lower_now is not None and bb_close < bb_lower_now:
        bb_position = "BELOW_LOWER"
    elif bb_middle_now is not None and bb_close >= bb_middle_now:
        bb_position = "ABOVE_MIDDLE"
    elif bb_middle_now is not None:
        bb_position = "BELOW_MIDDLE"
    else:
        bb_position = "WARMING_UP"

    plus_now, minus_now = last(plus_di), last(minus_di)
    plus_prev, minus_prev = prev(plus_di), prev(minus_di)
    di_spread = plus_now-minus_now if plus_now is not None and minus_now is not None else None
    di_spread_prev = plus_prev-minus_prev if plus_prev is not None and minus_prev is not None else None
    di_spread_prev2 = (prev2(plus_di)-prev2(minus_di)) if prev2(plus_di) is not None and prev2(minus_di) is not None else None
    di_velocity = di_spread-di_spread_prev if di_spread is not None and di_spread_prev is not None else None
    di_velocity_prev = di_spread_prev-di_spread_prev2 if di_spread_prev is not None and di_spread_prev2 is not None else None
    di_acceleration = di_velocity-di_velocity_prev if di_velocity is not None and di_velocity_prev is not None else None

    aroon_spread = last(au)-last(ad) if last(au) is not None and last(ad) is not None else None
    aroon_spread_prev = prev(au)-prev(ad) if prev(au) is not None and prev(ad) is not None else None
    alligator_mouth_prev = abs(prev(lips)-prev(jaw)) if prev(lips) is not None and prev(jaw) is not None else None

    # SUPREME: adaptive DI-lead predictor. All calculations use the same
    # latest CLOSED candle; MACD is applied to the DI spread, not price.
    # A faster 3/8/3 spread-MACD plus volatility-adaptive scaling avoids using
    # one fixed threshold for every asset and chart timeframe.
    supreme_macd_fast, supreme_macd_slow, supreme_macd_signal = 3, 8, 3
    supreme_roc_lookback, supreme_persistence_lookback = 3, 5
    supreme_normalization_lookback = 20
    di_spread_series = plus_di - minus_di
    _, _, spread_macd_hist = macd(
        di_spread_series, supreme_macd_fast, supreme_macd_slow, supreme_macd_signal
    )
    supreme_spread_macd = last(spread_macd_hist)
    roc_base = float(c.iloc[quality_idx-supreme_roc_lookback]) if quality_idx >= supreme_roc_lookback else 0.0
    supreme_roc = ((float(c.iloc[quality_idx]) / roc_base - 1.0) * 100.0
                   if roc_base else None)
    recent_spreads = [
        float(x) for x in di_spread_series.iloc[
            quality_idx-supreme_persistence_lookback+1:quality_idx+1
        ] if pd.notna(x)
    ]
    supreme_persistence = (
        sum(1 if x > 0 else -1 if x < 0 else 0 for x in recent_spreads) /
        max(1, len(recent_spreads))
    ) if recent_spreads else 0.0

    def adaptive_abs_scale(series, floor):
        baseline = series.abs().rolling(
            supreme_normalization_lookback,
            min_periods=max(5, supreme_normalization_lookback // 3)
        ).median().iloc[quality_idx]
        return max(floor, float(baseline) * 2.0) if pd.notna(baseline) else floor

    velocity_series = di_spread_series.diff()
    acceleration_series = velocity_series.diff()
    velocity_scale = adaptive_abs_scale(velocity_series, 0.75)
    acceleration_scale = adaptive_abs_scale(acceleration_series, 0.35)
    spread_macd_scale = adaptive_abs_scale(spread_macd_hist, 0.35)
    atr_pct = (atrv.iloc[quality_idx] / abs(float(c.iloc[quality_idx])) * 100.0
               if pd.notna(atrv.iloc[quality_idx]) and float(c.iloc[quality_idx]) != 0 else 0.0)
    roc_scale = max(0.02, float(atr_pct) * 1.5)
    norm = lambda x, scale: max(-1.0, min(1.0, float(x) / scale)) if x is not None else 0.0
    # Separation is directional pressure: when the current DI gap contracts,
    # pressure points toward the opposite leader; when it widens, it reinforces
    # the current leader. This lets Supreme detect a crossover building early.
    previous_abs_gap = abs(di_spread_prev) if di_spread_prev is not None else None
    current_abs_gap = abs(di_spread) if di_spread is not None else None
    separation_change = (previous_abs_gap - current_abs_gap
                         if previous_abs_gap is not None and current_abs_gap is not None else None)
    separation_scale = adaptive_abs_scale(di_spread_series.diff().abs(), 1.0)
    separation_direction = (-1.0 if (di_spread or 0.0) > 0 else
                            1.0 if (di_spread or 0.0) < 0 else 0.0)
    separation_pressure_raw = (
        separation_direction * separation_change if separation_change is not None else 0.0
    )
    supreme_components = {
        "di_velocity": norm(di_velocity, velocity_scale),
        "di_acceleration": norm(di_acceleration, acceleration_scale),
        "di_separation_pressure": norm(separation_pressure_raw, separation_scale),
        "di_spread_macd": norm(supreme_spread_macd, spread_macd_scale),
        "aroon_pressure": norm(aroon_spread, 100.0),
        "price_roc": norm(supreme_roc, roc_scale),
        "di_persistence": supreme_persistence,
    }
    # DI velocity and acceleration lead; separation pressure explicitly
    # measures whether the existing gap is closing toward a crossover.
    supreme_composite = (
        0.30 * supreme_components["di_velocity"] +
        0.20 * supreme_components["di_acceleration"] +
        0.15 * supreme_components["di_separation_pressure"] +
        0.15 * supreme_components["di_spread_macd"] +
        0.05 * supreme_components["aroon_pressure"] +
        0.02 * supreme_components["price_roc"] +
        0.13 * supreme_components["di_persistence"]
    )
    supreme_side = "CALL" if supreme_composite >= 0.15 else "PUT" if supreme_composite <= -0.15 else "WAIT"
    supreme_strength = min(1.0, abs(supreme_composite))
    live_di_side = "CALL" if di_spread is not None and di_spread > 0 else "PUT" if di_spread is not None and di_spread < 0 else "WAIT"
    gap_now = abs(di_spread or 0.0)
    gap_was = abs(di_spread_prev) if di_spread_prev is not None else gap_now
    gap_is_closing = gap_now < gap_was
    gap_is_widening = gap_now > gap_was
    if live_di_side != "WAIT" and gap_now >= 15 and gap_is_widening and not gap_is_closing:
        supreme_stage = "WIDE X — CURRENT LEADER STRENGTHENING"
    elif live_di_side != "WAIT" and gap_now >= 8 and gap_is_closing and supreme_side != live_di_side:
        supreme_stage = "BIG X BUILDING — REVERSAL PRESSURE"
    elif live_di_side != "WAIT" and gap_now <= 3:
        supreme_stage = "CROSSOVER IMMINENT"
    elif supreme_side == "WAIT":
        supreme_stage = "NO CLEAR LEAD"
    elif supreme_side != live_di_side and gap_is_closing:
        supreme_stage = "EARLY REVERSAL PRESSURE"
    elif gap_is_widening:
        supreme_stage = "LEAD BUILDING"
    else:
        supreme_stage = "SEPARATION STALLING"

    return {"ready": True, "values": {
        "price": float(c.iloc[-1]), "jaw": last(jaw), "teeth": last(teeth), "lips": last(lips),
        "jaw_prev": prev(jaw), "teeth_prev": prev(teeth), "lips_prev": prev(lips),
        "alligator_mouth_prev": alligator_mouth_prev,
        "aroon_up": last(au), "aroon_down": last(ad), "aroon_spread_prev": aroon_spread_prev,
        "osma": last(om), "osma_signal": last(oms), "osma_hist": last(oh), "osma_hist_prev": prev(oh),
        "macd_line": last(macd_line), "macd_signal": last(macd_signal),
        "macd_hist": last(macd_hist), "macd_hist_prev": prev(macd_hist),
        "ema9": last(ema9), "ema21": last(ema21),
        "plus_di": plus_now, "minus_di": minus_now, "adx": last(adx),
        "vortex_plus": last(vi_plus), "vortex_minus": last(vi_minus),
        "vortex_plus_prev": prev(vi_plus), "vortex_minus_prev": prev(vi_minus),
        "vortex_spread": (last(vi_plus)-last(vi_minus)) if last(vi_plus) is not None and last(vi_minus) is not None else None,
        "vortex_spread_prev": (prev(vi_plus)-prev(vi_minus)) if prev(vi_plus) is not None and prev(vi_minus) is not None else None,
        "bollinger_upper": bb_upper_now, "bollinger_middle": bb_middle_now, "bollinger_lower": bb_lower_now,
        "bollinger_close": bb_close,
        "bollinger_period": bb_period, "bollinger_deviation": bb_deviation,
        "bollinger_width": bb_width_now, "bollinger_width_prev": bb_width_prev,
        "bollinger_middle_slope": bb_middle_slope, "bollinger_expanding": bb_expanding,
        "bollinger_squeeze": bb_squeeze, "bollinger_position": bb_position,
        "bollinger_false_breakout_side": bb_false_breakout_side,
        "plus_di_prev": plus_prev, "minus_di_prev": minus_prev,
        "adx_prev": prev(adx), "adx_prev2": prev2(adx),
        "di_spread": di_spread, "di_spread_prev": di_spread_prev,
        "di_spread_prev2": di_spread_prev2,
        "di_velocity": di_velocity, "di_acceleration": di_acceleration,
        "supreme_side": supreme_side, "supreme_strength": supreme_strength,
        "supreme_macd_fast": supreme_macd_fast, "supreme_macd_slow": supreme_macd_slow,
        "supreme_macd_signal": supreme_macd_signal,
        "supreme_roc_lookback": supreme_roc_lookback,
        "supreme_persistence_lookback": supreme_persistence_lookback,
        "supreme_normalization_lookback": supreme_normalization_lookback,
        "supreme_velocity_scale": velocity_scale,
        "supreme_acceleration_scale": acceleration_scale,
        "supreme_spread_macd_scale": spread_macd_scale,
        "supreme_roc_scale": roc_scale,
        "supreme_stage": supreme_stage, "supreme_spread_macd": supreme_spread_macd,
        "supreme_separation_change": separation_change,
        "supreme_separation_pressure": supreme_components["di_separation_pressure"],
        "supreme_gap_closing": gap_is_closing, "supreme_gap_widening": gap_is_widening,
        "supreme_roc": supreme_roc, "supreme_components": supreme_components,
        "fractal_up_arrow": up_arrow, "fractal_down_arrow": down_arrow,
        "fractal_early_up_arrow": early_up_arrow, "fractal_early_down_arrow": early_down_arrow,
        "fractal_period": fractal_period,
        "fractal_mapping": {"up_arrow": "PUT", "down_arrow": "CALL"},
        "candle_direction": direction, "candle_body_ratio": body_ratio, "candle_quality_timestamp": int(float(df.ts.iloc[closed_idx])),
        "opposing_wick_ratio": wick_ratio, "atr": last(atrv),
        **settings,
        "reference_trade_duration_seconds": 120,
    }}
