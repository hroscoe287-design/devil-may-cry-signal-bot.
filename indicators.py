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

def atr(df, n=7):
    pc = df.close.shift()
    tr = pd.concat([df.high-df.low, (df.high-pc).abs(), (df.low-pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1/n, adjust=False, min_periods=n).mean()

def efficiency_ratio(close, period=10):
    """Kaufman's Efficiency Ratio: net movement divided by total path length."""
    net = close.diff(period).abs()
    path = close.diff().abs().rolling(period, min_periods=period).sum()
    return (net / path.replace(0, np.nan)).clip(0.0, 1.0)

def choppiness_index(df, period=14):
    """Choppiness Index: higher values indicate more range-bound movement."""
    high, low = df.high.astype(float), df.low.astype(float)
    close = df.close.astype(float)
    previous_close = close.shift()
    true_range = pd.concat([
        high - low, (high - previous_close).abs(), (low - previous_close).abs()
    ], axis=1).max(axis=1)
    tr_sum = true_range.rolling(period, min_periods=period).sum()
    price_range = (high.rolling(period, min_periods=period).max() -
                   low.rolling(period, min_periods=period).min())
    ratio = (tr_sum / price_range.replace(0, np.nan)).clip(lower=1.0)
    return (100.0 * np.log10(ratio) / np.log10(period)).clip(0.0, 100.0)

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

def fractals(df, period=2):
    # A period of 2 means two candles on each side: a five-candle pivot.
    # Confirm as soon as the third right-side candle has closed; do not wait
    # for an unnecessary eighth candle.
    up_arrow = down_arrow = False
    period = max(1, int(period))
    if len(df) >= (2 * period + 1):
        pivot = len(df) - 1 - period
        start, end = pivot - period, pivot + period + 1
        window_high = df.high.astype(float).iloc[start:end]
        window_low = df.low.astype(float).iloc[start:end]
        pivot_high, pivot_low = float(df.high.iloc[pivot]), float(df.low.iloc[pivot])
        up_arrow = bool(pivot_high == window_high.max() and (window_high == pivot_high).sum() == 1)
        down_arrow = bool(pivot_low == window_low.min() and (window_low == pivot_low).sum() == 1)
    return up_arrow, down_arrow

def early_fractals(df, period=2):
    # Provisional candidate: same three-candle left wing, evaluated after
    # exactly one right-side candle closes. It can still disappear.
    period = max(1, int(period))
    up_arrow = down_arrow = False
    right = 1
    if len(df) >= period + right + 1:
        pivot = len(df) - 1 - right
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


def vortex(df, period=10):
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


def calculate_future_sight(candles, timeframe_seconds):
    """Six adaptive readings from the latest 30 completed real broker candles."""
    frame = pd.DataFrame(candles)
    completed = frame.copy()
    if not completed.empty and "ts" in completed.columns and len(completed) > 1:
        try:
            last_ts = float(completed["ts"].iloc[-1])
            if last_ts > 10_000_000_000:
                last_ts /= 1000.0
            tf = max(1.0, float(timeframe_seconds))
            if last_ts >= time.time() - tf and last_ts + tf > time.time() + 0.25:
                completed = completed.iloc[:-1]
        except (TypeError, ValueError):
            pass

    fs = completed.tail(30).copy()
    result = {
        "candles_used": int(len(fs)), "ready": len(fs) == 30,
        "dominance": 0.0, "momentum_acceleration": 0.0,
        "swing_structure": 0.0, "wick_rejection": 0.0,
        "breakout_pressure": 0.0, "reversal_continuation": 0.0,
        "quality": 0.0, "trend_efficiency": 0.0,
        "status": "READY" if len(fs) == 30 else f"NEED {30-len(fs)} MORE COMPLETED CANDLES",
    }
    if len(fs) != 30:
        return result

    op = fs.open.astype(float).to_numpy()
    hi = fs.high.astype(float).to_numpy()
    lo = fs.low.astype(float).to_numpy()
    cl = fs.close.astype(float).to_numpy()
    ranges = np.maximum(hi - lo, 1e-12)
    bodies = cl - op
    body_ratio = np.clip(bodies / ranges, -1.0, 1.0)
    close_location = np.clip((2.0 * cl - hi - lo) / ranges, -1.0, 1.0)
    weights = np.linspace(0.55, 1.65, 30)
    weights /= weights.sum()
    mean_range = max(float(np.median(ranges)), 1e-12)

    # 1) Candle dominance: recent bodies plus where candles finish in their range.
    dominance = 0.65 * float(np.sum(body_ratio * weights)) + 0.35 * float(np.sum(close_location * weights))
    result["dominance"] = float(np.clip(dominance, -1.0, 1.0))

    # 2) Momentum acceleration: compare short and medium horizons, normalized
    # by observed candle range so the same thresholds work across assets.
    r3 = (cl[-1] - cl[-4]) / (3.0 * mean_range)
    r6 = (cl[-1] - cl[-7]) / (6.0 * mean_range)
    prior6 = (cl[-7] - cl[-13]) / (6.0 * mean_range)
    acceleration = 0.55 * np.tanh((r3 - prior6) / 1.8) + 0.45 * np.tanh((r6 - prior6) / 2.5)
    result["momentum_acceleration"] = float(np.clip(acceleration, -1.0, 1.0))

    # 3) Swing structure: compare the most recent confirmed 2-left/2-right
    # pivots with the prior pivots; ignore unconfirmed edge candidates.
    pivot_highs, pivot_lows = [], []
    for j in range(2, 28):
        if hi[j] > np.max(hi[j-2:j]) and hi[j] >= np.max(hi[j+1:j+3]):
            pivot_highs.append((j, hi[j]))
        if lo[j] < np.min(lo[j-2:j]) and lo[j] <= np.min(lo[j+1:j+3]):
            pivot_lows.append((j, lo[j]))
    high_progress = 0.0
    low_progress = 0.0
    if len(pivot_highs) >= 2:
        high_progress = np.tanh((pivot_highs[-1][1] - pivot_highs[-2][1]) / (2.0 * mean_range))
    if len(pivot_lows) >= 2:
        low_progress = np.tanh((pivot_lows[-1][1] - pivot_lows[-2][1]) / (2.0 * mean_range))
    structure = 0.5 * (high_progress + low_progress)
    result["swing_structure"] = float(np.clip(structure, -1.0, 1.0))

    # 4) Wick rejection: weighted lower-wick demand versus upper-wick supply,
    # adjusted by whether each candle actually closed in the rejection direction.
    upper = np.maximum(0.0, hi - np.maximum(op, cl)) / ranges
    lower = np.maximum(0.0, np.minimum(op, cl) - lo) / ranges
    wick_signal = np.clip((lower - upper) + 0.25 * close_location, -1.0, 1.0)
    result["wick_rejection"] = float(np.clip(np.sum(wick_signal * weights), -1.0, 1.0))

    # 5) Breakout pressure: require a meaningful close beyond the prior range;
    # a wick-only poke receives little credit and can count as rejection.
    prior_high = float(np.max(hi[:24]))
    prior_low = float(np.min(lo[:24]))
    band = max(prior_high - prior_low, mean_range)
    up_break = max(0.0, (cl[-1] - prior_high) / band)
    down_break = max(0.0, (prior_low - cl[-1]) / band)
    range_position = np.clip((cl[-1] - prior_low) / band, 0.0, 1.0)
    short_push = np.tanh((cl[-1] - cl[-4]) / (3.0 * mean_range))
    confirmed_break = np.tanh(4.0 * (up_break - down_break))
    edge_pressure = (2.0 * range_position) - 1.0
    breakout = 0.50 * confirmed_break + 0.30 * short_push + 0.20 * edge_pressure
    result["breakout_pressure"] = float(np.clip(breakout, -1.0, 1.0))

    # 6) Reversal/continuation: compare recent pressure with the preceding
    # leg, then discount reversals that have not reclaimed/failed key closes.
    recent_pressure = float(np.mean(body_ratio[-5:]))
    prior_pressure = float(np.mean(body_ratio[-10:-5]))
    full_leg = float(np.sum(body_ratio[-12:] * np.linspace(0.5, 1.5, 12)) / 12.0)
    reversal_impulse = recent_pressure - prior_pressure
    reversal = 0.0
    if prior_pressure > 0.12 and reversal_impulse < -0.12 and cl[-1] < np.mean(cl[-6:-1]):
        reversal = -min(1.0, abs(reversal_impulse) * 2.2)
    elif prior_pressure < -0.12 and reversal_impulse > 0.12 and cl[-1] > np.mean(cl[-6:-1]):
        reversal = min(1.0, abs(reversal_impulse) * 2.2)
    continuation = float(np.tanh(full_leg * 2.0))
    result["reversal_continuation"] = float(np.clip(0.60 * reversal + 0.40 * continuation, -1.0, 1.0))

    # Adaptive quality reflects agreement among the six independent readings
    # and price-path efficiency; it is diagnostic, not a probability of profit.
    readings = np.array([result[k] for k in (
        "dominance", "momentum_acceleration", "swing_structure",
        "wick_rejection", "breakout_pressure", "reversal_continuation"
    )], dtype=float)
    non_neutral = readings[np.abs(readings) >= 0.12]
    agreement = (abs(float(np.mean(np.sign(non_neutral)))) if len(non_neutral) else 0.0)
    path = float(np.sum(np.abs(np.diff(cl))))
    net = abs(float(cl[-1] - cl[0]))
    efficiency = net / max(path, 1e-12)
    result["trend_efficiency"] = round(float(np.clip(efficiency, 0.0, 1.0)), 3)
    result["quality"] = round(float(np.clip(0.65 * agreement + 0.35 * efficiency, 0.0, 1.0)), 3)
    result["status"] = (
        f"30 COMPLETED REAL CANDLES • QUALITY {result['quality']:.2f} • "
        f"TREND EFFICIENCY {result['trend_efficiency']:.2f}"
    )
    return result


def zigzag_structure(df, depth=3, atr_period=7, deviation_atr=0.6, max_age=20):
    """Confirmed, non-repainting swing structure for the selected candle timeframe."""
    if df is None or len(df) < (2 * depth + 5):
        return {"zigzag_direction":"WAIT","zigzag_points":0.0,"zigzag_max_points":15.0,
                "zigzag_status":"LOW SAMPLE","zigzag_last_type":None,"zigzag_last_age":None,
                "zigzag_pivots":[],"zigzag_depth":depth,"zigzag_deviation_atr":deviation_atr}
    high=df.high.astype(float).reset_index(drop=True)
    low=df.low.astype(float).reset_index(drop=True)
    close=df.close.astype(float).reset_index(drop=True)
    prev=close.shift(1)
    tr=pd.concat([high-low,(high-prev).abs(),(low-prev).abs()],axis=1).max(axis=1)
    atr_value=tr.ewm(alpha=1/max(2,atr_period),adjust=False,min_periods=atr_period).mean()
    pivots=[]
    # A pivot is accepted only after 'depth' candles have closed to its right.
    for i in range(depth, len(df)-depth):
        if i+depth >= len(df)-1:
            continue
        is_high=all(high.iloc[i] > high.iloc[j] for j in range(i-depth,i+depth+1) if j!=i)
        is_low=all(low.iloc[i] < low.iloc[j] for j in range(i-depth,i+depth+1) if j!=i)
        if is_high == is_low:
            continue
        kind="HIGH" if is_high else "LOW"
        price=float(high.iloc[i] if is_high else low.iloc[i])
        av=float(atr_value.iloc[i]) if pd.notna(atr_value.iloc[i]) else 0.0
        if pivots and pivots[-1]["type"]==kind:
            better=(price>pivots[-1]["price"]) if kind=="HIGH" else (price<pivots[-1]["price"])
            if better:
                pivots[-1]={"type":kind,"price":price,"index":i}
            continue
        if pivots:
            move=abs(price-pivots[-1]["price"])
            threshold=max(av*deviation_atr,abs(pivots[-1]["price"])*0.00005)
            if move < threshold:
                continue
        pivots.append({"type":kind,"price":price,"index":i})
    pivots=pivots[-8:]
    if not pivots:
        return {"zigzag_direction":"WAIT","zigzag_points":0.0,"zigzag_max_points":15.0,
                "zigzag_status":"NO CONFIRMED SWINGS","zigzag_last_type":None,"zigzag_last_age":None,
                "zigzag_pivots":[],"zigzag_depth":depth,"zigzag_deviation_atr":deviation_atr}
    last=pivots[-1]
    age=(len(df)-1)-last["index"]
    highs=[p["price"] for p in pivots if p["type"]=="HIGH"]
    lows=[p["price"] for p in pivots if p["type"]=="LOW"]
    higher_high=len(highs)>=2 and highs[-1]>highs[-2]
    higher_low=len(lows)>=2 and lows[-1]>lows[-2]
    lower_high=len(highs)>=2 and highs[-1]<highs[-2]
    lower_low=len(lows)>=2 and lows[-1]<lows[-2]
    direction="CALL" if higher_high and higher_low else "PUT" if lower_high and lower_low else "WAIT"
    # Reward confirmed structure aligned with the DI leader; never let ZigZag choose direction.
    status=("BULLISH HH + HL" if direction=="CALL" else "BEARISH LH + LL" if direction=="PUT"
            else "MIXED / TRANSITIONING")
    return {"zigzag_direction":direction,"zigzag_points":0.0,"zigzag_max_points":15.0,
            "zigzag_status":status,"zigzag_last_type":last["type"],"zigzag_last_age":age,
            "zigzag_pivots":[{"type":p["type"],"price":round(p["price"],8),"age":(len(df)-1)-p["index"]} for p in pivots],
            "zigzag_depth":depth,"zigzag_deviation_atr":deviation_atr}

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
    vortex_n = 10
    williams_period = 9
    bulls_power_ema_period = 11
    required_candles = max(25, aroon_n + 1, osma_slow + osma_signal + 5, vortex_n + 1, williams_period + 1, bulls_power_ema_period + 1)
    settings = {
        "aroon_period": aroon_n,
        "osma_fast": osma_fast,
        "osma_slow": osma_slow,
        "osma_signal_period": osma_signal,
        "vortex_period": vortex_n,
        "williams_period": williams_period,
        "bulls_power_ema_period": bulls_power_ema_period,
        "selected_timeframe_seconds": selected_tf_seconds,
        "reference_timeframe_seconds": reference_tf_seconds,
        "indicator_scale_factor": scale,
        "required_candles": required_candles,
        "available_candles": available,
        "history_ready": available >= required_candles,
    }
    future_sight = calculate_future_sight(candles, selected_tf_seconds)
    settings.update({"future_sight": future_sight,
        "future_sight_candles_used": future_sight["candles_used"],
        "future_sight_ready": future_sight["ready"]})
    if available < required_candles:
        return {"ready": False,
            "reason": f"Waiting for {required_candles} real candles for full Dante judgment; Future Sight independently reads 30 completed candles ({future_sight['candles_used']}/30)",
            "values": settings}
    df = pd.DataFrame(candles)
    c = df.close.astype(float)
    jaw, teeth, lips = alligator(df)
    au, ad = aroon(df, aroon_n)
    om, oms, oh = osma(c, osma_fast, osma_slow, osma_signal)
    macd_line, macd_signal, macd_hist = macd(c, 12, 26, 9)
    ema9, ema21 = ema(c, 9), ema(c, 21)
    plus_di, minus_di, adx = directional_indicators(df)
    vi_plus, vi_minus = vortex(df, vortex_n)
    williams_high = df.high.astype(float).rolling(williams_period, min_periods=williams_period).max()
    williams_low = df.low.astype(float).rolling(williams_period, min_periods=williams_period).min()
    williams_range = (williams_high - williams_low).replace(0, np.nan)
    williams_r = -100.0 * (williams_high - c) / williams_range
    bulls_power_ema = ema(c, bulls_power_ema_period)
    bulls_power = df.high.astype(float) - bulls_power_ema
    bb_period, bb_deviation = 10, 1.9
    bb_upper, bb_middle, bb_lower = bollinger(c, bb_period, bb_deviation)
    bb_width_series = (bb_upper - bb_lower) / bb_middle.abs().replace(0, np.nan)
    bb_width_median = bb_width_series.rolling(20, min_periods=10).median()
    # Independent Bollinger Bandwidth: 20-period, 2 standard deviations.
    bbw_period, bbw_deviation = 20, 2.0
    bbw_expansion_lookback, bbw_momentum_smoothing, bbw_squeeze_lookback = 5, 3, 50
    bbw_upper, bbw_middle, bbw_lower = bollinger(c, bbw_period, bbw_deviation)
    bbw_width_series = ((bbw_upper - bbw_lower) / bbw_middle.abs().replace(0, np.nan)) * 100.0
    bbw_baseline = bbw_width_series.rolling(bbw_squeeze_lookback, min_periods=20).median()
    bbw_slope_series = bbw_width_series.diff().rolling(bbw_momentum_smoothing, min_periods=bbw_momentum_smoothing).mean()
    bbw_acceleration_series = bbw_slope_series.diff(bbw_momentum_smoothing)
    fractal_period = 2
    # ATR(14) is used for the standalone volatility vote and Supreme context.
    atr_period = 14
    atrv = atr(df, atr_period)
    atr_baseline = atrv.rolling(20, min_periods=8).median()
    flow_er_period, flow_chop_period = 10, 14
    flow_er_series = efficiency_ratio(c, flow_er_period)
    flow_chop_series = choppiness_index(df, flow_chop_period)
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
    # Retain the newest fully confirmed pivot across closed history.
    fractal_last_arrow_side = "WAIT"
    fractal_last_arrow_age = None
    if len(closed_df) >= (2 * fractal_period + 1):
        highs = closed_df.high.astype(float).to_numpy()
        lows = closed_df.low.astype(float).to_numpy()
        for pivot_idx in range(fractal_period, len(closed_df) - fractal_period):
            left = pivot_idx - fractal_period
            right = pivot_idx + fractal_period + 1
            high_window = highs[left:right]
            low_window = lows[left:right]
            is_up = highs[pivot_idx] == high_window.max() and (high_window == highs[pivot_idx]).sum() == 1
            is_down = lows[pivot_idx] == low_window.min() and (low_window == lows[pivot_idx]).sum() == 1
            if is_down:
                fractal_last_arrow_side = "CALL"
                fractal_last_arrow_age = len(closed_df) - 1 - pivot_idx
            elif is_up:
                fractal_last_arrow_side = "PUT"
                fractal_last_arrow_age = len(closed_df) - 1 - pivot_idx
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

    # SUPREME candle intelligence: read the last three COMPLETED market candles.
    # Body direction, close location, rejection wicks, and prior-bar breakout
    # distinguish directional continuation from weak/failed pushes.
    candle_pressure_parts = []
    closed_position = len(df) + closed_idx
    for offset, weight in ((2, 0.20), (1, 0.30), (0, 0.50)):
        candle_idx = closed_position - offset
        if candle_idx < 0:
            continue
        co = float(df.open.iloc[candle_idx])
        ch = float(df.high.iloc[candle_idx])
        cl = float(df.low.iloc[candle_idx])
        cc = float(df.close.iloc[candle_idx])
        cr = max(1e-12, ch - cl)
        body = (cc - co) / cr
        close_location = (cc - cl) / cr
        upper_wick = (ch - max(co, cc)) / cr
        lower_wick = (min(co, cc) - cl) / cr
        pressure = body
        if body > 0:
            pressure += 0.15 if close_location >= 0.70 else 0.0
            pressure -= 0.45 * upper_wick
        elif body < 0:
            pressure -= 0.15 if close_location <= 0.30 else 0.0
            pressure += 0.45 * lower_wick
        candle_pressure_parts.append((max(-1.0, min(1.0, pressure)), weight))
    candle_pressure = (
        sum(value * weight for value, weight in candle_pressure_parts) /
        max(1e-12, sum(weight for _, weight in candle_pressure_parts))
    ) if candle_pressure_parts else 0.0
    previous_high = float(df.high.iloc[closed_position - 1]) if closed_position >= 1 else None
    previous_low = float(df.low.iloc[closed_position - 1]) if closed_position >= 1 else None
    latest_close = float(df.close.iloc[closed_position])
    if previous_high is not None and latest_close > previous_high and candle_pressure > 0:
        candle_pressure = min(1.0, candle_pressure + 0.25)
        candle_pattern = "BULLISH BREAKOUT"
    elif previous_low is not None and latest_close < previous_low and candle_pressure < 0:
        candle_pressure = max(-1.0, candle_pressure - 0.25)
        candle_pattern = "BEARISH BREAKDOWN"
    elif candle_pressure >= 0.30:
        candle_pattern = "BULLISH CONTINUATION"
    elif candle_pressure <= -0.30:
        candle_pattern = "BEARISH CONTINUATION"
    else:
        candle_pattern = "MIXED / INDECISION"
    candle_pressure = max(-1.0, min(1.0, candle_pressure))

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
    bbw_width_now = float(bbw_width_series.iloc[quality_idx]) if pd.notna(bbw_width_series.iloc[quality_idx]) else None
    bbw_width_prev = float(bbw_width_series.iloc[quality_idx-1]) if pd.notna(bbw_width_series.iloc[quality_idx-1]) else None
    bbw_width_old = float(bbw_width_series.iloc[quality_idx-bbw_expansion_lookback]) if pd.notna(bbw_width_series.iloc[quality_idx-bbw_expansion_lookback]) else None
    bbw_baseline_now = float(bbw_baseline.iloc[quality_idx]) if pd.notna(bbw_baseline.iloc[quality_idx]) else None
    bbw_slope_now = float(bbw_slope_series.iloc[quality_idx]) if pd.notna(bbw_slope_series.iloc[quality_idx]) else None
    bbw_acceleration = float(bbw_acceleration_series.iloc[quality_idx]) if pd.notna(bbw_acceleration_series.iloc[quality_idx]) else None
    bbw_change_5_pct = ((bbw_width_now / bbw_width_old - 1.0) * 100.0 if bbw_width_now is not None and bbw_width_old is not None and bbw_width_old > 0 else None)
    bbw_slope_pct = (bbw_slope_now / bbw_width_now * 100.0 if bbw_slope_now is not None and bbw_width_now > 0 else None)
    bbw_expansion_ratio = (bbw_width_now / bbw_baseline_now if bbw_width_now is not None and bbw_baseline_now is not None and bbw_baseline_now > 0 else None)
    bbw_expanding = bool(bbw_width_now is not None and bbw_width_prev is not None and bbw_width_now > bbw_width_prev * 1.01 and bbw_change_5_pct is not None and bbw_change_5_pct > 0)
    bbw_squeeze = bool(bbw_expansion_ratio is not None and bbw_expansion_ratio <= 0.75)
    bbw_previous_squeeze = bool(quality_idx > 0 and pd.notna(bbw_width_series.iloc[quality_idx-1]) and pd.notna(bbw_baseline.iloc[quality_idx-1]) and bbw_width_series.iloc[quality_idx-1] <= bbw_baseline.iloc[quality_idx-1] * 0.75)
    bbw_squeeze_release = bool(bbw_previous_squeeze and bbw_expanding)
    bbw_accelerating = bool(bbw_acceleration is not None and bbw_acceleration > 0)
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

    # DI Spread Strength: integrated 0-100 measure of separation and follow-through.
    gap_now_strength = abs(di_spread) if di_spread is not None else 0.0
    gap_prev_strength = abs(di_spread_prev) if di_spread_prev is not None else None
    gap_prev2_strength = abs(di_spread_prev2) if di_spread_prev2 is not None else None
    gap_growth_strength = gap_now_strength-gap_prev_strength if gap_prev_strength is not None else 0.0
    prior_gap_growth_strength = gap_prev_strength-gap_prev2_strength if gap_prev_strength is not None and gap_prev2_strength is not None else 0.0
    gap_acceleration_strength = gap_growth_strength-prior_gap_growth_strength
    spread_component_size = min(1.0, gap_now_strength/25.0)
    spread_component_expansion = min(1.0, max(0.0, gap_growth_strength)/5.0)
    spread_component_acceleration = min(1.0, max(0.0, gap_acceleration_strength)/2.5)
    spread_signs = [1 if x is not None and x > 0 else -1 if x is not None and x < 0 else 0
                    for x in (di_spread, di_spread_prev, di_spread_prev2)]
    nonzero_signs = [x for x in spread_signs if x]
    leader_sign_now = 1 if di_spread is not None and di_spread > 0 else -1 if di_spread is not None and di_spread < 0 else 0
    spread_component_stability = (sum(1 for x in nonzero_signs if x == leader_sign_now)/len(nonzero_signs)
                                   if nonzero_signs and leader_sign_now else 0.0)
    spread_component_resistance = (min(1.0, max(0.0, gap_now_strength/gap_prev_strength))
                                   if gap_prev_strength is not None and gap_prev_strength > 1e-9
                                   else (1.0 if gap_now_strength > 0 else 0.0))
    di_spread_strength_score = round(100.0 * (
        0.35*spread_component_size + 0.25*spread_component_expansion +
        0.15*spread_component_acceleration + 0.15*spread_component_stability +
        0.10*spread_component_resistance
    ), 2)
    di_spread_strength_state = ("EXTREME" if di_spread_strength_score >= 90 else
                                "VERY STRONG" if di_spread_strength_score >= 75 else
                                "STRONG" if di_spread_strength_score >= 60 else
                                "BUILDING" if di_spread_strength_score >= 40 else
                                "WEAK" if di_spread_strength_score >= 20 else "VERY WEAK")

    flow_er = last(flow_er_series)
    flow_er_prev = prev(flow_er_series)
    flow_chop = last(flow_chop_series)
    flow_net_start = quality_idx - flow_er_period
    flow_net = (float(c.iloc[quality_idx]) - float(c.iloc[flow_net_start])
                if flow_net_start >= 0 else 0.0)
    flow_side = "CALL" if flow_net > 0 else "PUT" if flow_net < 0 else "WAIT"
    current_di_side = "CALL" if di_spread is not None and di_spread > 0 else (
                      "PUT" if di_spread is not None and di_spread < 0 else "WAIT")
    opposing_di_velocity = (
        current_di_side == "CALL" and di_velocity is not None and di_velocity < 0
    ) or (
        current_di_side == "PUT" and di_velocity is not None and di_velocity > 0
    )
    flow_er_fading = (flow_er is not None and flow_er_prev is not None and
                      flow_er < flow_er_prev * 0.80)
    flow_momentum_exhaustion = bool(
        (flow_er_fading and opposing_di_velocity) or
        (body_ratio < 0.20 and wick_ratio > 0.60)
    )

    vortex_spread_series = vi_plus - vi_minus
    vortex_spread_now = last(vortex_spread_series)
    vortex_spread_previous = prev(vortex_spread_series)
    vortex_spread_previous2 = prev2(vortex_spread_series)
    vortex_velocity = (vortex_spread_now - vortex_spread_previous
                       if vortex_spread_now is not None and vortex_spread_previous is not None else None)
    vortex_velocity_previous = (vortex_spread_previous - vortex_spread_previous2
                                if vortex_spread_previous is not None and vortex_spread_previous2 is not None else None)
    vortex_acceleration = (vortex_velocity - vortex_velocity_previous
                           if vortex_velocity is not None and vortex_velocity_previous is not None else None)
    vortex_projection_delta = (vortex_velocity or 0.0) + 0.5 * (vortex_acceleration or 0.0)
    vortex_projected_spread = (vortex_spread_now + vortex_projection_delta
                               if vortex_spread_now is not None else None)
    vortex_toward_cross = (
        -vortex_projection_delta if vortex_spread_now is not None and vortex_spread_now > 0 else
        vortex_projection_delta if vortex_spread_now is not None and vortex_spread_now < 0 else 0.0
    )
    vortex_cross_eta = (abs(vortex_spread_now) / vortex_toward_cross
                        if vortex_spread_now is not None and vortex_toward_cross > 1e-9 else None)
    vortex_cross_approaching = bool(
        vortex_spread_now is not None and vortex_projected_spread is not None and
        vortex_toward_cross > 1e-9 and (
            (vortex_spread_now > 0 and vortex_projected_spread <= 0) or
            (vortex_spread_now < 0 and vortex_projected_spread >= 0) or
            (vortex_cross_eta is not None and vortex_cross_eta <= 1.5 and
             abs(vortex_projected_spread) < abs(vortex_spread_now))
        )
    )
    vortex_projected_side = (
        "CALL" if vortex_projected_spread is not None and vortex_projected_spread > 0 else
        "PUT" if vortex_projected_spread is not None and vortex_projected_spread < 0 else "WAIT"
    )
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
    # quality_idx is deliberately -1 (latest forming candle). Convert it to
    # a positive positional index before applying lookbacks; comparing -1 to
    # the lookback incorrectly forced ROC to None and sliced persistence empty.
    roc_idx = quality_idx if quality_idx >= 0 else len(c) + quality_idx
    roc_base_idx = roc_idx - supreme_roc_lookback
    roc_base = float(c.iloc[roc_base_idx]) if roc_base_idx >= 0 else 0.0
    roc_now = float(c.iloc[roc_idx]) if 0 <= roc_idx < len(c) else 0.0
    supreme_roc = ((roc_now / roc_base - 1.0) * 100.0
                   if roc_base and np.isfinite(roc_base) else None)
    persistence_start = max(0, roc_idx - supreme_persistence_lookback + 1)
    recent_spreads = [
        float(x) for x in di_spread_series.iloc[persistence_start:roc_idx+1]
        if pd.notna(x)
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
    atr_now = float(atrv.iloc[quality_idx]) if pd.notna(atrv.iloc[quality_idx]) else 0.0
    atr_base = float(atr_baseline.iloc[quality_idx]) if pd.notna(atr_baseline.iloc[quality_idx]) else None
    atr_pct = (atr_now / abs(float(c.iloc[quality_idx])) * 100.0
               if atr_now > 0 and float(c.iloc[quality_idx]) != 0 else 0.0)
    atr_expansion_ratio = atr_now / atr_base if atr_base and atr_base > 0 else 1.0
    # Volatility is deliberately non-directional: it can increase confidence
    # only when DI velocity/acceleration already provide a direction.
    volatility_expanding = atr_expansion_ratio >= 1.05
    volatility_rapid = atr_expansion_ratio >= 1.25
    volatility_score = max(0.0, min(1.0, (atr_expansion_ratio - 1.0) / 0.40))
    if bb_expanding:
        volatility_score = max(volatility_score, 0.65)
    volatility_state = ("RAPID EXPANSION" if volatility_rapid else
                        "EXPANDING" if volatility_expanding or bb_expanding else
                        "CONTRACTING" if atr_expansion_ratio <= 0.92 else "NORMAL")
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
    # Project the current DI gap one candle forward using measured spread
    # velocity and half-weighted acceleration. This is a forecast, not a claim
    # that a crossover is certain; candle confirmation decides whether to act.
    projected_di_spread = (
        di_spread + (di_velocity or 0.0) + 0.5 * (di_acceleration or 0.0)
        if di_spread is not None else None
    )
    projected_cross_side = (
        "CALL" if projected_di_spread is not None and projected_di_spread > 0 else
        "PUT" if projected_di_spread is not None and projected_di_spread < 0 else "WAIT"
    )
    projection_delta = (di_velocity or 0.0) + 0.5 * (di_acceleration or 0.0)
    cross_target_side = (
        "PUT" if di_spread is not None and di_spread > 0 and projection_delta < 0 else
        "CALL" if di_spread is not None and di_spread < 0 and projection_delta > 0 else
        projected_cross_side
    )
    projection_speed = abs(di_velocity or 0.0) + 0.5 * abs(di_acceleration or 0.0)
    toward_cross_speed = (
        -1.0 * (1.0 if di_spread > 0 else -1.0) * projection_delta
        if di_spread is not None and di_spread != 0 else 0.0
    )
    cross_eta_candles = (
        abs(di_spread) / toward_cross_speed
        if di_spread is not None and toward_cross_speed > 1e-9 else None
    )
    supreme_cross_approaching = bool(
        di_spread is not None and projected_di_spread is not None and
        toward_cross_speed > 1e-9 and (
            (di_spread > 0 and projected_di_spread <= 0) or
            (di_spread < 0 and projected_di_spread >= 0) or
            (cross_eta_candles is not None and cross_eta_candles <= 1.5 and
             abs(projected_di_spread) < abs(di_spread))
        )
    )

    # DI Crossover Persistence Predictor: use completed-candle DI spreads only.
    # It forecasts an approaching cross and separately estimates whether the
    # projected leader can hold for the next selected-timeframe candle(s).
    closed_spreads = [
        float(x) for x in di_spread_series.iloc[:len(di_spread_series) + closed_idx + 1].dropna().tail(8)
    ]
    fs_current = closed_spreads[-1] if closed_spreads else None
    fs_deltas = np.diff(closed_spreads[-6:]) if len(closed_spreads) >= 2 else np.array([])
    fs_slope = float(np.mean(fs_deltas[-3:])) if len(fs_deltas) else 0.0
    fs_prior_slope = float(np.mean(fs_deltas[-5:-2])) if len(fs_deltas) >= 5 else fs_slope
    fs_accel = fs_slope - fs_prior_slope
    fs_projected_next = (fs_current + fs_slope + 0.5 * fs_accel) if fs_current is not None else None
    fs_toward_zero = (
        fs_current is not None and fs_current != 0 and fs_slope * fs_current < 0
    )
    fs_cross_eta = (
        abs(fs_current) / max(1e-9, abs(fs_slope + 0.5 * fs_accel))
        if fs_toward_zero else None
    )
    fs_target_side = (
        "CALL" if fs_projected_next is not None and fs_projected_next > 0 else
        "PUT" if fs_projected_next is not None and fs_projected_next < 0 else "WAIT"
    )
    fs_flips = sum(
        1 for a, b in zip(closed_spreads[-7:-1], closed_spreads[-6:])
        if a * b < 0
    )
    fs_noise = float(np.median(np.abs(fs_deltas))) if len(fs_deltas) else 0.0
    fs_hold_projections = []
    if fs_projected_next is not None and fs_target_side != "WAIT":
        for horizon in (1, 2, 3):
            projected = fs_current + horizon * fs_slope + 0.5 * horizon * horizon * fs_accel
            fs_hold_projections.append(projected)
    fs_target_sign = 1 if fs_target_side == "CALL" else -1 if fs_target_side == "PUT" else 0
    fs_hold_count = sum(
        1 for projected in fs_hold_projections
        if fs_target_sign * projected > max(0.05, fs_noise * 0.15)
    )
    fs_slope_support = (
        sum(1 for d in fs_deltas[-4:] if fs_target_sign * d > 0) / min(4, len(fs_deltas))
        if fs_target_sign and len(fs_deltas) else 0.0
    )
    fs_approach_support = (
        sum(1 for d in fs_deltas[-4:] if fs_current is not None and -np.sign(fs_current) * d > 0)
        / min(4, len(fs_deltas))
        if fs_current is not None and fs_current != 0 and len(fs_deltas) else 0.0
    )
    fs_flip_quality = max(0.0, 1.0 - fs_flips / 3.0)
    fs_hold_quality = fs_hold_count / 3.0
    fs_quality = (
        0.40 * fs_hold_quality +
        0.25 * fs_slope_support +
        0.20 * fs_flip_quality +
        0.15 * (fs_approach_support if fs_toward_zero else fs_slope_support)
    ) if len(closed_spreads) >= 5 else 0.0
    fs_confidence = round(100.0 * max(0.0, min(1.0, fs_quality)), 1)
    fs_cross_status = (
        "CROSS IMMINENT" if fs_toward_zero and fs_cross_eta is not None and fs_cross_eta <= 1.5 else
        "APPROACHING" if fs_toward_zero else
        "CROSS CONFIRMED" if len(closed_spreads) >= 2 and closed_spreads[-1] * closed_spreads[-2] < 0 else
        "NO CROSS PROJECTED"
    )
    fs_persistence_status = (
        "HOLD LIKELY" if fs_confidence >= 75 and fs_hold_count >= 2 and fs_flips <= 1 else
        "HOLD POSSIBLE" if fs_confidence >= 55 and fs_hold_count >= 1 else
        "FALSE CROSS RISK" if fs_flips >= 2 or fs_confidence < 40 else
        "WAIT FOR CONFIRMATION"
    )
    fs_eta_seconds = fs_cross_eta * selected_tf_seconds if fs_cross_eta is not None else None
    fs_hold_seconds = fs_hold_count * selected_tf_seconds

    spread_typical_scale = adaptive_abs_scale(di_spread_series, 5.0)
    cross_proximity = max(0.0, min(
        1.0, 1.0 - abs(di_spread or 0.0) / spread_typical_scale
    ))
    cross_projection_pressure = (
        norm((di_velocity or 0.0) + 0.5 * (di_acceleration or 0.0), velocity_scale)
        * cross_proximity
    )
    leader_sign = 1.0 if (di_spread or 0.0) > 0 else -1.0 if (di_spread or 0.0) < 0 else 0.0
    separation_continuation_score = max(-1.0, min(1.0,
        leader_sign * (
            0.45 * norm(di_velocity, velocity_scale) +
            0.20 * norm(di_acceleration, acceleration_scale) +
            0.35 * candle_pressure
        )
    ))
    candle_pressure_side = (
        "CALL" if candle_pressure >= 0.15 else
        "PUT" if candle_pressure <= -0.15 else "WAIT"
    )

    supreme_components = {
        "di_velocity": norm(di_velocity, velocity_scale),
        "di_acceleration": norm(di_acceleration, acceleration_scale),
        "di_separation_pressure": norm(separation_pressure_raw, separation_scale),
        "di_spread_macd": norm(supreme_spread_macd, spread_macd_scale),
        "aroon_pressure": norm(aroon_spread, 100.0),
        "price_roc": norm(supreme_roc, roc_scale),
        "di_persistence": supreme_persistence,
        "volatility_impulse": (0.70 * norm(di_velocity, velocity_scale) +
                               0.30 * norm(di_acceleration, acceleration_scale)) * volatility_score,
        "cross_projection": cross_projection_pressure,
        "candle_pressure": candle_pressure,
    }
    # The Supreme blend gives most influence to DI movement and candle behavior.
    # Weights total exactly 1.00; volatility only amplifies existing direction.
    supreme_composite = (
        0.22 * supreme_components["di_velocity"] +
        0.13 * supreme_components["di_acceleration"] +
        0.12 * supreme_components["di_separation_pressure"] +
        0.10 * supreme_components["di_spread_macd"] +
        0.04 * supreme_components["aroon_pressure"] +
        0.01 * supreme_components["price_roc"] +
        0.10 * supreme_components["di_persistence"] +
        0.08 * supreme_components["volatility_impulse"] +
        0.08 * supreme_components["cross_projection"] +
        0.12 * supreme_components["candle_pressure"]
    )
    # When ATR expands and the DI gap is actively closing, allow a modestly
    # earlier prediction threshold, but keep velocity agreement mandatory.
    gap_probe_now = abs(di_spread or 0.0)
    gap_probe_prev = abs(di_spread_prev) if di_spread_prev is not None else gap_probe_now
    early_reversal_setup = (
        di_spread is not None and di_spread_prev is not None and
        gap_probe_now < gap_probe_prev and di_velocity is not None and
        ((di_spread > 0 and di_velocity < 0) or (di_spread < 0 and di_velocity > 0))
    )
    supreme_early_threshold = (0.11 if early_reversal_setup and
                               (volatility_expanding or bb_expanding) else 0.15)
    supreme_side = ("CALL" if supreme_composite >= supreme_early_threshold else
                    "PUT" if supreme_composite <= -supreme_early_threshold else "WAIT")
    supreme_strength = min(1.0, abs(supreme_composite))
    live_di_side = "CALL" if di_spread is not None and di_spread > 0 else "PUT" if di_spread is not None and di_spread < 0 else "WAIT"
    gap_now = abs(di_spread or 0.0)
    gap_was = abs(di_spread_prev) if di_spread_prev is not None else gap_now
    gap_is_closing = gap_now < gap_was
    gap_is_widening = gap_now > gap_was
    if supreme_cross_approaching:
        supreme_stage = f"CROSSOVER APPROACHING — pressure toward {cross_target_side} in {cross_eta_candles:.1f} candles" if cross_eta_candles is not None else f"CROSSOVER APPROACHING — pressure toward {cross_target_side}"
    elif live_di_side != "WAIT" and gap_now >= 15 and gap_is_widening and not gap_is_closing and candle_pressure_side == live_di_side:
        supreme_stage = "WIDE X CONTINUATION — DI + CANDLES ALIGNED"
    elif live_di_side != "WAIT" and gap_now >= 15 and gap_is_widening and not gap_is_closing:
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

    # Future Sight is calculated independently from the latest 30 completed real candles.
    future_sight = calculate_future_sight(candles, selected_tf_seconds)

    # Buyer/seller features. Volume measures are emitted only when actual
    # broker candle volume is present; never manufacture volume from price ticks.
    bears_power = df.low.astype(float) - bulls_power_ema
    upper_wick_series = df.high.astype(float) - pd.concat([df.open.astype(float), c], axis=1).max(axis=1)
    lower_wick_series = pd.concat([df.open.astype(float), c], axis=1).min(axis=1) - df.low.astype(float)
    range_series = (df.high.astype(float) - df.low.astype(float)).replace(0, np.nan)
    wick_pressure_series = ((lower_wick_series - upper_wick_series) / range_series).clip(-1.0, 1.0)
    wick_pressure = float(wick_pressure_series.iloc[closed_idx]) if pd.notna(wick_pressure_series.iloc[closed_idx]) else 0.0
    volume_col = next((name for name in ("volume", "tick_volume", "vol") if name in df.columns), None)
    volume_pressure = force_index_score = None
    if volume_col is not None:
        real_volume = pd.to_numeric(df[volume_col], errors="coerce").fillna(0.0).astype(float)
        recent_volume = real_volume.iloc[:len(df) + closed_idx + 1].tail(10)
        if float(recent_volume.sum()) > 0:
            signed_volume = ((2.0 * c - df.high.astype(float) - df.low.astype(float)) /
                             range_series).fillna(0.0) * real_volume
            recent_signed = signed_volume.iloc[:len(df) + closed_idx + 1].tail(10)
            volume_pressure = float(recent_signed.sum() / max(1e-9, recent_volume.sum()))
            force = c.diff().fillna(0.0) * real_volume
            force_scale = float((atrv * real_volume).iloc[:len(df) + closed_idx + 1].tail(20).median())
            force_value = float(force.iloc[closed_idx])
            force_index_score = max(-1.0, min(1.0, force_value / max(1e-9, force_scale))) if force_scale > 0 else None

    return {"ready": True, "values": {
        "future_sight": future_sight,
        "future_sight_candles_used": future_sight["candles_used"],
        "future_sight_ready": future_sight["ready"],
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
        "williams_r": last(williams_r), "williams_r_prev": prev(williams_r),
        "williams_period": williams_period,
        "bulls_power": last(bulls_power), "bulls_power_prev": prev(bulls_power),
        "bears_power": last(bears_power), "bears_power_prev": prev(bears_power),
        "buyer_seller_wick_pressure": wick_pressure,
        "buyer_seller_volume_pressure": volume_pressure,
        "buyer_seller_force_index": force_index_score,
        "bulls_power_ema": last(bulls_power_ema), "bulls_power_ema_period": bulls_power_ema_period,
        "vortex_plus_prev": prev(vi_plus), "vortex_minus_prev": prev(vi_minus),
        "vortex_spread": (last(vi_plus)-last(vi_minus)) if last(vi_plus) is not None and last(vi_minus) is not None else None,
        "vortex_spread_prev": (prev(vi_plus)-prev(vi_minus)) if prev(vi_plus) is not None and prev(vi_minus) is not None else None,
        "vortex_spread_prev2": vortex_spread_previous2,
        "vortex_velocity": vortex_velocity, "vortex_acceleration": vortex_acceleration,
        "vortex_projected_spread": vortex_projected_spread,
        "vortex_projected_side": vortex_projected_side,
        "vortex_cross_approaching": vortex_cross_approaching,
        "vortex_cross_eta_candles": vortex_cross_eta,
        "bollinger_upper": bb_upper_now, "bollinger_middle": bb_middle_now, "bollinger_lower": bb_lower_now,
        "bollinger_close": bb_close,
        "bollinger_period": bb_period, "bollinger_deviation": bb_deviation,
        "bollinger_width": bb_width_now, "bollinger_width_prev": bb_width_prev,
        "bollinger_middle_slope": bb_middle_slope, "bollinger_expanding": bb_expanding,
        "bollinger_squeeze": bb_squeeze, "bollinger_position": bb_position,
        "bollinger_false_breakout_side": bb_false_breakout_side,
        "bbw_period": bbw_period, "bbw_deviation": bbw_deviation,
        "bbw_expansion_lookback": bbw_expansion_lookback, "bbw_momentum_smoothing": bbw_momentum_smoothing,
        "bbw_squeeze_lookback": bbw_squeeze_lookback, "bbw_width": bbw_width_now,
        "bbw_width_prev": bbw_width_prev, "bbw_change_5_pct": bbw_change_5_pct,
        "bbw_slope": bbw_slope_now, "bbw_slope_pct": bbw_slope_pct,
        "bbw_acceleration": bbw_acceleration, "bbw_expansion_ratio": bbw_expansion_ratio,
        "bbw_expanding": bbw_expanding, "bbw_accelerating": bbw_accelerating,
        "bbw_squeeze": bbw_squeeze, "bbw_squeeze_release": bbw_squeeze_release,
        "plus_di_prev": plus_prev, "minus_di_prev": minus_prev,
        "adx_prev": prev(adx), "adx_prev2": prev2(adx),
        "di_spread": di_spread, "di_spread_prev": di_spread_prev,
        "di_spread_prev2": di_spread_prev2,
        "di_velocity": di_velocity, "di_acceleration": di_acceleration,
        "di_spread_strength": di_spread_strength_score,
        "di_spread_strength_state": di_spread_strength_state,
        "di_spread_strength_components": {
            "gap_size": round(35*spread_component_size, 2),
            "expansion": round(25*spread_component_expansion, 2),
            "acceleration": round(15*spread_component_acceleration, 2),
            "stability": round(15*spread_component_stability, 2),
            "gap_retention": round(10*spread_component_resistance, 2),
        },
        "flow_efficiency_ratio": flow_er, "flow_efficiency_ratio_prev": flow_er_prev,
        "flow_choppiness": flow_chop, "flow_side": flow_side,
        "flow_er_period": flow_er_period, "flow_chop_period": flow_chop_period,
        "flow_momentum_exhaustion": flow_momentum_exhaustion,
        "supreme_side": supreme_side, "supreme_strength": supreme_strength,
        "supreme_macd_fast": supreme_macd_fast, "supreme_macd_slow": supreme_macd_slow,
        "supreme_macd_signal": supreme_macd_signal,
        "supreme_roc_lookback": supreme_roc_lookback,
        "supreme_early_threshold": supreme_early_threshold,
        "atr_period": atr_period, "atr_expansion_ratio": atr_expansion_ratio,
        "volatility_score": volatility_score, "volatility_state": volatility_state,
        "volatility_expanding": volatility_expanding or bb_expanding,
        "volatility_rapid": volatility_rapid,
        "supreme_persistence_lookback": supreme_persistence_lookback,
        "supreme_normalization_lookback": supreme_normalization_lookback,
        "supreme_velocity_scale": velocity_scale,
        "supreme_acceleration_scale": acceleration_scale,
        "supreme_spread_macd_scale": spread_macd_scale,
        "supreme_roc_scale": roc_scale,
        "supreme_stage": supreme_stage, "supreme_spread_macd": supreme_spread_macd,
        "supreme_projected_di_spread": projected_di_spread,
        "supreme_projected_cross_side": projected_cross_side,
        "supreme_cross_target_side": cross_target_side,
        "supreme_cross_eta_candles": cross_eta_candles,
        "supreme_cross_approaching": supreme_cross_approaching,
        "di_persistence_status": fs_persistence_status,
        "di_crossover_status": fs_cross_status,
        "di_crossover_target": fs_target_side,
        "di_crossover_eta_candles": round(fs_cross_eta, 2) if fs_cross_eta is not None else None,
        "di_crossover_eta_seconds": round(fs_eta_seconds, 2) if fs_eta_seconds is not None else None,
        "di_persistence_confidence": fs_confidence,
        "di_expected_hold_candles": fs_hold_count,
        "di_expected_hold_seconds": round(fs_hold_seconds, 2),
        "di_recent_cross_flips": fs_flips,
        "di_completed_spreads_used": len(closed_spreads),
        "di_persistence_projected_spreads": [round(x, 3) for x in fs_hold_projections],

        "supreme_cross_projection_pressure": cross_projection_pressure,
        "supreme_candle_pressure": candle_pressure,
        "supreme_candle_pressure_side": candle_pressure_side,
        "supreme_candle_pattern": candle_pattern,
        "supreme_separation_continuation_score": separation_continuation_score,
        "supreme_separation_change": separation_change,
        "supreme_separation_pressure": supreme_components["di_separation_pressure"],
        "supreme_gap_closing": gap_is_closing, "supreme_gap_widening": gap_is_widening,
        "supreme_roc": supreme_roc, "supreme_components": supreme_components,
        "supreme_early_threshold": supreme_early_threshold,
        "atr_period": atr_period, "atr_expansion_ratio": atr_expansion_ratio,
        "volatility_score": volatility_score, "volatility_state": volatility_state,
        "volatility_expanding": volatility_expanding or bb_expanding,
        "volatility_rapid": volatility_rapid,
        "fractal_up_arrow": up_arrow, "fractal_down_arrow": down_arrow,
        "fractal_early_up_arrow": early_up_arrow, "fractal_early_down_arrow": early_down_arrow,
        "fractal_last_arrow_side": fractal_last_arrow_side,
        "fractal_last_arrow_age": fractal_last_arrow_age,
        "fractal_period": fractal_period,
        "fractal_mapping": {"up_arrow": "PUT", "down_arrow": "CALL"},
        "candle_direction": direction, "candle_body_ratio": body_ratio, "candle_quality_timestamp": int(float(df.ts.iloc[closed_idx])),
        "opposing_wick_ratio": wick_ratio, "atr": last(atrv),
        **settings,
        "reference_trade_duration_seconds": 120,
    }}
