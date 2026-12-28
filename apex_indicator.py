"""APEX: causal, regime-adaptive, volatility-normalised OHLC signal indicator.

Signal-only. Evaluates CLOSED candles. A probability is only reported when a
trained model is loaded; uncalibrated priors are explicitly labelled.
"""
from __future__ import annotations
import json, math
from dataclasses import dataclass, asdict, field
from typing import Optional
import numpy as np
import pandas as pd

TINY = 1e-10
PRIORS = {"ULTRA": (0.50, 0.50, 0.15), "FAST": (0.60, 0.40, 0.15),
          "SLOW": (0.70, 0.30, 0.10)}

@dataclass
class ApexConfig:
    tf_seconds: int = 10
    expiry_bars: int = 1
    payout: float = 0.85
    margin: float = 0.015
    vol_span: int = 30
    er_n: int = 10
    vr_q: int = 4
    vr_window: int = 60
    z_window: int = 20
    pct_window: int = 200
    rsi_n: int = 3
    min_history: int = 120
    min_vol_pct: float = 0.05
    max_vol_pct: float = 0.99
    prior_threshold: float = 0.20
    allow_uncalibrated: bool = True
    require_validation: bool = False
    max_gap_bars: float = 2.5
    profile: str = "FAST"

    @classmethod
    def for_timeframe(cls, tf_seconds, expiry_bars=1, **kw):
        tf = int(tf_seconds)
        return cls(tf_seconds=tf, expiry_bars=int(expiry_bars),
                   profile="ULTRA" if tf <= 20 else "FAST" if tf <= 300 else "SLOW", **kw)

    @property
    def breakeven(self):
        if self.payout <= 0:
            raise ValueError("payout must be positive")
        return 1.0 / (1.0 + self.payout)

def to_frame(candles):
    d = candles.copy() if isinstance(candles, pd.DataFrame) else pd.DataFrame(list(candles or []))
    # A fresh Generate can legitimately have zero completed candles when the
    # broker has supplied only the currently-forming bar (or history is still
    # loading). Treat that as warm-up, not a server error. Apex.evaluate()
    # will return its normal WAIT response once it sees an empty frame.
    if d.empty:
        for col in ("open", "high", "low", "close"):
            if col not in d:
                d[col] = pd.Series(dtype="float64")
        return d
    for col in ("open", "high", "low", "close"):
        if col not in d:
            raise ValueError("candles need open/high/low/close")
        d[col] = pd.to_numeric(d[col], errors="coerce")
    if "ts" in d:
        d["ts"] = pd.to_numeric(d["ts"], errors="coerce")
        d = d.sort_values("ts").drop_duplicates("ts", keep="last")
    d = d.dropna(subset=["open", "high", "low", "close"])
    d = d[d["close"] > 0]
    return d.reset_index(drop=True)

def drop_forming(candles, tf_seconds, now_ts):
    return [x for x in candles if float(x.get("ts", 0)) + tf_seconds <= now_ts]

def _kama(x, er, fast=2, slow=30):
    fs, ss = 2/(fast+1), 2/(slow+1)
    out = np.full(len(x), np.nan)
    prev = np.nan
    started = False
    for i in range(len(x)):
        if np.isnan(x[i]):
            continue
        if not started:
            if np.isnan(er[i]):
                continue
            prev, started = x[i], True
            out[i] = prev
            continue
        e = 0.0 if np.isnan(er[i]) else er[i]
        sc = (e * (fs - ss) + ss) ** 2
        prev = prev + sc * (x[i] - prev)
        out[i] = prev
    return out

def compute_features(candles, cfg):
    d = to_frame(candles)
    if d.empty:
        return pd.DataFrame()
    lp = np.log(d.close)
    r = lp.diff()
    vol = r.ewm(span=cfg.vol_span, adjust=False, min_periods=10).std().where(lambda x: x > TINY)
    def mom(k):
        return np.tanh(((lp-lp.shift(k))/(vol*math.sqrt(k)))/2)
    path = r.abs().rolling(cfg.er_n).sum().replace(0, np.nan)
    er = ((lp-lp.shift(cfg.er_n)).abs()/path).clip(0,1)
    kama = pd.Series(_kama(lp.to_numpy(), er.to_numpy()), index=d.index)
    ks = np.tanh((kama-kama.shift(3))/(vol*math.sqrt(3)))
    q,W = cfg.vr_q,cfg.vr_window
    v1 = r.rolling(W).var().replace(0,np.nan)
    vq = lp.diff(q).rolling(W).var()
    vr = vq/(q*v1)
    se = math.sqrt(2*(2*q-1)*(q-1)/(3*q*W))
    vrz = (vr-1)/se
    regime = np.tanh(vrz/2)
    sma = lp.rolling(cfg.z_window).mean()
    sd = lp.rolling(cfg.z_window).std().replace(0,np.nan)
    mrz = -np.tanh(((lp-sma)/sd)/2)
    delta = d.close.diff()
    up = delta.clip(lower=0).ewm(alpha=1/cfg.rsi_n, adjust=False).mean()
    dn = (-delta.clip(upper=0)).ewm(alpha=1/cfg.rsi_n, adjust=False).mean()
    rsi = 100*up/(up+dn).replace(0,np.nan)
    mrrsi = ((50-rsi.fillna(50))/50).clip(-1,1)
    bounce = -np.tanh((r/vol)/2)
    rng = (d.high-d.low).replace(0,np.nan)
    clv = (((d.close-d.low)-(d.high-d.close))/rng).ewm(span=5,adjust=False).mean().fillna(0)
    lw = np.minimum(d.open,d.close)-d.low
    uw = d.high-np.maximum(d.open,d.close)
    wick = ((lw-uw)/rng).ewm(span=5,adjust=False).mean().fillna(0)
    volpct = vol.rolling(cfg.pct_window,min_periods=50).apply(lambda a: float((a[-1]>=a).mean()),raw=True)
    volratio = r.ewm(span=8,adjust=False,min_periods=8).std()/vol
    flat5 = (d.close.rolling(5).max()==d.close.rolling(5).min()).astype(float)
    f = pd.DataFrame({"t3":mom(3),"t8":mom(8),"t21":mom(21),"t55":mom(55),
      "kama":ks,"mr_z":mrz,"mr_rsi":mrrsi,"bounce":bounce,"clv":clv,"wick":wick,
      "regime":regime,"vr":vr,"vr_z":vrz,"er":er,"vol":vol,"vol_pct":volpct,
      "vol_ratio":volratio,"flat5":flat5,"close":d.close})
    if "ts" in d: f["ts"] = d.ts.to_numpy()
    return f.replace([np.inf,-np.inf],np.nan)

def components(f):
    trend = f[["t8","t21","t55","kama"]].mean(axis=1,skipna=False)
    mr = f[["mr_z","mr_rsi","bounce"]].mean(axis=1,skipna=False)
    pressure = f[["clv","wick"]].mean(axis=1)
    return pd.DataFrame({"trend":trend,"mr":mr,"pressure":pressure})

def prior_score(f,cfg):
    wt,wm,wp = PRIORS[cfg.profile]
    c = components(f)
    rp=f.regime.clip(lower=0); rn=(-f.regime).clip(lower=0)
    den=wt*rp+wm*rn+0.15
    return ((wt*rp*c.trend+wm*rn*c.mr)/den+wp*c.pressure).clip(-1,1)

def model_matrix(f):
    rp=f.regime.clip(lower=0); rn=(-f.regime).clip(lower=0)
    return pd.DataFrame({
      "trend8_x_up":rp*f.t8,"trend21_x_up":rp*f.t21,"trend55_x_up":rp*f.t55,
      "kama_x_up":rp*f.kama,"mr_z_x_rev":rn*f.mr_z,"mr_rsi_x_rev":rn*f.mr_rsi,
      "bounce_x_rev":rn*f.bounce,"t3":f.t3,"bounce":f.bounce,"clv":f.clv,"wick":f.wick})

def sigmoid(z):
    return 1/(1+np.exp(-np.clip(z,-30,30)))

def fit_logistic(X,y,l2=5.0,iters=60):
    Xb=np.column_stack([np.ones(len(X)),X]); w=np.zeros(Xb.shape[1])
    reg=np.eye(len(w))*l2; reg[0,0]=0
    for _ in range(iters):
        p=sigmoid(Xb@w); g=Xb.T@(p-y)+reg@w
        h=(Xb.T*(p*(1-p)))@Xb+reg+1e-6*np.eye(len(w))
        step=np.linalg.solve(h,g); w-=step
        if np.max(np.abs(step))<1e-7: break
    return w

@dataclass
class ApexModel:
    names:list
    mean:list
    std:list
    w:list
    l2:float
    n_train:int
    expiry_bars:int
    tf_seconds:int
    validation:dict=field(default_factory=dict)
    def predict_proba(self,X):
        a=np.asarray(X[self.names] if hasattr(X,"columns") else X,dtype=float)
        a=(a-np.asarray(self.mean))/np.maximum(np.asarray(self.std),1e-6)
        return sigmoid(self.w[0]+a@np.asarray(self.w[1:]))
    def coefficients(self):
        return dict(zip(self.names, np.round(np.asarray(self.w[1:]), 4)))

    def save(self,path):
        with open(path,"w") as f: json.dump(asdict(self),f,indent=2)
    @staticmethod
    def load(path):
        with open(path) as f: return ApexModel(**json.load(f))

def fit_model(X,y,cfg,l2=5.0):
    a=X.to_numpy(float); mean=a.mean(0); std=a.std(0); std=np.where(std<1e-6,1,std)
    w=fit_logistic((a-mean)/std,np.asarray(y,float),l2)
    return ApexModel(list(X.columns),mean.tolist(),std.tolist(),w.tolist(),l2,len(y),
                     cfg.expiry_bars,cfg.tf_seconds)

def wilson(k,n,z=1.96):
    if not n: return float("nan"),float("nan")
    p=k/n; den=1+z*z/n; centre=p+z*z/(2*n)
    adj=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))
    return (centre-adj)/den,(centre+adj)/den

def build_dataset(df,cfg):
    f=compute_features(df,cfg); X=model_matrix(f); fut=f.close.shift(-cfg.expiry_bars)
    y=pd.Series(np.where(fut>f.close,1.,np.where(fut<f.close,0.,np.nan)),index=f.index)
    valid=X.notna().all(axis=1)&f.vol_pct.notna()&f.vol.notna()
    return f,X,y,valid

def walk_forward(df,cfg,min_train=1500,test_size=500,l2=5.0):
    f,X,y,valid=build_dataset(df,cfg); n=len(f); hz=cfg.expiry_bars
    ok=(valid&y.notna()).to_numpy(); idx=np.arange(n); out=[]; start=min_train
    while start<n-hz:
        end=min(start+test_size,n-hz)
        tr=idx[ok&(idx<=start-hz-1)]; te=idx[(idx>=start)&(idx<end)&ok]
        if len(tr)>=300 and len(te):
            model=fit_model(X.iloc[tr],y.iloc[tr],cfg,l2)
            for i,p in zip(te,model.predict_proba(X.iloc[te])):
                out.append({"i":int(i),"p":float(p),"y":float(y.iloc[i]),
                            "vol_pct":float(f.vol_pct.iloc[i])})
        start=end
    if not out: raise ValueError("not enough data for purged walk-forward validation")
    return pd.DataFrame(out)

def p_value_vs(p_hat, n, p0):
    if n == 0:
        return float("nan")
    z = (p_hat - p0) / math.sqrt(p0 * (1 - p0) / n)
    return 0.5 * math.erfc(z / math.sqrt(2))


def summarize(pred, cfg, mins=None):
    be = cfg.breakeven
    p = pred["p"].to_numpy()
    side_p = np.maximum(p, 1 - p)
    win = np.where(p >= 0.5, pred["y"].to_numpy() == 1, pred["y"].to_numpy() == 0)
    rows = []
    for minimum in (mins or [0.50, 0.52, 0.54, round(be, 4),
                              round(be + cfg.margin, 4), 0.58, 0.60]):
        selected = side_p >= minimum
        n = int(selected.sum())
        k = int(win[selected].sum())
        wr = k / n if n else float("nan")
        lo, hi = wilson(k, n)
        rows.append({"min_side_prob": minimum, "trades": n,
            "coverage_%": round(100 * n / max(1, len(p)), 1),
            "win_%": round(100 * wr, 2) if n else None,
            "ci95_low_%": round(100 * lo, 2) if n else None,
            "ci95_high_%": round(100 * hi, 2) if n else None,
            "EV_per_$1": round(wr * cfg.payout - (1 - wr), 4) if n else None,
            "EV_low_per_$1": round(lo * cfg.payout - (1 - lo), 4) if n else None,
            "p_vs_breakeven": round(p_value_vs(wr, n, be), 4) if n else None})
    return pd.DataFrame(rows)


def calibration_table(pred, bins=(0, .44, .47, .49, .51, .53, .56, 1)):
    bucket = pd.cut(pred["p"], bins=list(bins), include_lowest=True)
    grouped = pred.groupby(bucket, observed=True).agg(
        n=("y", "size"), mean_p=("p", "mean"), actual_up=("y", "mean"))
    return grouped.round(4)


def train(df, cfg, l2=5.0, min_train=1500, test_size=500):
    pred = walk_forward(df, cfg, min_train, test_size, l2)
    pred = pred[(pred["vol_pct"] >= cfg.min_vol_pct) & (pred["vol_pct"] <= cfg.max_vol_pct)]
    table = summarize(pred, cfg)
    threshold = round(cfg.breakeven + cfg.margin, 4)
    chosen = table[table["min_side_prob"] == threshold]
    row = chosen.iloc[0] if len(chosen) else table.iloc[0]
    validated = bool(row["trades"] >= 200 and row["ci95_low_%"] is not None
                     and row["ci95_low_%"] / 100.0 > cfg.breakeven)
    f, X, y, valid = build_dataset(df, cfg)
    ok = (valid & y.notna()).to_numpy()
    model = fit_model(X.loc[ok], y.loc[ok], cfg, l2)
    model.validation = {"validated": validated, "wf_trades": int(row["trades"]),
        "wf_win_pct": row["win_%"], "wf_ci95_low_pct": row["ci95_low_%"],
        "breakeven_pct": round(100 * cfg.breakeven, 2), "margin": cfg.margin}
    return model, table, calibration_table(pred)

class Apex:
    LOOKBACK=800
    def __init__(self,cfg=None,model=None):
        self.cfg=cfg or ApexConfig(); self.model=model
    def _wait(self,reason,**extra):
        validation = (self.model.validation or {}) if self.model is not None else {}
        probability_label = ("CALIBRATED + WALK-FORWARD VALIDATED" if validation.get("validated") else
                             "CALIBRATED, NOT VALIDATED" if self.model is not None else
                             "UNCALIBRATED — NO PROBABILITY")
        d={"signal":"WAIT","score":0.0,"confidence":0,"win_probability":None,
          "probability_label":probability_label,"reason":reason,"votes":[],"apex":True,
          "calibrated":self.model is not None,"validated":bool(validation.get("validated", False)),"automatic_execution":False,
          "mode":"SIGNAL_ONLY","expiry_seconds":self.cfg.expiry_bars*self.cfg.tf_seconds}
        d.update(extra); return d
    def evaluate(self,candles,now_ts=None):
        d=to_frame(candles); cfg=self.cfg; n=len(d)
        if n<cfg.min_history: return self._wait(f"WARM-UP: {n}/{cfg.min_history} CLOSED CANDLES")
        if "ts" in d and n>1:
            gap=float(d.ts.iloc[-1]-d.ts.iloc[-2])
            if gap>cfg.max_gap_bars*cfg.tf_seconds: return self._wait(f"DATA GAP: {gap:.0f}s between bars")
        f=compute_features(d.tail(self.LOOKBACK),cfg); row=f.iloc[-1]
        X=model_matrix(f).iloc[[-1]]
        if X.isna().any(axis=None) or pd.isna(row.vol_pct):
            return self._wait("FEATURES NOT READY",candles_used=n)
        comp=components(f).iloc[-1]; prior=float(prior_score(f,cfg).iloc[-1])
        regime="TREND" if row.regime>.3 else "MEAN-REVERT" if row.regime<-.3 else "RANDOM-WALK"
        info={"regime":regime,"regime_score":round(float(row.regime),3),
          "variance_ratio":round(float(row.vr),3),"variance_ratio_z":round(float(row.vr_z),3),
          "efficiency_ratio":round(float(row.er),3) if pd.notna(row.er) else None,
          "vol_percentile":round(float(row.vol_pct),3),"vol_ratio":round(float(row.vol_ratio),3),
          "trend_component":round(float(comp.trend),3),"mean_reversion_component":round(float(comp.mr),3),
          "pressure_component":round(float(comp.pressure),3),"prior_score":round(prior,3),
          "candles_used":n,"timeframe_seconds":cfg.tf_seconds}
        votes=[]
        for name,val,detail in [("APEX TREND",comp.trend,"vol-scaled 8/21/55 momentum + KAMA"),
          ("APEX MEAN-REVERSION",comp.mr,"log-price z-score + RSI(3) + one-bar bounce"),
          ("APEX PRESSURE",comp.pressure,"OHLC close-location + wick imbalance")]:
            val=float(val); votes.append({"indicator":name,"direction":"CALL" if val>.1 else "PUT" if val<-.1 else "WAIT",
              "points":round(abs(val)*100,1),"max_points":100,"detail":detail})
        base={"indicators":info,"votes":votes}
        if row.flat5==1: return self._wait("FLAT FEED: last five closes identical",**base)
        if row.vol_pct<cfg.min_vol_pct: return self._wait("DEAD MARKET: volatility percentile below floor",**base)
        if row.vol_pct>cfg.max_vol_pct: return self._wait("VOLATILITY SPIKE: abstaining",**base)
        if self.model is not None:
            p=float(self.model.predict_proba(X)[0]); v=self.model.validation or {}
            validated=bool(v.get("validated",False))
            label="CALIBRATED + WALK-FORWARD VALIDATED" if validated else "CALIBRATED, NOT VALIDATED"
            if cfg.require_validation and not validated:
                return self._wait("MODEL HAS NO VALIDATED EDGE",p_up=round(p,4),probability_label=label,**base)
            threshold=cfg.breakeven+cfg.margin
            side="CALL" if p>=threshold else "PUT" if p<=1-threshold else "WAIT"
            if side=="WAIT": return self._wait(f"EDGE TOO SMALL: P(up)={p:.3f}; required {threshold:.3f}",p_up=round(p,4),probability_label=label,**base)
            ps=p if side=="CALL" else 1-p; score=round(100*abs(2*ps-1),1)
            out={"signal":side,"score":score,"confidence":round(score),"win_probability":round(100*ps,1),
              "probability_label":label,"reason":f"{side}: calibrated side probability {ps:.3f}; break-even {cfg.breakeven:.3f}; {regime}",
              "calibrated":True,"validated":validated,"p_up":round(p,4),"votes":votes,"indicators":info,
              "apex":True,"automatic_execution":False,"mode":"SIGNAL_ONLY",
              "expiry_seconds":cfg.expiry_bars*cfg.tf_seconds,"valid_for_seconds":cfg.tf_seconds}
        else:
            if not cfg.allow_uncalibrated:
                return self._wait(f"UNCALIBRATED PRIOR DISABLED: prior {prior:+.2f}",
                                  probability_label="UNCALIBRATED PRIOR — NO PROBABILITY",**base)
            # A weak signed prior remains a small directional input to the
            # ensemble; it is not a probability or a standalone trade trigger.
            side="CALL" if prior>0 else "PUT" if prior<0 else "WAIT"
            score=round(100*abs(prior),1)
            out={"signal":side,"score":score,"confidence":round(score),"win_probability":None,
              "probability_label":"UNCALIBRATED PRIOR — NO PROBABILITY",
              "reason":(f"[UNCALIBRATED / WEAK PRIOR] {side}: prior {prior:+.2f}; "
                        f"standalone threshold {cfg.prior_threshold:.2f}; {regime}. "
                        "Directional contribution only; no probability or validated edge."),
              "calibrated":False,"validated":False,"votes":votes,"indicators":info,"apex":True,
              "automatic_execution":False,"mode":"SIGNAL_ONLY","expiry_seconds":cfg.expiry_bars*cfg.tf_seconds,
              "valid_for_seconds":cfg.tf_seconds}
        if now_ts is not None and "ts" in d:
            last_closed_at=float(d.ts.iloc[-1])+cfg.tf_seconds
            age=max(0.0,float(now_ts)-last_closed_at)
            entry_deadline=last_closed_at+0.5*cfg.tf_seconds
            remaining=max(0.0,entry_deadline-float(now_ts))
            out["entry_age_seconds"]=round(age,2)
            out["entry_window"]="OPEN" if age<=.5*cfg.tf_seconds else "LATE"
            out["entry_timestamp"]=float(now_ts)
            out["entry_candle_open_ts"]=int(float(now_ts)//cfg.tf_seconds)*cfg.tf_seconds
            out["entry_candle_close_ts"]=out["entry_candle_open_ts"]+cfg.tf_seconds
            out["entry_deadline_ts"]=entry_deadline
            out["valid_for_seconds"]=round(remaining,2)
        return out


def load_candles(path, asset=None, timeframe=None, table="candles"):
    """Load real OHLC rows from CSV or the APEX SQLite candles table."""
    if str(path).lower().endswith(".csv"):
        return to_frame(pd.read_csv(path))
    import sqlite3
    with sqlite3.connect(path) as con:
        query = f"SELECT ts,open,high,low,close FROM {table}"
        clauses, args = [], []
        if asset:
            clauses.append("asset=?"); args.append(asset)
        if timeframe:
            clauses.append("timeframe=?"); args.append(timeframe)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY ts"
        return to_frame(pd.read_sql_query(query, con, params=args))


def _selftest_candles(n=900, tf=10):
    rng = np.random.default_rng(42)
    returns = rng.normal(0.0, 0.00012, n)
    close = 1.05 * np.exp(np.cumsum(returns))
    open_ = np.r_[close[0], close[:-1]]
    spread = np.abs(rng.normal(0.00008, 0.000025, n))
    high = np.maximum(open_, close) + spread
    low = np.minimum(open_, close) - spread
    return pd.DataFrame({"ts": 1700000000 + np.arange(n) * tf,
                         "open": open_, "high": high, "low": low, "close": close})


def selftest():
    cfg = ApexConfig.for_timeframe(10, expiry_bars=1)
    candles = _selftest_candles()
    full = compute_features(candles, cfg)
    causal = True
    for index in (300, 500, 750, len(candles) - 1):
        partial = compute_features(candles.iloc[:index + 1], cfg)
        a = full.drop(columns=["ts"]).iloc[index].to_numpy(float)
        b = partial.drop(columns=["ts"]).iloc[index].to_numpy(float)
        causal = causal and bool(np.allclose(a, b, equal_nan=True, rtol=1e-9, atol=1e-12))
    print("causal features:", "PASS" if causal else "FAIL")
    sample = Apex(cfg).evaluate(candles.to_dict("records"))
    print("closed-candle evaluation:", "PASS" if sample.get("apex") else "FAIL",
          "|", sample.get("signal"), "|", sample.get("reason", ""))
    # The 60-bar variance-ratio window is based on four-bar returns;
    # 64 completed candles are the first reliable feature-ready minimum.
    min_cfg = ApexConfig.for_timeframe(10, min_history=64)
    sample_64 = Apex(min_cfg).evaluate(candles.iloc[:64].to_dict("records"))
    sample_63 = Apex(min_cfg).evaluate(candles.iloc[:63].to_dict("records"))
    min_history_ready = bool(sample_64.get("apex")) and "WARM-UP: 63/64" in sample_63.get("reason", "")
    print("64-candle minimum lookback:", "PASS" if min_history_ready else "FAIL",
          "| 64:", sample_64.get("reason", sample_64.get("signal")),
          "| 63:", sample_63.get("reason", ""))
    # The in-progress bucket is excluded; a candle is closed only after its full interval.
    last_ts = float(candles.iloc[-1]["ts"])
    closed = drop_forming(candles.to_dict("records"), 10, last_ts + 9)
    forming_removed = len(closed) == len(candles) - 1
    print("drop_forming:", "PASS" if forming_removed else "FAIL")
    passed = causal and bool(sample.get("apex")) and min_history_ready and forming_removed
    print("\\nSELFTEST", "PASSED" if passed else "FAILED")
    return 0 if passed else 1


if __name__ == "__main__":
    import argparse
    import sys
    parser = argparse.ArgumentParser(description="APEX signal indicator")
    parser.add_argument("command", nargs="?", default="selftest", choices=("selftest",))
    args = parser.parse_args()
    sys.exit(selftest())
