import numpy as np
import pandas as pd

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

def rsi(close, period=5):
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/period, adjust=False, min_periods=period).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/period, adjust=False, min_periods=period).mean()
    rs = gain / loss.replace(0, np.nan)
    out = 100 - (100 / (1 + rs))
    out = out.mask((loss == 0) & (gain > 0), 100)
    out = out.mask((gain == 0) & (loss > 0), 0)
    return out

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
    # Example: 10s -> Aroon 2 / OsMA 2-3-2; 1m -> 10 / 10-20-10;
    # 5m -> 50 / 50-100-50. Aroon requires a minimum period of 2.
    selected_tf_seconds = max(1.0, float(tf))
    reference_tf_seconds = 60.0
    scale = selected_tf_seconds / reference_tf_seconds
    available = len(candles)
    scaled_period = lambda base: max(2, int(base * scale + 0.5))
    aroon_n = scaled_period(10)
    osma_fast = scaled_period(10)
    osma_slow = max(osma_fast + 1, scaled_period(20))
    osma_signal = scaled_period(10)
    # Keep the 25-candle floor for the other fixed-lookback indicators
    # (DI/ATR and Alligator); Aroon/OsMA requirements grow with timeframe.
    vortex_n = 9\n    required_candles = max(25, aroon_n + 1, osma_slow + osma_signal + 5, vortex_n + 1)
    settings = {
        "aroon_period": aroon_n,
        "osma_fast": osma_fast,
        "osma_slow": osma_slow,
        "osma_signal_period": osma_signal,\n        "vortex_period": vortex_n,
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
    rsi5 = rsi(c, 5)
    ema9, ema21 = ema(c, 9), ema(c, 21)
    plus_di, minus_di, adx = directional_indicators(df)\n    vi_plus, vi_minus = vortex(df, vortex_n)
    fractal_period = 3
    up_arrow, down_arrow = fractals(df, fractal_period)
    early_up_arrow, early_down_arrow = early_fractals(df, fractal_period)
    atrv = atr(df)
    last = lambda s: float(s.iloc[-1]) if pd.notna(s.iloc[-1]) else None
    prev = lambda s: float(s.iloc[-2]) if len(s) > 1 and pd.notna(s.iloc[-2]) else None
    prev2 = lambda s: float(s.iloc[-3]) if len(s) > 2 and pd.notna(s.iloc[-3]) else None

    candle_range = max(1e-12, float(df.high.iloc[-1])-float(df.low.iloc[-1]))
    body_ratio = abs(float(df.close.iloc[-1])-float(df.open.iloc[-1]))/candle_range
    direction = "CALL" if c.iloc[-1] > float(df.open.iloc[-1]) else "PUT" if c.iloc[-1] < float(df.open.iloc[-1]) else "WAIT"
    if direction == "CALL":
        opposing_wick = max(0.0, float(df.high.iloc[-1])-max(float(df.open.iloc[-1]), float(df.close.iloc[-1])))
    elif direction == "PUT":
        opposing_wick = max(0.0, min(float(df.open.iloc[-1]), float(df.close.iloc[-1]))-float(df.low.iloc[-1]))
    else:
        opposing_wick = candle_range
    wick_ratio = opposing_wick/candle_range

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

    return {"ready": True, "values": {
        "price": float(c.iloc[-1]), "jaw": last(jaw), "teeth": last(teeth), "lips": last(lips),
        "jaw_prev": prev(jaw), "teeth_prev": prev(teeth), "lips_prev": prev(lips),
        "alligator_mouth_prev": alligator_mouth_prev,
        "aroon_up": last(au), "aroon_down": last(ad), "aroon_spread_prev": aroon_spread_prev,
        "osma": last(om), "osma_signal": last(oms), "osma_hist": last(oh), "osma_hist_prev": prev(oh),
        "macd_line": last(macd_line), "macd_signal": last(macd_signal),
        "macd_hist": last(macd_hist), "macd_hist_prev": prev(macd_hist),
        "ema9": last(ema9), "ema21": last(ema21),
        "rsi5": last(rsi5),
        "plus_di": plus_now, "minus_di": minus_now, "adx": last(adx),\n        "vortex_plus": last(vi_plus), "vortex_minus": last(vi_minus),\n        "vortex_plus_prev": prev(vi_plus), "vortex_minus_prev": prev(vi_minus),\n        "vortex_spread": (last(vi_plus)-last(vi_minus)) if last(vi_plus) is not None and last(vi_minus) is not None else None,\n        "vortex_spread_prev": (prev(vi_plus)-prev(vi_minus)) if prev(vi_plus) is not None and prev(vi_minus) is not None else None,
        "plus_di_prev": plus_prev, "minus_di_prev": minus_prev,
        "di_spread": di_spread, "di_spread_prev": di_spread_prev,
        "di_velocity": di_velocity, "di_acceleration": di_acceleration,
        "fractal_up_arrow": up_arrow, "fractal_down_arrow": down_arrow,
        "fractal_early_up_arrow": early_up_arrow, "fractal_early_down_arrow": early_down_arrow,
        "fractal_period": fractal_period,
        "fractal_mapping": {"up_arrow": "PUT", "down_arrow": "CALL"},
        "candle_direction": direction, "candle_body_ratio": body_ratio,
        "opposing_wick_ratio": wick_ratio, "atr": last(atrv),
        **settings,
        "reference_trade_duration_seconds": 120,
    }}
