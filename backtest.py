#!/usr/bin/env python3
"""Replay real closed candles from signals.db. This script never places trades."""
import argparse
import sqlite3
from collections import defaultdict

from engine import DMCSignalEngine
from indicators import calculate

BUCKETS = ((50, 59, "50-59"), (60, 69, "60-69"),
           (70, 79, "70-79"), (80, 89, "80-89"), (90, 100, "90-100"))


def bucket_name(score):
    for low, high, name in BUCKETS:
        if low <= score <= high:
            return name
    return "below-50" if score < 50 else "above-100"


def load_candles(db_path, asset, timeframe):
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT ts,open,high,low,close FROM candles WHERE asset=? AND timeframe=? ORDER BY ts",
            (asset, timeframe)).fetchall()
    return [dict(row) for row in rows]


def run_backtest(candles, timeframe_seconds, expiry=2, disabled_groups=None):
    engine = DMCSignalEngine()
    disabled_groups = disabled_groups or []
    original_weights = dict(engine.WEIGHTS)
    for group in disabled_groups:
        matches = [key for key in engine.WEIGHTS
                   if key.lower() == group.lower()
                   or key.lower().startswith(group.lower())]
        if not matches:
            raise ValueError(f"No vote group matched: {group}")
        for key in matches:
            engine.WEIGHTS[key] = 0
    results = defaultdict(lambda: {"signals": 0, "wins": 0})
    try:
        for i in range(max(0, len(candles) - expiry)):
            history = candles[:i + 1]
            indicator_result = calculate(history, timeframe_seconds, now_ts=float(history[-1].get('ts', 0)) + timeframe_seconds)
            if not indicator_result.get("ready"):
                continue
            evaluated = engine.evaluate(indicator_result, persistence=None)
            side = evaluated.get("signal")
            if side not in ("CALL", "PUT"):
                continue
            entry = float(candles[i + 1]["open"])
            exit_price = float(candles[i + expiry]["close"])
            won = exit_price > entry if side == "CALL" else exit_price < entry
            score = float(evaluated.get("score") or 0)
            bucket = bucket_name(score)
            results[bucket]["signals"] += 1
            results[bucket]["wins"] += int(won)
    finally:
        engine.WEIGHTS.update(original_weights)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="signals.db", help="SQLite database path")
    parser.add_argument("--asset", required=True, help="Exact Pocket Option asset symbol")
    parser.add_argument("--timeframe", required=True, help="Timeframe label, e.g. 10s, 1m")
    parser.add_argument("--timeframe-seconds", type=int, help="Override seconds if label is not standard")
    parser.add_argument("--expiry", type=int, default=2, help="Expiry candles (default: 2)")
    parser.add_argument("--payout", type=float, default=0.85, help="Payout used for break-even comparison")
    parser.add_argument("--disable-vote-group", action="append", default=[],
                        metavar="NAME", help="Disable matching vote(s); repeat for multiple groups")
    args = parser.parse_args()
    if args.expiry < 1:
        parser.error("--expiry must be at least 1")
    tf_seconds = args.timeframe_seconds
    if tf_seconds is None:
        from config import TIMEFRAMES
        if args.timeframe not in TIMEFRAMES:
            parser.error("Unknown timeframe; supply --timeframe-seconds")
        tf_seconds = TIMEFRAMES[args.timeframe]
    candles = load_candles(args.db, args.asset, args.timeframe)
    if len(candles) <= args.expiry + 30:
        parser.error(f"Not enough stored real candles: found {len(candles)}; need more than {args.expiry + 30}")
    results = run_backtest(candles, tf_seconds, args.expiry, args.disable_vote_group)
    break_even = 1.0 / (1.0 + args.payout)
    total_n = total_w = 0
    print(f"BACKTEST • {args.asset} • {args.timeframe} • expiry={args.expiry} candles")
    print(f"Real stored candles: {len(candles)} • payout={args.payout:.2f} • break-even={break_even*100:.2f}%")
    if args.disable_vote_group:
        print("Disabled vote groups: " + ", ".join(args.disable_vote_group))
    print(f"{'SCORE BUCKET':<14} {'SAMPLE':>8} {'WINS':>8} {'WIN RATE':>10} {'VS BE':>10}")
    for _, _, name in BUCKETS:
        item = results[name]
        n, wins = item["signals"], item["wins"]
        rate = wins / n if n else None
        total_n += n; total_w += wins
        rate_text = f"{rate * 100:.2f}%" if rate is not None else "—"
        vs_text = (("+" if rate >= break_even else "") + f"{(rate - break_even) * 100:.2f}pp") if rate is not None else "—"
        print(f"{name:<14} {n:>8} {wins:>8} {rate_text:>10} {vs_text:>10}")
    overall = total_w / total_n if total_n else None
    print("-" * 54)
    overall_text = f"{overall * 100:.2f}%" if overall is not None else "—"
    overall_vs = (("+" if overall >= break_even else "") + f"{(overall - break_even) * 100:.2f}pp") if overall is not None else "—"
    print(f"{'OVERALL':<14} {total_n:>8} {total_w:>8} {overall_text:>10} {overall_vs:>10}")
    print("Note: ties are losses. Results are historical replay, not a guarantee of future performance.")


if __name__ == "__main__":
    main()
