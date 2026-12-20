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
    datasets = []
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
        part = parsed.iloc[:-2].copy()
        part["__target"] = (closes[2:] > opens[1:-1]).astype(int)
        part["__candle_ts"] = group["candle_ts"].iloc[:-2].to_numpy()
        part["__target_end_ts"] = group["candle_ts"].iloc[2:].to_numpy()
        part["__asset"] = group["asset"].iloc[:-2].to_numpy()
        part["__timeframe"] = group["timeframe"].iloc[:-2].to_numpy()
        datasets.append(part)
    if not datasets:
        raise ValueError("No asset/timeframe has enough sequential closed candles")
    combined = pd.concat(datasets, ignore_index=True).sort_values(
        ["__candle_ts", "__asset", "__timeframe"]).reset_index(drop=True)
    y = combined.pop("__target").to_numpy(dtype=int)
    meta = combined[["__candle_ts", "__target_end_ts", "__asset", "__timeframe"]].copy()
    X = combined.drop(columns=["__candle_ts", "__target_end_ts", "__asset", "__timeframe"])
    X = X.replace([np.inf, -np.inf], np.nan).fillna(0.0)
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


def walk_forward(X, y, meta, min_train=100, folds=5):
    # Split by candle timestamp, not row number. Purge training examples whose
    # i+2 outcome would not yet be known at the start of the test fold.
    unique_times = np.sort(meta["__candle_ts"].unique())
    if len(unique_times) < 4:
        raise ValueError("Not enough distinct candle timestamps for walk-forward validation")
    boundaries = np.linspace(max(1, len(unique_times)//3), len(unique_times),
                             folds+1, dtype=int)
    boundaries = np.unique(boundaries)
    models = {
        "logistic_regression": lambda: LogisticRegression(max_iter=2000, class_weight=None),
        "gradient_boosting": lambda: GradientBoostingClassifier(
            n_estimators=100, learning_rate=0.04, max_depth=2, random_state=17),
    }
    results = {}
    for name, factory in models.items():
        actual, probs = [], []
        for fold in range(len(boundaries)-1):
            start_pos, stop_pos = int(boundaries[fold]), int(boundaries[fold+1])
            if start_pos >= len(unique_times):
                continue
            start_time = unique_times[start_pos]
            stop_time = unique_times[stop_pos] if stop_pos < len(unique_times) else np.inf
            train_mask = meta["__target_end_ts"].to_numpy() < start_time
            test_mask = ((meta["__candle_ts"].to_numpy() >= start_time) &
                         (meta["__candle_ts"].to_numpy() < stop_time))
            if int(train_mask.sum()) < min_train or not test_mask.any():
                continue
            if np.unique(y[train_mask]).size < 2:
                continue
            model = factory()
            model.fit(X.loc[train_mask], y[train_mask])
            p = model.predict_proba(X.loc[test_mask])[:, 1]
            probs.extend(p.tolist())
            actual.extend(y[test_mask].tolist())
        if not actual:
            raise ValueError("Not enough resolved candle history for purged walk-forward validation")
        yt, pp = np.asarray(actual), np.asarray(probs)
        final_model = factory()
        final_model.fit(X, y)
        accuracy = float(accuracy_score(yt, pp >= 0.5))
        results[name] = {
            "samples": len(yt),
            "accuracy": round(accuracy, 4),
            "break_even_reference": 0.541,
            "accuracy_minus_54_1pp": round(accuracy-0.541, 4),
            "brier_score": round(float(brier_score_loss(yt, pp)), 4),
            "calibration": calibration_table(yt, pp),
            "final_offline_fit_rows": int(len(y)),
            "final_model_saved": False,
            "validation": "CHRONOLOGICAL • PURGED UNTIL i+2 LABEL IS KNOWN",
        }
    return results

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="signals.db")
    parser.add_argument("--min-train", type=int, default=100)
    parser.add_argument("--folds", type=int, default=5)
    args = parser.parse_args()
    X, y, meta = load_dataset(args.db)
    if len(y) <= args.min_train:
        sys.exit(f"Need more than {args.min_train} labeled candles; found {len(y)}")
    results = walk_forward(X, y, meta, args.min_train, args.folds)
    print(json.dumps({"dataset_rows": len(y), "features": list(X.columns),
                      "walk_forward": results,
                      "live_signal_integration": "DISABLED"}, indent=2))


if __name__ == "__main__":
    main()
