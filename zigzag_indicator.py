import pandas as pd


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

