"""Causal fast fractals. Provisional candidates are informational, never entry triggers."""
import numpy as np
import pandas as pd

def _wick(row, high_side):
    span=max(1e-12,float(row.high)-float(row.low))
    top=max(float(row.open),float(row.close)); bottom=min(float(row.open),float(row.close))
    return max(0.0,float(row.high)-top if high_side else bottom-float(row.low))/span

def fractal_signals(df,period=2,min_depth=0.0,min_wick=0.0):
    required={"open","high","low","close"}
    if not required.issubset(df.columns): raise ValueError("OHLC columns required")
    f=df.reset_index(drop=True).astype({k:float for k in required}); n=len(f)
    cols=["standard_high","standard_low","fast_high","fast_low","provisional_high","provisional_low"]
    out=pd.DataFrame(False,index=f.index,columns=cols); period=max(1,int(period))
    for i in range(n):
        # Standard pivot: period closed candles on each side.
        p=i-period
        if p>=period:
            left=f.iloc[p-period:p]; right=f.iloc[p+1:i+1]; row=f.iloc[p]
            if float(row.high)>max(float(left.high.max()),float(right.high.max())) and _wick(row,True)>=min_wick: out.at[i,"standard_high"]=True
            if float(row.low)<min(float(left.low.min()),float(right.low.min())) and _wick(row,False)>=min_wick: out.at[i,"standard_low"]=True
        # Fast pivot: period left candles and one closed right candle.
        p=i-1
        if p>=period:
            left=f.iloc[p-period:p]; row=f.iloc[p]; right=f.iloc[i]
            atr=(f.high-f.low).rolling(14,min_periods=3).mean().iloc[p]
            scale=max(1e-12,float(atr) if pd.notna(atr) else float(row.high)-float(row.low))
            hi=max(float(left.high.max()),float(right.high)); lo=min(float(left.low.min()),float(right.low))
            if float(row.high)>hi and (float(row.high)-hi)/scale>=min_depth and _wick(row,True)>=min_wick: out.at[i,"fast_high"]=True
            if float(row.low)<lo and (lo-float(row.low))/scale>=min_depth and _wick(row,False)>=min_wick: out.at[i,"fast_low"]=True
        # Lag-0 provisional mark on the current completed bar.
        if i>=period:
            left=f.iloc[i-period:i]; row=f.iloc[i]
            if float(row.high)>float(left.high.max()) and _wick(row,True)>=min_wick: out.at[i,"provisional_high"]=True
            if float(row.low)<float(left.low.min()) and _wick(row,False)>=min_wick: out.at[i,"provisional_low"]=True
    return out

def strategy_side(fractal_row,di_side):
    if di_side=="CALL" and bool(fractal_row.get("fast_low",False)): return "CALL"
    if di_side=="PUT" and bool(fractal_row.get("fast_high",False)): return "PUT"
    return "WAIT"

def latest_setup(df,di_side,period=2,max_age=4,min_depth=0.0,min_wick=0.0):
    """Return recent DI-aligned fast AND standard confirmations separately.

    CALL uses a confirmed low pivot (the dashboard's red downward CALL arrow).
    PUT uses a confirmed high pivot (the dashboard's green upward PUT arrow).
    Provisional pivots remain informational and never count as confirmation.
    """
    empty = {"status":"NONE","trigger":False,"direction":"WAIT","age":None,
             "fast_age":None,"standard_age":None,"fast_trigger":False,
             "standard_trigger":False,"provisional":False,"standard":"NONE",
             "fast_low":False,"fast_high":False,"provisional_low":False,
             "provisional_high":False,"max_age":int(max_age),"period":int(period)}
    if df is None or len(df)==0 or di_side not in ("CALL","PUT"):
        return empty
    s=fractal_signals(df,period,min_depth,min_wick); n=len(s)
    fast_col="fast_low" if di_side=="CALL" else "fast_high"
    standard_col="standard_low" if di_side=="CALL" else "standard_high"
    fast_hits=np.flatnonzero(s[fast_col].to_numpy())
    standard_hits=np.flatnonzero(s[standard_col].to_numpy())
    fast_last=int(fast_hits[-1]) if len(fast_hits) else None
    standard_last=int(standard_hits[-1]) if len(standard_hits) else None
    fast_age=n-1-fast_last if fast_last is not None else None
    standard_age=n-1-standard_last if standard_last is not None else None
    limit=max(0,int(max_age))
    fast_active=fast_age is not None and fast_age<=limit
    standard_active=standard_age is not None and standard_age<=limit
    provisional_col="provisional_low" if di_side=="CALL" else "provisional_high"
    provisional=bool(s.iloc[-1][provisional_col])
    active=bool(fast_active or standard_active)
    ages=[x for x in (fast_age if fast_active else None,
                      standard_age if standard_active else None) if x is not None]
    age=min(ages) if ages else None
    status=("FAST + STANDARD CONFIRMED" if fast_active and standard_active else
            "FAST CONFIRMED" if fast_active else
            "STANDARD CONFIRMED" if standard_active else
            "PROVISIONAL" if provisional else "NONE")
    return {"status":status,"trigger":active,
      "direction":di_side if active else "WAIT","age":age,
      "fast_age":fast_age,"standard_age":standard_age,
      "fast_trigger":bool(fast_active),"standard_trigger":bool(standard_active),
      "provisional":provisional,
      "standard":"CONFIRMED" if standard_active else "NONE",
      "fast_low":bool(s.iloc[-1].fast_low),"fast_high":bool(s.iloc[-1].fast_high),
      "provisional_low":bool(s.iloc[-1].provisional_low),
      "provisional_high":bool(s.iloc[-1].provisional_high),
      "max_age":limit,"period":int(period),
      "rule":"DI-aligned fast or standard confirmed fractal; provisional is heads-up only"}
