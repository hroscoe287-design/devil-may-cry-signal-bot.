"""Causal continuation research. DI chooses direction; this module only scores continuation."""
import math
import numpy as np
import pandas as pd

def _wilder(s, n):
    return s.ewm(alpha=1.0/max(1,int(n)), adjust=False, min_periods=max(1,int(n))).mean()

def di_adx(df, period=14):
    h,l,c=(df[k].astype(float) for k in ("high","low","close"))
    up,down=h.diff(),-l.diff()
    pdm=pd.Series(np.where((up>down)&(up>0),up,0.0),index=df.index)
    mdm=pd.Series(np.where((down>up)&(down>0),down,0.0),index=df.index)
    pc=c.shift()
    tr=pd.concat([h-l,(h-pc).abs(),(l-pc).abs()],axis=1).max(axis=1)
    atr=_wilder(tr,period).replace(0,np.nan)
    pdi=100*_wilder(pdm,period)/atr
    mdi=100*_wilder(mdm,period)/atr
    dx=100*(pdi-mdi).abs()/(pdi+mdi).replace(0,np.nan)
    return pdi,mdi,_wilder(dx,period)

def efficiency_ratio(close, period=10):
    net=close.diff(period).abs()
    path=close.diff().abs().rolling(period,min_periods=period).sum()
    return (net/path.replace(0,np.nan)).clip(0,1)

def variance_ratio(close, period=10):
    one=close.diff().rolling(period,min_periods=period).var()
    multi=close.diff(period).rolling(period,min_periods=period).var()/max(1,period)
    return (multi/one.replace(0,np.nan)).replace([np.inf,-np.inf],np.nan)

def run_length(values):
    sign=np.sign(values.fillna(0.0))
    groups=sign.ne(sign.shift()).cumsum()
    return sign.groupby(groups).cumcount().add(1).where(sign.ne(0),0)

def build_features(df, di_period=14):
    required={"open","high","low","close"}
    if not required.issubset(df.columns): raise ValueError("OHLC columns required")
    o,h,l,c=(df[k].astype(float) for k in ("open","high","low","close"))
    # Directional movement is derived from +DI / -DI only. The ADX main
    # line is deliberately excluded from continuation scoring and decisions.
    pdi,mdi,_adx_unused=di_adx(df,di_period)
    gap=pdi-mdi
    prev=c.shift()
    tr=pd.concat([h-l,(h-prev).abs(),(l-prev).abs()],axis=1).max(axis=1)
    atr=_wilder(tr,di_period)
    prior_hi=h.shift(1).rolling(20,min_periods=5).max()
    prior_lo=l.shift(1).rolling(20,min_periods=5).min()
    return pd.DataFrame({
      "plus_di":pdi,"minus_di":mdi,"di_gap":gap,"di_gap_slope":gap.diff(),
      "di_leader_slope":pd.Series(np.where(gap>=0,pdi.diff(),-mdi.diff()),index=df.index),
      "efficiency_ratio":efficiency_ratio(c),
      "variance_ratio":variance_ratio(c),"di_run_length":run_length(gap),
      "atr":atr,"atr_expansion":atr/atr.rolling(20,min_periods=5).mean().replace(0,np.nan),
      "body_pressure":((c-o)/atr.replace(0,np.nan)).clip(-3,3),
      "room_call_atr":(prior_hi-c)/atr.replace(0,np.nan),
      "room_put_atr":(c-prior_lo)/atr.replace(0,np.nan)
    }).replace([np.inf,-np.inf],np.nan)

def _clip(x):
    try: return max(0.0,min(1.0,float(x)))
    except (TypeError,ValueError): return 0.0

def continuation_score(features, direction):
    if direction not in ("CALL","PUT") or features is None or len(features)==0:
        return {"score":None,"label":"UNAVAILABLE","is_probability":False,"components":{}}
    r=features.iloc[-1] if isinstance(features,pd.DataFrame) else features
    def n(k,d=0.0):
        try:
            x=float(r.get(k))
            return x if math.isfinite(x) else d
        except (TypeError,ValueError,AttributeError): return d
    sign=1 if direction=="CALL" else -1
    # Research score is independent of DI separation/leadership. DI selects
    # the side; these candle-derived features test whether price action,
    # efficiency, volatility and available runway support follow-through.
    parts={
      "trend_efficiency":20*_clip(n("efficiency_ratio")),
      "directional_body_pressure":20*_clip(sign*n("body_pressure")/1.5),
      "movement_expansion":15*_clip((n("atr_expansion",1)-.8)/.7),
      "runway":15*_clip(n("room_call_atr" if direction=="CALL" else "room_put_atr")/2),
      "variance_behavior":15*_clip((n("variance_ratio")-.5)/1.5),
      "di_independent_price_structure":15*_clip(sign*n("body_pressure")/1.5) *
          _clip(n("efficiency_ratio"))
    }
    return {"score":round(sum(parts.values()),1),"label":"UNCALIBRATED",
            "is_probability":False,"direction":direction,
            "components":{k:round(v,2) for k,v in parts.items()}}

def label_outcomes(df, events, horizons=(1,2,3,5,8), entry_delay=1):
    records=events.to_dict("records") if isinstance(events,pd.DataFrame) else list(events)
    out=[]
    for e in records:
        idx=int(e.get("index",e.get("candle_index",-1)))
        side=str(e.get("direction",e.get("side","WAIT"))).upper()
        entry_idx=idx+1+max(0,int(entry_delay))
        if side not in ("CALL","PUT") or entry_idx>=len(df): continue
        entry=float(df.iloc[entry_idx]["open"])
        for horizon in horizons:
            exit_idx=entry_idx+int(horizon)-1
            if exit_idx>=len(df): continue
            exit_price=float(df.iloc[exit_idx]["close"])
            out.append({"index":idx,"entry_index":entry_idx,"direction":side,
              "horizon":int(horizon),"entry_price":entry,"exit_price":exit_price,
              "outcome":int(exit_price>entry if side=="CALL" else exit_price<entry)})
    return pd.DataFrame(out)

def wilson(successes,total,z=1.959963984540054):
    if total<=0: return None,None
    p=successes/total; den=1+z*z/total
    center=(p+z*z/(2*total))/den
    margin=z*math.sqrt(p*(1-p)/total+z*z/(4*total*total))/den
    return max(0,center-margin),min(1,center+margin)

def validate(scores,outcomes,test_frac=.20,min_test=30):
    n=min(len(scores),len(outcomes))
    if not n: return {"status":"NO DATA","samples":0}
    cut=int(n*(1-test_frac))
    s=np.asarray(scores,dtype=float)[cut:n]; y=np.asarray(outcomes,dtype=int)[cut:n]
    ok=np.isfinite(s); s,y=s[ok],y[ok]
    if len(s)<min_test:
        return {"status":"LOW SAMPLE","samples":int(len(s)),"required":min_test}
    chosen=s>=60; count=int(chosen.sum()); wins=int(y[chosen].sum()) if count else 0
    lo,hi=wilson(wins,count)
    return {"status":"UNVALIDATED RESEARCH SUMMARY","samples":count,"wins":wins,
      "accuracy":wins/count if count else None,"wilson_95":[lo,hi] if lo is not None else None,
      "final_holdout_fraction":test_frac}

def expected_duration(durations,minimum_samples=30):
    vals=np.asarray([float(x) for x in durations if x is not None and np.isfinite(float(x))])
    if len(vals)<minimum_samples:
        return {"status":"DURATION UNKNOWN","samples":len(vals),"minimum_samples":minimum_samples,
                "median":None,"p25":None,"p75":None}
    return {"status":"EMPIRICAL","samples":len(vals),"median":float(np.median(vals)),
      "p25":float(np.percentile(vals,25)),"p75":float(np.percentile(vals,75))}

def gate(score,threshold=60,validated=False):
    if not validated or score is None:
        return {"allowed":False,"status":"UNCALIBRATED","reason":"Threshold not validated"}
    passed=float(score)>=float(threshold)
    return {"allowed":passed,"status":"PASS" if passed else "VETO"}
