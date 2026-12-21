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
    if df is None or len(df)==0:
        return {"status":"NONE","trigger":False,"direction":"WAIT","age":None,"provisional":False,"standard":"NONE"}
    s=fractal_signals(df,period,min_depth,min_wick); n=len(s)
    fast_col="fast_low" if di_side=="CALL" else "fast_high" if di_side=="PUT" else None
    hits=np.flatnonzero(s[fast_col].to_numpy()) if fast_col else np.array([],dtype=int)
    last=int(hits[-1]) if len(hits) else None
    age=n-1-last if last is not None else None
    provisional_col="provisional_low" if di_side=="CALL" else "provisional_high" if di_side=="PUT" else None
    provisional=bool(s.iloc[-1][provisional_col]) if provisional_col else False
    standard_col="standard_low" if di_side=="CALL" else "standard_high" if di_side=="PUT" else None
    standard="CONFIRMED" if standard_col and bool(s.iloc[-1][standard_col]) else "NONE"
    active=last is not None and age<=max(0,int(max_age))
    return {"status":"CONFIRMED" if active else "PROVISIONAL" if provisional else "NONE",
      "trigger":bool(active),"direction":di_side if active else "WAIT","age":age,
      "provisional":provisional,"standard":standard,
      "fast_low":bool(s.iloc[-1].fast_low),"fast_high":bool(s.iloc[-1].fast_high),
      "provisional_low":bool(s.iloc[-1].provisional_low),"provisional_high":bool(s.iloc[-1].provisional_high),
      "max_age":int(max_age),"period":int(period),
      "rule":"DI-aligned confirmed fast fractal only; provisional is heads-up only"}
