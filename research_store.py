"""Durable research history for Dante, backed by Render Postgres.

Writes are best-effort: a database outage must never block live signal analysis.
Only real broker candles passed by main.py are stored.
"""
import json
import logging
import os
import threading
from datetime import datetime, timezone

log = logging.getLogger("dmc.research_store")
_lock = threading.Lock()
_schema_ready = False

def _connect():
    url = os.getenv("DANTE_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not url:
        return None
    import psycopg
    return psycopg.connect(url, connect_timeout=4)

def _ensure_schema(con):
    global _schema_ready
    if _schema_ready:
        return
    con.execute("""
        CREATE TABLE IF NOT EXISTS dante_research_candles (
            asset TEXT NOT NULL,
            timeframe TEXT NOT NULL,
            candle_ts BIGINT NOT NULL,
            open DOUBLE PRECISION NOT NULL,
            high DOUBLE PRECISION NOT NULL,
            low DOUBLE PRECISION NOT NULL,
            close DOUBLE PRECISION NOT NULL,
            features JSONB NOT NULL DEFAULT '{}'::jsonb,
            recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (asset, timeframe, candle_ts)
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS dante_research_generations (
            generation_id TEXT PRIMARY KEY,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            asset TEXT,
            timeframe TEXT,
            direction TEXT,
            di_direction TEXT,
            entry_price DOUBLE PRECISION,
            entry_ts DOUBLE PRECISION,
            recommended_duration_seconds DOUBLE PRECISION,
            duration_confidence DOUBLE PRECISION,
            continuation JSONB NOT NULL DEFAULT '{}'::jsonb,
            payload JSONB NOT NULL DEFAULT '{}'::jsonb
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS dante_research_outcomes (
            generation_id TEXT NOT NULL REFERENCES dante_research_generations(generation_id),
            horizon_candles INTEGER NOT NULL,
            exit_price DOUBLE PRECISION NOT NULL,
            outcome SMALLINT NOT NULL,
            resolved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (generation_id, horizon_candles)
        )
    """)
    _schema_ready = True

def _json(value):
    return json.dumps(value if value is not None else {}, default=str, separators=(",", ":"))

def persist_candle(asset, timeframe, candle_ts, open_price, high, low, close, features, signal):
    """Upsert one newly closed real broker candle and resolve matured research labels."""
    try:
        with _lock:
            con = _connect()
            if con is None:
                return False
            with con:
                _ensure_schema(con)
                con.execute("""
                    INSERT INTO dante_research_candles
                    (asset,timeframe,candle_ts,open,high,low,close,features)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                    ON CONFLICT (asset,timeframe,candle_ts) DO UPDATE SET
                    features=EXCLUDED.features
                """, (str(asset), str(timeframe), int(candle_ts), float(open_price),
                      float(high), float(low), float(close), _json(features)))
                tf_seconds = _timeframe_seconds(timeframe)
                pending = con.execute("""
                    SELECT g.generation_id,g.direction,g.entry_price,g.entry_ts
                    FROM dante_research_generations g
                    WHERE g.asset=%s AND g.timeframe=%s
                      AND g.direction IN ('CALL','PUT')
                      AND g.entry_price IS NOT NULL AND g.entry_ts IS NOT NULL
                """, (str(asset), str(timeframe))).fetchall()
                for generation_id, direction, entry_price, entry_ts in pending:
                    elapsed = max(0, int((float(candle_ts) - float(entry_ts)) // tf_seconds))
                    for horizon in (1, 2, 3, 5, 8):
                        if elapsed >= horizon:
                            won = (float(close) > float(entry_price)) if direction == "CALL" else (float(close) < float(entry_price))
                            con.execute("""
                                INSERT INTO dante_research_outcomes
                                (generation_id,horizon_candles,exit_price,outcome)
                                VALUES (%s,%s,%s,%s)
                                ON CONFLICT (generation_id,horizon_candles) DO NOTHING
                            """, (generation_id, horizon, float(close), 1 if won else 0))
        return True
    except Exception:
        log.exception("Could not save closed candle to durable research database")
        return False

def _timeframe_seconds(value):
    text = str(value).strip().lower()
    if text.endswith("s"):
        text = text[:-1]
    if text.endswith("m"):
        return max(1, int(float(text[:-1]) * 60))
    try:
        return max(1, int(float(text)))
    except (TypeError, ValueError):
        return 10

def persist_generation(payload):
    """Save every manual Generate result with its real entry tick and diagnostics."""
    try:
        if not isinstance(payload, dict):
            return False
        generation_id = str(payload.get("generation_request_id") or payload.get("generation_id") or "")
        if not generation_id:
            return False
        direction = str(payload.get("final_direction") or payload.get("di_direction") or payload.get("signal") or "WAIT").upper()
        if direction not in ("CALL", "PUT"):
            direction = "WAIT"
        continuation = {
            "future_sight": payload.get("future_sight"),
            "duration_support": payload.get("duration_support"),
            "duration_confidence": payload.get("duration_confidence"),
            "duration_note": payload.get("duration_note"),
            "di_plus": payload.get("di_plus"),
            "di_minus": payload.get("di_minus"),
            "entry_window": payload.get("entry_window"),
        }
        with _lock:
            con = _connect()
            if con is None:
                return False
            with con:
                _ensure_schema(con)
                con.execute("""
                    INSERT INTO dante_research_generations
                    (generation_id,asset,timeframe,direction,di_direction,entry_price,entry_ts,
                     recommended_duration_seconds,duration_confidence,continuation,payload)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb)
                    ON CONFLICT (generation_id) DO NOTHING
                """, (
                    generation_id, payload.get("asset"), payload.get("timeframe"), direction,
                    payload.get("di_direction") or payload.get("final_direction"),
                    _number(payload.get("entry_price")), _number(payload.get("entry_timestamp") or payload.get("broker_tick_ts")),
                    _number(payload.get("recommended_duration_seconds") or payload.get("expiry_seconds")),
                    _number(payload.get("duration_confidence")), _json(continuation), _json(payload)
                ))
        return True
    except Exception:
        log.exception("Could not save Generate result to durable research database")
        return False

def _number(value):
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
