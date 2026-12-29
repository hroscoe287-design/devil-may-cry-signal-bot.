#!/usr/bin/env python3
"""DI-Crossover + Fractal Continuation Filter. No look-ahead: a pivot is known two candles later."""
import argparse, json, math, sys
import numpy as np
import pandas as pd

# ADX main-line and slope are intentionally excluded from the learned model.
FEATURES = ["spread", "spread_slope", "willr_mom", "power_mom", "body", "dist_ema", "atr_pct", "since_cross", "frac_dist"]

def _wilder(s, n): return s.ewm(alpha=1 / n, adjust=False).mean()

def _atr(df, n):
    pc = df["close"].shift()
    tr = pd.concat([df["high"]-df["low"], (df["high"]-pc).abs(), (df["low"]-pc).abs()], axis=1).max(axis=1)
    return _wilder(tr, n)

def dmi(df, n, adx_smooth=None):
    adx_smooth = adx_smooth or n
    up, dn = df["high"].diff(), -df["low"].diff()
    plus_dm = pd.Series(np.where((up>dn)&(up>0),up,0.0),index=df.index)
    minus_dm = pd.Series(np.where((dn>up)&(dn>0),dn,0.0),index=df.index)
    a = _atr(df,n).replace(0,np.nan)
    plus, minus = 100*_wilder(plus_dm,n)/a, 100*_wilder(minus_dm,n)/a
    dx = 100*(plus-minus).abs()/(plus+minus).replace(0,np.nan)
    return plus.fillna(0), minus.fillna(0), _wilder(dx.fillna(0),adx_smooth)

def wilson(wins,n,z=1.96):
    if n==0:return 0.0,0.0
    p=wins/n; den=1+z*z/n; c=(p+z*z/(2*n))/den
    h=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return c-h,c+h

def build_events(df,di_period=14,fractal_window=3,ema_n=21,willr_n=9,power_n=11,adx_smooth=7):
    o,h,l,c=df["open"],df["high"],df["low"],df["close"]
    plus,minus,_=dmi(df,di_period,adx_smooth); atr=_atr(df,14).replace(0,np.nan)
    cross_up=(plus>minus)&(plus.shift()<=minus.shift())
    cross_dn=(minus>plus)&(minus.shift()<=plus.shift())
    low_piv=(l.shift(2)<l.shift(3))&(l.shift(2)<l.shift(4))&(l.shift(2)<l.shift(1))&(l.shift(2)<l)
    high_piv=(h.shift(2)>h.shift(3))&(h.shift(2)>h.shift(4))&(h.shift(2)>h.shift(1))&(h.shift(2)>h)
    low_price=l.shift(2).where(low_piv).ffill(); high_price=h.shift(2).where(high_piv).ffill()
    w=fractal_window+1; rec=lambda s:s.astype(int).rolling(w,min_periods=1).max()>0
    up_state=rec(cross_up)&rec(low_piv)&(plus>minus)
    dn_state=rec(cross_dn)&rec(high_piv)&(minus>plus)
    up_trig=up_state&~up_state.shift(fill_value=False)&~dn_state
    dn_trig=dn_state&~dn_state.shift(fill_value=False)&~up_state
    hh,ll=h.rolling(willr_n).max(),l.rolling(willr_n).min()
    willr=-100*(hh-c)/(hh-ll).replace(0,np.nan)
    ema_p=c.ewm(span=power_n,adjust=False).mean(); bulls,bears=h-ema_p,l-ema_p
    ema_t=c.ewm(span=ema_n,adjust=False).mean()
    atr_pct=atr.rolling(200,min_periods=20).rank(pct=True)
    def bars_since(flag):
        idx=pd.Series(np.where(flag,np.arange(len(flag)),np.nan),index=flag.index).ffill()
        return (pd.Series(np.arange(len(flag)),index=flag.index)-idx).clip(upper=fractal_window)
    sc_up,sc_dn=bars_since(cross_up),bars_since(cross_dn); rows=[]
    for direction,trig in ((1,up_trig),(-1,dn_trig)):
        d=direction; spread=(plus-minus)*d
        f=pd.DataFrame({"dir":d,"spread":spread,"spread_slope":spread-spread.shift(3),
          "willr_mom":((willr+50)/50)*d,"power_mom":(bulls/atr) if d>0 else (-bears/atr),
          "body":(c-o)/atr*d,"dist_ema":(c-ema_t)/atr*d,"atr_pct":atr_pct,
          "since_cross":sc_up if d>0 else sc_dn,
          "frac_dist":((c-low_price).abs() if d>0 else (high_price-c).abs())/atr})
        rows.append(f[trig].dropna())
    return pd.concat(rows).sort_index()

def label_events(df,ev,expiry):
    c=df["close"].values; pos=ev.index.values; ok=pos+expiry<len(c)
    # Materialize a real copy before assigning labels; avoids pandas chained-
    # assignment warnings on every live refresh and keeps the label frame safe.
    out=ev.loc[ok].copy(); pos=pos[ok]; diff=(c[pos+expiry]-c[pos])*out["dir"].values
    out.loc[:, "y"]=(diff>0).astype(int); out.loc[:, "tie"]=diff==0
    return out[~out["tie"]].drop(columns="tie")

class DIFractalFilter:
    def __init__(self,di_period=14,fractal_window=3,expiry=2,payout=.85,threshold=.58,l2=.05,adx_smooth=7):
        self.di_period,self.fractal_window=di_period,fractal_window; self.adx_smooth=adx_smooth
        self.expiry,self.payout,self.threshold,self.l2=expiry,payout,threshold,l2
        self.w=self.mu=self.sd=None; self.meta={}
    def _train(self,X,y,iters=3000,lr=.1):
        self.mu,self.sd=X.mean(0),X.std(0)+1e-9; Z=np.c_[np.ones(len(X)),(X-self.mu)/self.sd]
        w=np.zeros(Z.shape[1]); reg=np.r_[0,np.full(Z.shape[1]-1,self.l2)]
        for _ in range(iters):
            p=1/(1+np.exp(-np.clip(Z@w,-30,30))); w-=lr*(Z.T@(p-y)/len(y)+reg*w)
        self.w=w
    def _proba(self,X):
        Z=np.c_[np.ones(len(X)),(X-self.mu)/self.sd]
        return 1/(1+np.exp(-np.clip(Z@self.w,-30,30)))
    def fit(self,df,train_frac=.6,min_events=300,verbose=True):
        ev=label_events(df,build_events(df,self.di_period,self.fractal_window,adx_smooth=self.adx_smooth),self.expiry)
        n=len(ev); be=1/(1+self.payout)
        if verbose: print(f"setup events found: {n}   breakeven win rate: {be:.2%}")
        if n<60: sys.exit("Too few setup events to learn anything. Use more candle history.")
        if n<min_events and verbose: print(f"WARNING: only {n} events (< {min_events}). Results will be statistical noise; get more history.")
        cut=int(n*train_frac); tr,te=ev.iloc[:cut],ev.iloc[cut:]; self._train(tr[FEATURES].values,tr["y"].values)
        base_te=te["y"].mean()
        if verbose:
            lo,hi=wilson(te["y"].sum(),len(te)); print(f"\nOUT-OF-SAMPLE ({len(te)} events, never seen in training)")
            print(f"  your setup alone (take every crossover): win {base_te:.2%}  95% CI {lo:.1%}-{hi:.1%}")
            p=self._proba(te[FEATURES].values)
            for thr in (.50,.55,.58,.60,.65):
                m=p>=thr; k=int(m.sum())
                if not k: print(f"  filter p>={thr:.2f}: no trades"); continue
                wins=int(te["y"].values[m].sum()); lo,hi=wilson(wins,k); ev_=(wins*self.payout-(k-wins))/k
                flag="" if lo>be else "   <- CI includes breakeven/loss"
                print(f"  filter p>={thr:.2f}: {k:4d} trades  win {wins/k:.2%}  CI {lo:.1%}-{hi:.1%}  EV/$1 {ev_:+.3f}{flag}")
            for k_,v_ in sorted(dict(zip(FEATURES,self.w[1:].round(3))).items(),key=lambda kv:-abs(kv[1])):
                print(f"  {k_:13s} {v_:+.3f}")
        self._train(ev[FEATURES].values,ev["y"].values); self.meta={"events":n,"oos_base_win":float(base_te)}; return self
    def evaluate_latest(self,df):
        ev=build_events(df,self.di_period,self.fractal_window,adx_smooth=self.adx_smooth); last=len(df)-1
        if len(ev)==0 or ev.index[-1]!=last:
            return {"trigger":False,"direction":None,"p_continue":None,"take":False,
                    "trained":bool(self.w is not None),"status":"NO FRESH CONFIRMED DI + FRACTAL EVENT"}
        if self.w is None or self.mu is None or self.sd is None or len(self.w) != len(FEATURES) + 1:
            return {"trigger":False,"direction":None,"p_continue":None,"take":False,
                    "trained":False,"status":"MODEL REQUIRES RETRAINING • ADX FEATURES REMOVED"}
        row=ev.iloc[-1]; p=float(self._proba(row[FEATURES].values.astype(float)[None,:])[0])
        return {"trigger":True,"direction":"CALL" if row["dir"]>0 else "PUT","p_continue":round(p,4),
                "take":p>=self.threshold,"trained":True,"status":"TRAINED • ADX-FREE FEATURE MODEL"}
    def save(self,path):
        json.dump({"di_period":self.di_period,"adx_smooth":self.adx_smooth,"fractal_window":self.fractal_window,"expiry":self.expiry,
          "payout":self.payout,"threshold":self.threshold,"l2":self.l2,"features":FEATURES,
          "model_version":2,"w":self.w.tolist(),
          "mu":self.mu.tolist(),"sd":self.sd.tolist(),"meta":self.meta},open(path,"w"),indent=2)
    @classmethod
    def load(cls,path):
        j=json.load(open(path)); m=cls(j["di_period"],j["fractal_window"],j["expiry"],j["payout"],j["threshold"],j["l2"],j.get("adx_smooth",7))
        # Legacy weights include ADX features; never apply them to the new feature vector.
        if j.get("features") != FEATURES or len(j.get("w", [])) != len(FEATURES) + 1:
            m.w=m.mu=m.sd=None
            m.meta={"status":"MODEL REQUIRES RETRAINING • ADX FEATURES REMOVED",
                    "legacy_features":j.get("features",[])}
            return m
        m.w,m.mu,m.sd,m.meta=np.array(j["w"]),np.array(j["mu"]),np.array(j["sd"]),j.get("meta",{}); return m

def load_csv(path):
    df=pd.read_csv(path); df.columns=[x.lower() for x in df.columns]
    if not {"open","high","low","close"}.issubset(df.columns):sys.exit("CSV needs open,high,low,close columns")
    return df.reset_index(drop=True)

def synthetic(n=80000,seed=3):
    rng=np.random.default_rng(seed); close=1.10*np.exp(np.cumsum(rng.normal(0,.0004,n)))
    op=np.r_[close[0],close[:-1]]; sp=np.abs(rng.normal(0,.0003,n))
    return pd.DataFrame(dict(open=op,high=np.maximum(op,close)+sp,low=np.minimum(op,close)-sp,close=close))

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("mode",choices=["fit","latest","demo"]); ap.add_argument("csv",nargs="?")
    ap.add_argument("--expiry",type=int,default=2); ap.add_argument("--payout",type=float,default=.85)
    ap.add_argument("--di-period",type=int,default=14); ap.add_argument("--adx-smooth",type=int,default=7)
    ap.add_argument("--fractal-window",type=int,default=3); ap.add_argument("--threshold",type=float,default=.58)
    ap.add_argument("--model",default="di_filter_model.json"); a=ap.parse_args()
    if a.mode=="demo":
        print("DEMO on synthetic random-walk data (no real continuation edge exists here):")
        DIFractalFilter(a.di_period,a.fractal_window,a.expiry,a.payout,a.threshold,adx_smooth=a.adx_smooth).fit(synthetic()); return
    if not a.csv:sys.exit("csv path required")
    df=load_csv(a.csv)
    if a.mode=="fit":
        m=DIFractalFilter(a.di_period,a.fractal_window,a.expiry,a.payout,a.threshold,adx_smooth=a.adx_smooth).fit(df); m.save(a.model); print(f"\nsaved {a.model}")
    else: print(DIFractalFilter.load(a.model).evaluate_latest(df))

if __name__=="__main__":main()
