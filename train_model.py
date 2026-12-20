"""Offline-only walk-forward models for closed-candle outcomes.

Expected SQLite table: candle_features(candle_ts, features_json, open, close).
Features must have been captured at that candle's close from indicators and
websocket tick_features. Label for row i: close[i+2] > open[i+1].
This script never writes model predictions into live signal decisions.
"""
import argparse
import json
import sqlite3
import sys

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, brier_score_loss


def load_dataset(db_path):
    con = sqlite3.connect(db_path)
    try:
        rows = pd.read_sql_query(
            "SELECT candle_ts, asset, timeframe, open, close, features_json "
            "FROM candle_features WHERE features_json IS NOT NULL "
            "ORDER BY candle_ts, asset, timeframe", con)
    finally:
        con.close()
    if len(rows) < 100:
        raise ValueError(f"Need at least 100 closed candle feature rows; found {len(rows)}")
    feature_rows, labels, metadata = [], [], []
    # Never create a target across two different assets or timeframes.
    for (_, _), group in rows.groupby(["asset", "timeframe"], sort=False):
        group = group.sort_values("candle_ts").reset_index(drop=True)
        if len(group) < 3:
            continue
        parsed = pd.json_normalize(group["features_json"].map(json.loads))
        parsed = parsed.replace([np.inf, -np.inf], np.nan)
        parsed = parsed.select_dtypes(include=[np.number]).copy()
        opens = group["open"].to_numpy(dtype=float)
        closes = group["close"].to_numpy(dtype=float)
        feature_rows.append(parsed.iloc[:-2])
        labels.append((closes[2:] > opens[1:-1]).astype(int))
        metadata.append(group.iloc[:-2])
    if not labels:
        raise ValueError("No asset/timeframe has enough sequential closed candles")
    X = pd.concat(feature_rows, ignore_index=True).replace([np.inf, -np.inf], np.nan)
    X = X.ffill().fillna(0.0)
    y = np.concatenate(labels)
    meta = pd.concat(metadata, ignore_index=True).sort_values("candle_ts").reset_index(drop=True)
    # Keep features and labels aligned after per-series grouping.
    X.index = np.arange(len(X))
    y = y[:len(X)]
    return X, y, meta


def calibration_table(y_true, probabilities, bins=10):
    edges = np.linspace(0.0, 1.0, bins+1)
    rows = []
    for i in range(bins):
        mask = ((probabilities >= edges[i]) &
                (probabilities < edges[i+1] if i < bins-1 else probabilities <= edges[i+1]))
        if mask.any():
            rows.append({"probability_bin": f"{edges[i]:.1f}-{edges[i+1]:.1f}",
                         "count": int(mask.sum()),
                         "mean_predicted": round(float(probabilities[mask].mean()), 4),
                         "observed_up_rate": round(float(y_true[mask].mean()), 4)})
    return rows


def walk_forward(X, y, min_train=100, folds=5):
    n = len(y)
    starts = np.linspace(min_train, n, folds+1, dtype=int)[1:]
    models = {
        "logistic_regression": lambda: LogisticRegression(max_iter=2000, class_weight=None),
        "gradient_boosting": lambda: GradientBoostingClassifier(
            n_estimators=100, learning_rate=0.04, max_depth=2, random_state=17),
    }
    results = {}
    for name, factory in models.items():
        actual, probs = [], []
        prior = 0
        for end in starts:
            end = int(end)
            if end <= prior or end >= n:
                continue
            model = factory()
            model.fit(X.iloc[:end], y[:end])
            p = model.predict_proba(X.iloc[end:min(n, end + max(1, (n-min_train)//folds))])[:, 1]
            stop = min(n, end + len(p))
            probs.extend(p.tolist())
            actual.extend(y[end:stop].tolist())
            prior = stop
        if not actual:
            raise ValueError("Not enough rows for walk-forward validation")
        yt, pp = np.asarray(actual), np.asarray(probs)
        results[name] = {
            "samples": len(yt),
            "accuracy": round(float(accuracy_score(yt, pp >= 0.5)), 4),
            "break_even_reference": 0.541,
            "accuracy_minus_54_1pp": round(float(accuracy_score(yt, pp >= 0.5)-0.541), 4),
            "brier_score": round(float(brier_score_loss(yt, pp)), 4),
            "calibration": calibration_table(yt, pp),
        }
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="signals.db")
    parser.add_argument("--min-train", type=int, default=100)
    parser.add_argument("--folds", type=int, default=5)
    args = parser.parse_args()
    X, y, _ = load_dataset(args.db)
    if len(y) <= args.min_train:
        sys.exit(f"Need more than {args.min_train} labeled candles; found {len(y)}")
    results = walk_forward(X, y, args.min_train, args.folds)
    print(json.dumps({"dataset_rows": len(y), "features": list(X.columns),
                      "walk_forward": results,
                      "live_signal_integration": "DISABLED"}, indent=2))


if __name__ == "__main__":
    main()
