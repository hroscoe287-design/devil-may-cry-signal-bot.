#!/usr/bin/env python3
"""Fixed-weight Momentum Persistence Score for DI-crossover + Fractal continuation."""
import argparse, sys
import numpy as np
import pandas as pd
from di_fractal_filter import _atr, build_events, dmi, label_events, load_csv, wilson

COMPONENTS=["efficiency","adx_rising","di_expansion","close_power","vol_expansion","room"]
WEIGHTS=dict(efficiency=20,adx_rising=20,di_expansion=20,close_power=15,vol_expansion=10,room=15)

def _rsi(close,n=14):
    d=close.diff(); up=d.clip(lower=0).ewm(alpha=1/n,adjust=False).mean()
    dn=(-d.clip(upper=0)).ewm(alpha=1/n,adjust=False).mean()
    return (100-100/(1+up/dn.replace(0,np.nan))).fillna(50)

def components(df,d,di_period=14,adx_smooth=7,ema_n=21):
    """Return six continuously normalized directional-strength readings (0..1)."""
    o,h,l,c=df["open"],df["high"],df["low"],df["close"]
    plus,minus,adx=dmi(df,di_period,adx_smooth)
    atr14=_atr(df,14).replace(0,np.nan)
    net=(c-c.shift(10))*d
    path=c.diff().abs().rolling(10,min_periods=5).sum().replace(0,np.nan)
    efficiency=(net/path).clip(0,1).div(0.35).clip(0,1)
    adx_change=adx-adx.shift(3)
    adx_rising=(adx_change/6.0).clip(0,1)*(1-(adx-35).clip(0,20)/20).clip(0,1)
    spread=(plus-minus)*d
    di_expansion=((spread-spread.shift(3))/3.0).clip(0,1)
    rng=(h-l).replace(0,np.nan)
    close_location=((2*c-h-l)/rng).clip(-1,1)*d
    close_power=((close_location.rolling(3,min_periods=1).mean()+1)/2).clip(0,1)
    vol_ratio=_atr(df,5)/_atr(df,20).replace(0,np.nan)
    vol_expansion=((vol_ratio-0.70)/0.80).clip(0,1)
    rs=_rsi(c)
    rsi_dir=rs if d>0 else 100-rs
    room_rsi=(1-(rsi_dir-55).abs()/45).clip(0,1)
    stretch=((c-c.ewm(span=ema_n,adjust=False).mean())/atr14*d).abs()
    room_ema=(1-stretch/3.0).clip(0,1)
    room=(room_rsi+room_ema)/2
    return pd.DataFrame(dict(efficiency=efficiency,adx_rising=adx_rising,
      di_expansion=di_expansion,close_power=close_power,
      vol_expansion=vol_expansion,room=room)).replace([np.inf,-np.inf],np.nan).fillna(0.0)

def mpi_for_events(df,ev,di_period=14,adx_smooth=7):
    comp={1:components(df,1,di_period,adx_smooth),-1:components(df,-1,di_period,adx_smooth)}
    rows=[comp[int(d)].loc[idx] for idx,d in zip(ev.index,ev["dir"].values)]
    cdf=pd.DataFrame(rows,index=ev.index); out=ev.copy()
    for k in COMPONENTS:out[k]=cdf[k].values
    out["mpi"]=sum(WEIGHTS[k]*out[k] for k in COMPONENTS); return out

def add_regime(lab,expiry,lookback=30,min_hist=10):
    pos=lab.index.values; y=lab["y"].values; rate=np.full(len(lab),np.nan)
    for k in range(len(lab)):
        prior=[j for j in range(max(0,k-lookback-expiry-5),k) if pos[j]+expiry<=pos[k]]
        prior=prior[-lookback:]
        if len(prior)>=min_hist:rate[k]=y[prior].mean()
    out=lab.copy(); out["regime"]=rate; return out

class MomentumPersistence:
    def __init__(self,expiry=2,di_period=14,adx_smooth=7,fractal_window=3,mpi_threshold=60.0,regime_min=.50,lookback=30):
        self.expiry,self.di_period,self.adx_smooth=expiry,di_period,adx_smooth
        self.fractal_window=fractal_window; self.mpi_threshold,self.regime_min,self.lookback=mpi_threshold,regime_min,lookback
    def _events(self,df):return build_events(df,self.di_period,self.fractal_window,adx_smooth=self.adx_smooth)
    def evaluate_latest(self,df):
        # Always provide a current diagnostic score once sufficient real candles
        # exist. The score uses the latest CLOSED candle and current DI leader.
        # A diagnostic score is not an eligible Dante vote until a fresh,
        # confirmed DI-crossover + fractal event exists on this candle.
        last=len(df)-1
        if len(df)==0:
            return {"trigger":False,"direction":None,"mpi":0.0,"regime_hit_rate":None,
                    "take":False,"components":{k:0.0 for k in COMPONENTS},
                    "status":"NO CLOSED CANDLES • MPI DISPLAYED AS 0.0 UNTIL REAL HISTORY ARRIVES"}
        plus,minus,_=dmi(df,self.di_period,self.adx_smooth)
        if pd.isna(plus.iloc[-1]) or pd.isna(minus.iloc[-1]):
            return {"trigger":False,"direction":None,"mpi":0.0,"regime_hit_rate":None,
                    "take":False,"components":{k:0.0 for k in COMPONENTS},
                    "status":"DI WARM-UP • PROVISIONAL SCORE 0"}
        direction=1 if float(plus.iloc[-1])>=float(minus.iloc[-1]) else -1
        current=components(df,direction,self.di_period,self.adx_smooth).iloc[-1]
        mpi=float(sum(WEIGHTS[k]*float(current[k]) for k in COMPONENTS))
        ev=self._events(df)
        fresh=bool(len(ev)>0 and int(ev.index[-1])==last and int(ev.iloc[-1]["dir"])==direction)
        resolved=label_events(df,ev,self.expiry) if len(ev) else ev
        regime=float(resolved["y"].iloc[-self.lookback:].mean()) if len(resolved)>=10 else float("nan")
        ok_regime=np.isnan(regime) or regime>=self.regime_min
        return {"trigger":fresh,"direction":"CALL" if direction>0 else "PUT",
          "mpi":round(max(0.0,min(100.0,mpi)),1),
          "regime_hit_rate":None if np.isnan(regime) else round(regime,3),
          "take":bool(fresh and mpi>=self.mpi_threshold and ok_regime),
          "components":{k:round(float(current[k]),2) for k in COMPONENTS},
          "status":"CONFIRMED SETUP • MPI VOTE ELIGIBLE" if fresh else "LIVE DI-DIRECTION TEST SCORE • SETUP NOT CONFIRMED"}
    def analyze(self,df,payout=.85,holdout=.4):
        ev=self._events(df); lab=label_events(df,ev,self.expiry)
        if len(lab)<60:sys.exit("Too few setup events. Use more candle history.")
        lab=add_regime(mpi_for_events(df,lab,self.di_period,self.adx_smooth),self.expiry,self.lookback)
        be=1/(1+payout); print(f"setup events: {len(lab)}   expiry={self.expiry} candles   breakeven={be:.2%}\n")
        def line(name,m):
            k=int(m.sum())
            if k==0:print(f"  {name:28s}  no trades");return
            w=int(lab["y"].values[m].sum());lo,hi=wilson(w,k);ev_=(w*payout-(k-w))/k
            flag="" if lo>be else "  <- CI includes breakeven/loss"
            print(f"  {name:28s}  n={k:5d}  win {w/k:6.2%}  CI {lo:5.1%}-{hi:5.1%}  EV/$1 {ev_:+.3f}{flag}")
        cut=int(len(lab)*(1-holdout))
        for title,sl in (("ALL EVENTS",slice(None)),(f"LAST {int(holdout*100)}% (holdout)",slice(cut,None))):
            print(f"== {title} ==");idx=np.zeros(len(lab),bool);idx[sl]=True;mp,rg=lab["mpi"].values,lab["regime"].values
            line("your setup, take all",idx)
            for lo_,hi_ in ((0,40),(40,50),(50,60),(60,70),(70,101)):line(f"MPI {lo_}-{min(hi_,100)}",idx&(mp>=lo_)&(mp<hi_))
            line("regime hit rate >= 50%",idx&(rg>=.5));line("regime hit rate < 50%",idx&(rg<.5))
            take=idx&(mp>=self.mpi_threshold)&(np.isnan(rg)|(rg>=self.regime_min))
            line(f"VERDICT TAKE (MPI>={self.mpi_threshold:.0f})",take);print()
        print("Thresholds are fixed, not fitted. If you tune them on this data, only trust the holdout block.")

def main():
    ap=argparse.ArgumentParser();ap.add_argument("mode",choices=["analyze","latest","demo"]);ap.add_argument("csv",nargs="?")
    ap.add_argument("--expiry",type=int,default=2);ap.add_argument("--payout",type=float,default=.85)
    ap.add_argument("--di-period",type=int,default=14);ap.add_argument("--adx-smooth",type=int,default=7)
    ap.add_argument("--fractal-window",type=int,default=3);ap.add_argument("--mpi-threshold",type=float,default=60)
    ap.add_argument("--regime-min",type=float,default=.5);a=ap.parse_args()
    m=MomentumPersistence(a.expiry,a.di_period,a.adx_smooth,a.fractal_window,a.mpi_threshold,a.regime_min)
    if a.mode=="demo":
        print("Use real broker candles for evaluation; synthetic data is not a trading test.");return
    if not a.csv:sys.exit("csv path required")
    df=load_csv(a.csv)
    if a.mode=="analyze":m.analyze(df,a.payout)
    else:print(m.evaluate_latest(df))

if __name__=="__main__":main()
