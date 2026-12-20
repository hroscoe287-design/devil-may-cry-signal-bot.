"""SQLite persistence for signal outcomes and real broker candles.

This module records signals only. It never submits or executes trades.
"""
import json
import os
import sqlite3
import threading
import time
from pathlib import Path

DB_PATH = os.getenv("SIGNALS_DB_PATH", "signals.db")
PAYOUT = 0.85
BUCKETS = ((50, 59, "50-59"), (60, 69, "60-69"),
           (70, 79, "70-79"), (80, 89, "80-89"), (90, 100, "90-100"))


class OutcomeLogger:
    def __init__(self, path=DB_PATH):
        self.path = str(Path(path))
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS signals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    asset TEXT NOT NULL, timeframe TEXT NOT NULL,
                    candle_ts INTEGER, side TEXT NOT NULL CHECK(side IN ('CALL','PUT')),
                    score REAL NOT NULL, entry_price REAL NOT NULL,
                    expiry_seconds INTEGER NOT NULL, expires_at REAL NOT NULL,
                    votes_json TEXT NOT NULL DEFAULT '[]',
                    exit_price REAL, outcome TEXT CHECK(outcome IN ('WON','LOST') OR outcome IS NULL),
                    created_at REAL NOT NULL, resolved_at REAL,
                    UNIQUE(asset, timeframe, candle_ts)
                );
                CREATE INDEX IF NOT EXISTS idx_signals_due ON signals(asset, outcome, expires_at);
                CREATE TABLE IF NOT EXISTS candles (
                    asset TEXT NOT NULL, timeframe TEXT NOT NULL, ts INTEGER NOT NULL,
                    open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
                    PRIMARY KEY(asset, timeframe, ts)
                );
            """)
            self.conn.commit()

    def log_signal(self, asset, timeframe, side, score, entry_price,
                   expiry_seconds, votes_json, candle_ts=None, expires_at=None, return_created=False):
        side = str(side).upper()
        if side not in ("CALL", "PUT"):
            raise ValueError("Only CALL/PUT signals can be logged")
        now = time.time()
        payload = votes_json if isinstance(votes_json, str) else json.dumps(votes_json or [], separators=(",", ":"))
        with self.lock:
            cur = self.conn.execute(
                """INSERT OR IGNORE INTO signals
                   (asset,timeframe,candle_ts,side,score,entry_price,expiry_seconds,
                    expires_at,votes_json,created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (asset, timeframe, candle_ts, side, float(score), float(entry_price),
                 int(expiry_seconds), float(expires_at) if expires_at is not None else now + int(expiry_seconds), payload, now))
            created = bool(cur.rowcount)
            if created:
                signal_id = cur.lastrowid
            else:
                row = self.conn.execute(
                    "SELECT id FROM signals WHERE asset=? AND timeframe=? AND candle_ts=?",
                    (asset, timeframe, candle_ts)).fetchone()
                signal_id = row["id"] if row else None
            self.conn.commit()
            return (signal_id, created) if return_created else signal_id

    def resolve_due(self, asset, price_now, now_ts=None):
        now_ts = time.time() if now_ts is None else float(now_ts)
        price_now = float(price_now)
        with self.lock:
            rows = self.conn.execute(
                """SELECT id,side,entry_price FROM signals
                   WHERE asset=? AND outcome IS NULL AND expires_at<=?""",
                (asset, now_ts)).fetchall()
            for row in rows:
                won = (price_now > row["entry_price"] if row["side"] == "CALL"
                       else price_now < row["entry_price"])
                self.conn.execute(
                    "UPDATE signals SET exit_price=?, outcome=?, resolved_at=? WHERE id=? AND outcome IS NULL",
                    (price_now, "WON" if won else "LOST", now_ts, row["id"]))
            self.conn.commit()
            return len(rows)

    def save_candle(self, asset, timeframe, candle):
        ts = int(candle.get("ts", candle.get("timestamp", 0)))
        if not ts:
            return False
        values = (asset, timeframe, ts, float(candle["open"]), float(candle["high"]),
                  float(candle["low"]), float(candle["close"]))
        with self.lock:
            self.conn.execute(
                """INSERT OR IGNORE INTO candles(asset,timeframe,ts,open,high,low,close)
                   VALUES(?,?,?,?,?,?,?)""", values)
            self.conn.commit()
        return True

    def save_candles(self, asset, timeframe, candles):
        rows = []
        for candle in candles or []:
            ts = int(candle.get("ts", candle.get("timestamp", 0)))
            if not ts:
                continue
            rows.append((asset, timeframe, ts, float(candle["open"]), float(candle["high"]),
                         float(candle["low"]), float(candle["close"])))
        if not rows:
            return 0
        with self.lock:
            self.conn.executemany(
                """INSERT OR IGNORE INTO candles(asset,timeframe,ts,open,high,low,close)
                   VALUES(?,?,?,?,?,?,?)""", rows)
            self.conn.commit()
        return len(rows)

    def candles(self, asset, timeframe):
        with self.lock:
            rows = self.conn.execute(
                "SELECT ts,open,high,low,close FROM candles WHERE asset=? AND timeframe=? ORDER BY ts",
                (asset, timeframe)).fetchall()
        return [dict(row) for row in rows]

    def stats_by_bucket(self, asset=None, timeframe=None):
        clauses = ["outcome IS NOT NULL"]
        params = []
        if asset:
            clauses.append("asset=?"); params.append(asset)
        if timeframe:
            clauses.append("timeframe=?"); params.append(timeframe)
        where = " AND ".join(clauses)
        with self.lock:
            rows = self.conn.execute(
                f"SELECT score,outcome FROM signals WHERE {where}", params).fetchall()
        counts = {name: {"count": 0, "wins": 0, "hit_rate": None}
                  for _, _, name in BUCKETS}
        overall_wins = 0
        for row in rows:
            score = float(row["score"])
            overall_wins += row["outcome"] == "WON"
            for low, high, name in BUCKETS:
                if low <= score <= high:
                    counts[name]["count"] += 1
                    counts[name]["wins"] += row["outcome"] == "WON"
                    break
        for item in counts.values():
            if item["count"]:
                item["hit_rate"] = item["wins"] / item["count"]
        total = len(rows)
        return {
            "asset": asset, "timeframe": timeframe, "payout": PAYOUT,
            "break_even_rate": 1.0 / (1.0 + PAYOUT),
            "buckets": counts,
            "overall": {"count": total, "wins": overall_wins,
                        "hit_rate": overall_wins / total if total else None},
        }


_default_logger = None
_default_lock = threading.Lock()


def get_logger(path=DB_PATH):
    global _default_logger
    with _default_lock:
        if _default_logger is None or _default_logger.path != str(Path(path)):
            _default_logger = OutcomeLogger(path)
        return _default_logger


def log_signal(asset, timeframe, side, score, entry_price, expiry_seconds, votes_json,
               candle_ts=None, expires_at=None, return_created=False):
    return get_logger().log_signal(asset, timeframe, side, score, entry_price,
                                   expiry_seconds, votes_json, candle_ts, expires_at, return_created)


def resolve_due(asset, price_now, now_ts=None):
    return get_logger().resolve_due(asset, price_now, now_ts)


def stats_by_bucket(asset=None, timeframe=None):
    return get_logger().stats_by_bucket(asset, timeframe)


def save_candles(asset, timeframe, candles):
    return get_logger().save_candles(asset, timeframe, candles)


def save_candle(asset, timeframe, candle):
    return get_logger().save_candle(asset, timeframe, candle)
