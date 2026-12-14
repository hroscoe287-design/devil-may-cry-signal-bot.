"""Dante advanced diagnostics: fakeout, candle-pattern memory, regimes, MTF proxy and outcome journal.

These diagnostics do not add points, change DI direction, or enable execution.
"""
import json
import math
import os
import sqlite3
import time
from collections import Counter


def _clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, float(x)))


def _side(x, threshold=0.08):
    return "CALL" if x > threshold else "PUT" if x < -threshold else "WAIT"


class DanteFeatureLab:
    def __init__(self, db_path=None):
        self.db_path = db_path or os.getenv("DANTE_MEMORY_DB", "/tmp/dante_signal_memory.sqlite3")
        self._init_db()

    def _connect(self):
        con = sqlite3.connect(self.db_path, timeout=3)
        con.row_factory = sqlite3.Row
        return con

    def _init_db(self):
        with self._connect() as con:
            con.execute("""CREATE TABLE IF NOT EXISTS signals (
                id INTEGER PRIMARY KEY, asset TEXT NOT NULL, timeframe TEXT NOT NULL,
                candle_ts INTEGER NOT NULL, side TEXT NOT NULL, entry REAL NOT NULL,
                created REAL NOT NULL, outcome_1 TEXT, outcome_2 TEXT,
                UNIQUE(asset,timeframe,candle_ts))""")

    @staticmethod
    def _features(candles):
        rows = candles[-30:]
        if len(rows) < 8:
            return None
        out = []
        for c in rows:
            o, h, l, close = (float(c[k]) for k in ("open", "high", "low", "close"))
            span = max(h-l, 1e-12)
            out.append(((close-o)/span, (h-max(o, close))/span,
                        (min(o, close)-l)/span, span))
        return out

    def _pattern_memory(self, candles):
        f = self._features(candles)
        if not f or len(candles) < 18:
            return {"status": "WARMING UP", "matches": 0, "nearest_similarity": None,
                    "historical_follow_through": None, "description": "Need at least 18 real candles."}
        target = f[-6:]
        candidates = []
        # Compare the latest six normalized candle signatures with earlier six-candle windows.
        for end in range(12, len(f)-2):
            sample = f[end-6:end]
            diffs = [abs(a-b) for x, y in zip(target, sample) for a, b in zip(x[:3], y[:3])]
            similarity = 1.0 - sum(diffs)/max(1, len(diffs)*2.0)
            future = candles[end+1]
            start = float(candles[end]["close"])
            move = (float(future["close"])-start) / max(abs(start), 1e-12)
            candidates.append((similarity, move))
        candidates.sort(reverse=True)
        chosen = [x for x in candidates[:5] if x[0] >= 0.72]
        if not chosen:
            return {"status": "NO CLOSE HISTORICAL MATCH", "matches": 0,
                    "nearest_similarity": round(candidates[0][0], 3) if candidates else None,
                    "historical_follow_through": None,
                    "description": "No sufficiently similar earlier six-candle pattern; no direction inferred."}
        avg = sum(x[1] for x in chosen)/len(chosen)
        return {"status": "MATCHED" if len(chosen) >= 2 else "LIMITED SAMPLE",
                "matches": len(chosen), "nearest_similarity": round(chosen[0][0], 3),
                "historical_follow_through": round(avg*100, 5),
                "description": "Historical analog only; small samples are not predictive probabilities."}

    @staticmethod
    def _fakeout(candles, values, signal):
        if len(candles) < 5:
            return {"risk": "UNKNOWN", "score": 0, "warnings": ["Insufficient candle history"]}
        c = candles[-1]
        o, h, l, close = (float(c[k]) for k in ("open", "high", "low", "close"))
        span = max(h-l, 1e-12)
        upper = (h-max(o, close))/span
        lower = (min(o, close)-l)/span
        spread = values.get("di_spread")
        prev = values.get("di_spread_prev")
        shrinking = spread is not None and prev is not None and abs(float(spread)) < abs(float(prev))
        side = signal.get("di_direction", "WAIT")
        opposing_wick = upper if side == "CALL" else lower if side == "PUT" else max(upper, lower)
        body = abs(close-o)/span
        warnings = []
        risk = 0
        if opposing_wick >= .55:
            risk += 35; warnings.append("Large rejection wick against the current direction")
        if shrinking:
            risk += 25; warnings.append("DI separation is contracting")
        velocity = values.get("di_velocity")
        if velocity is not None and spread is not None and float(velocity)*float(spread) < 0:
            risk += 20; warnings.append("DI momentum is moving against its current leader")
        if body < .18:
            risk += 20; warnings.append("Small candle body shows weak follow-through")
        return {"risk": "HIGH" if risk >= 60 else "MEDIUM" if risk >= 30 else "LOW",
                "score": min(100, risk), "warnings": warnings or ["No major rejection or DI-contraction warning"]}

    @staticmethod
    def _regime(candles, values):
        if len(candles) < 20:
            return {"name": "WARMING UP", "confidence": 0, "reason": "Need 20 real candles."}
        closes = [float(x["close"]) for x in candles[-20:]]
        path = sum(abs(closes[i]-closes[i-1]) for i in range(1, len(closes)))
        efficiency = abs(closes[-1]-closes[0])/max(path, 1e-12)
        spreads = [abs(float(values.get(k) or 0)) for k in ("di_spread", "di_spread_prev")]
        gap = spreads[0]
        if efficiency >= .48 and gap >= 4:
            name, conf, reason = "TRENDING", min(95, 55+int(efficiency*40)), "Directional efficiency and DI separation are elevated."
        elif efficiency <= .20:
            name, conf, reason = "RANGING", min(95, 60+int((.20-efficiency)*150)), "Net movement is small relative to total path."
        elif efficiency <= .34:
            name, conf, reason = "CHOPPY", 65, "Price path is inefficient; directional follow-through is unreliable."
        elif spreads[1] > 0 and gap < spreads[1]*.65:
            name, conf, reason = "POSSIBLE REVERSAL", 60, "DI separation has contracted materially."
        else:
            name, conf, reason = "TRANSITION", 50, "Conditions do not strongly fit another regime."
        return {"name": name, "confidence": conf, "efficiency_ratio": round(efficiency, 3), "reason": reason}

    @staticmethod
    def _multi_timeframe(candles, values):
        # Resample the selected feed candles into 3x and 6x aggregates; this is a proxy,
        # not a second independent broker subscription.
        out = []
        for factor in (3, 6):
            buckets = []
            for i in range(0, len(candles)-factor+1, factor):
                chunk = candles[i:i+factor]
                buckets.append({"open": float(chunk[0]["open"]), "high": max(float(x["high"]) for x in chunk),
                                "low": min(float(x["low"]) for x in chunk), "close": float(chunk[-1]["close"])})
            if len(buckets) < 3:
                side = "WAIT"
            else:
                side = _side((buckets[-1]["close"]-buckets[-3]["close"]) /
                             max(abs(buckets[-3]["close"]), 1e-12), 0.00000001)
            out.append({"aggregation": f"{factor}x selected timeframe", "direction": side,
                        "candles": len(buckets), "independent_feed": False})
        base = values.get("di_direction") or values.get("di_side") or "WAIT"
        return {"base_direction": base, "aggregates": out,
                "agreement": sum(1 for x in out if x["direction"] == base and base != "WAIT"),
                "note": "Higher intervals are aggregated from the selected real-candle feed; not independent broker streams."}

    def observe(self, asset, timeframe, candles, signal):
        if len(candles) < 2 or signal.get("signal") not in ("CALL", "PUT"):
            return
        candle = candles[-1]
        ts = int(candle.get("ts", 0))
        if ts <= 0:
            return
        with self._connect() as con:
            con.execute("""INSERT OR IGNORE INTO signals(asset,timeframe,candle_ts,side,entry,created)
                           VALUES(?,?,?,?,?,?)""",
                        (asset, timeframe, ts, signal["signal"], float(candle["close"]), time.time()))
            rows = con.execute("""SELECT id,candle_ts,side,entry FROM signals
                                  WHERE asset=? AND timeframe=? AND (outcome_1 IS NULL OR outcome_2 IS NULL)""",
                               (asset, timeframe)).fetchall()
            by_ts = {int(x.get("ts", 0)): float(x["close"]) for x in candles}
            step = max(1, int(candles[-1].get("ts", 0)-candles[-2].get("ts", 0)))
            for row in rows:
                for horizon in (1, 2):
                    field = f"outcome_{horizon}"
                    if row[field] is not None:
                        continue
                    future_ts = int(row["candle_ts"])+step*horizon
                    if future_ts not in by_ts:
                        continue
                    change = by_ts[future_ts]-float(row["entry"])
                    won = change > 0 if row["side"] == "CALL" else change < 0
                    con.execute(f"UPDATE signals SET {field}=? WHERE id=?",
                                ("WIN" if won else "LOSS" if change != 0 else "FLAT", row["id"]))

    def summary(self, asset=None, timeframe=None):
        clauses, args = [], []
        if asset: clauses.append("asset=?"); args.append(asset)
        if timeframe: clauses.append("timeframe=?"); args.append(timeframe)
        where = (" WHERE "+" AND ".join(clauses)) if clauses else ""
        with self._connect() as con:
            total = con.execute("SELECT COUNT(*) FROM signals"+where, args).fetchone()[0]
            result = {}
            for h in (1, 2):
                rows = con.execute(f"SELECT outcome_{h} AS outcome,COUNT(*) AS n FROM signals{where} GROUP BY outcome_{h}", args).fetchall()
                done = sum(x["n"] for x in rows if x["outcome"] in ("WIN", "LOSS", "FLAT"))
                wins = sum(x["n"] for x in rows if x["outcome"] == "WIN")
                result[str(h)] = {"resolved": done, "wins": wins,
                                   "accuracy": round(100*wins/done, 1) if done else None}
        return {"recorded_signals": total, "horizons": result,
                "storage": "SQLite; local filesystem persistence depends on hosting disk configuration."}

    def analyze(self, candles, values, signal, asset, timeframe):
        pattern = self._pattern_memory(candles)
        fakeout = self._fakeout(candles, values, signal)
        regime = self._regime(candles, values)
        mtf = self._multi_timeframe(candles, values)
        self.observe(asset, timeframe, candles, signal)
        return {
            "version": "DANTE ADVANCED DIAGNOSTICS 1.0",
            "direction_authority": "EXISTING DI LEADER ONLY",
            "adds_scored_votes": False,
            "fakeout_prediction": fakeout,
            "candle_pattern_memory": pattern,
            "market_regime": regime,
            "multi_timeframe": mtf,
            "signal_memory": self.summary(asset, timeframe),
            "accuracy_note": "Forward outcomes are tracked separately from the confluence score; no historical accuracy is claimed before resolution.",
            "ai_pattern_recognition": {"status": pattern["status"], "matches": pattern["matches"],
                                       "nearest_similarity": pattern["nearest_similarity"],
                                       "method": "Normalized six-candle OHLC pattern similarity; deterministic, not a trained neural network."}
        }
