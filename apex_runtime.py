"""APEX runtime adapter for Dante's signal-only FastAPI service."""
from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import pandas as pd

from apex_indicator import Apex, ApexConfig, ApexModel, drop_forming, train as train_apex, wilson


def expire_generated(generated: dict | None, now_ts: float):
    """Return a safe WAIT view once a generated entry window has elapsed."""
    if not generated:
        return None
    result = dict(generated)
    expiry_clock = result.get("valid_until_wall", result.get("valid_until", 0))
    if result.get("signal") in ("CALL", "PUT") and float(now_ts) >= float(expiry_clock):
        result.update(signal="WAIT", score=0, confidence=0, win_probability=None,
                      probability_label="EXPIRED", reason="expired - press GENERATE", expired=True)
    return result


class ApexRuntime:
    """Owns APEX model lifecycle, fast single-flight evaluation and outcome records."""

    def __init__(self, db_path: str = "signals.db", payout: float = 0.85):
        self.db_path = db_path
        self.payout = float(payout)
        self.asset = ""
        self.timeframe = ""
        self.cfg = ApexConfig.for_timeframe(10, expiry_bars=1, payout=self.payout)
        self.model = None
        self.apex = Apex(self.cfg)
        self.training = {"running": False, "status": "IDLE", "error": None,
                         "n_candles": 0, "validation": {}}
        self._training_thread = None
        self._training_lock = threading.Lock()
        self._persisted_through = {}
        self._generate_lock = asyncio.Lock()
        self._generate_task = None
        self._generation_id = 0
        self._init_db()

    @contextmanager
    def _connect(self):
        con = sqlite3.connect(self.db_path, timeout=2.0)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def _init_db(self):
        with self._connect() as con:
            con.execute("""CREATE TABLE IF NOT EXISTS candles (
                asset TEXT NOT NULL, timeframe TEXT NOT NULL, ts REAL NOT NULL,
                open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
                PRIMARY KEY(asset,timeframe,ts))""")
            con.execute("""CREATE TABLE IF NOT EXISTS apex_signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT, generation_id INTEGER NOT NULL,
                asset TEXT NOT NULL, timeframe TEXT NOT NULL, side TEXT NOT NULL,
                score REAL, p REAL, entry_price REAL, entry_time REAL NOT NULL,
                expiry_seconds REAL NOT NULL, model_validated INTEGER NOT NULL,
                model_calibrated INTEGER NOT NULL, outcome INTEGER, exit_price REAL,
                resolved_at REAL, probability_label TEXT)""")
            con.execute("CREATE INDEX IF NOT EXISTS idx_apex_pending ON apex_signals(outcome,asset,timeframe)")

    @staticmethod
    def _model_path(asset: str, timeframe: str) -> str:
        safe_asset = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(asset))
        safe_tf = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(timeframe))
        return f"apex_model_{safe_asset}_{safe_tf}.json"

    def configure(self, asset: str, timeframe: str, tf_seconds: int):
        self.asset, self.timeframe = asset, timeframe
        # The feature stack needs 61 closed candles at minimum: 60 return observations
        # for the variance-ratio window, plus the first close used to form them.
        # Generate excludes the newest/forming candle, so a 62-candle live buffer
        # still leaves the 61 completed candles required for a valid APEX read.
        self.cfg = ApexConfig.for_timeframe(int(tf_seconds), expiry_bars=1, payout=self.payout, min_history=61)
        path = self._model_path(asset, timeframe)
        self.model = None
        if os.path.isfile(path):
            try:
                candidate = ApexModel.load(path)
                if candidate.tf_seconds == self.cfg.tf_seconds and candidate.expiry_bars == self.cfg.expiry_bars:
                    self.model = candidate
            except Exception:
                self.training["error"] = f"Could not load {path}"
        self.apex = Apex(self.cfg, self.model)
        self.training.update(status="MODEL LOADED" if self.model else "UNCALIBRATED",
                             validation=(self.model.validation if self.model else {}),
                             error=None, n_candles=self.count_candles(asset, timeframe))
        return path

    def count_candles(self, asset=None, timeframe=None):
        with self._connect() as con:
            row = con.execute("SELECT COUNT(*) AS n FROM candles WHERE asset=? AND timeframe=?",
                              (asset or self.asset, timeframe or self.timeframe)).fetchone()
            return int(row["n"])

    def persist_closed_candles(self, candles, asset: str, timeframe: str):
        if not candles:
            return 0
        key = (asset, timeframe)
        last_ts = self._persisted_through.get(key)
        with self._connect() as con:
            if last_ts is None:
                row = con.execute("SELECT MAX(ts) AS ts FROM candles WHERE asset=? AND timeframe=?",
                                  (asset, timeframe)).fetchone()
                last_ts = float(row["ts"]) if row and row["ts"] is not None else float("-inf")
            new_rows = [c for c in candles if float(c["ts"]) > last_ts]
            if not new_rows:
                self._persisted_through[key] = max(last_ts, float(candles[-1]["ts"]))
                return 0
            rows = [(asset, timeframe, float(c["ts"]), float(c["open"]), float(c["high"]),
                     float(c["low"]), float(c["close"])) for c in new_rows]
            con.executemany("""INSERT OR IGNORE INTO candles
                (asset,timeframe,ts,open,high,low,close) VALUES (?,?,?,?,?,?,?)""", rows)
            self._persisted_through[key] = max(float(r[2]) for r in rows)
        return len(new_rows)

    def resolve_outcomes(self, tick_ts: float, tick_price: float, asset=None, timeframe=None):
        if tick_price is None:
            return 0
        asset, timeframe = asset or self.asset, timeframe or self.timeframe
        with self._connect() as con:
            pending = con.execute("""SELECT id,side,entry_price FROM apex_signals
                WHERE outcome IS NULL AND asset=? AND timeframe=? AND entry_time+expiry_seconds<=?""",
                (asset, timeframe, float(tick_ts))).fetchall()
            for row in pending:
                entry = row["entry_price"]
                win = int((tick_price > entry) if row["side"] == "CALL" else (tick_price < entry))
                con.execute("""UPDATE apex_signals SET outcome=?,exit_price=?,resolved_at=?
                    WHERE id=? AND outcome IS NULL""",
                    (win, float(tick_price), float(tick_ts), row["id"]))
            return len(pending)

    async def generate(self, candles, now_ts: float, entry_price: float | None,
                       asset: str, timeframe: str, legacy_engine=None, diagnostics=None, record_signal=True):
        # Every explicit Generate request gets its own evaluation and ID.
        # Do not hand back a previous/in-flight task's cached result.
        async with self._generate_lock:
            self._generation_id += 1
            gid = self._generation_id
            apex_snapshot, cfg_snapshot = self.apex, replace(self.cfg)
            task = asyncio.create_task(self._run_generate(
                candles, now_ts, entry_price, asset, timeframe, gid, apex_snapshot, cfg_snapshot,
                legacy_engine, diagnostics, record_signal))
            self._generate_task = task
        return await asyncio.shield(task)

    async def _run_generate(self, candles, now_ts, entry_price, asset, timeframe, gid,
                            apex_snapshot, cfg_snapshot, legacy_engine=None, diagnostics=None, record_signal=True):
        started = time.perf_counter()
        closed = drop_forming(candles, cfg_snapshot.tf_seconds, now_ts)
        # Broker timestamps can be bucket-start timestamps while the latest
        # websocket tick is delayed/offset. Match Dante's other closed-candle
        # evaluators: if strict filtering yields none, exclude only the newest
        # real broker candle. Never synthesize candles.
        if not closed and len(candles) > 1:
            closed = list(candles[:-1])
        # The expensive pandas/NumPy work runs outside the asyncio event loop.
        out = await asyncio.to_thread(apex_snapshot.evaluate, closed, now_ts=now_ts)
        # Entry timing must be checked AGAINST THE CLOCK AFTER analysis, not only
        # against the broker timestamp captured before pandas/indicator work began.
        # Otherwise a slow calculation can publish a signal whose entry window
        # expired while the analysis was running.
        analysis_elapsed = max(0.0, time.perf_counter() - started)
        effective_broker_now = float(now_ts) + analysis_elapsed
        entry_deadline_value = out.get("entry_deadline_ts")
        if out.get("signal") in ("CALL", "PUT") and entry_deadline_value is None:
            out.update(signal="WAIT", score=0, confidence=0, win_probability=None,
                       probability_label="NO SYNCHRONIZED ENTRY DEADLINE",
                       entry_window="UNKNOWN",
                       reason="WAIT: broker candle timestamp is missing; entry timing cannot be verified.")
        elif out.get("signal") in ("CALL", "PUT") and effective_broker_now >= float(entry_deadline_value):
            out.update(signal="WAIT", score=0, confidence=0, win_probability=None,
                       probability_label="EXPIRED ENTRY WINDOW",
                       entry_window="LATE",
                       reason="WAIT: the live-feed entry deadline elapsed during analysis; press Generate for a fresh signal.",
                       entry_age_seconds=round(max(0.0, effective_broker_now -
                           (float(entry_deadline_value) - 0.5 * cfg_snapshot.tf_seconds)), 2))
        if out.get("signal") in ("CALL", "PUT") and entry_price is None:
            out.update(signal="WAIT", score=0, confidence=0, win_probability=None,
                       probability_label="NO LIVE ENTRY PRICE",
                       reason="WAIT: no current real broker tick price; waiting for a live quote")
        if out.get("signal") in ("CALL", "PUT") and out.get("entry_window") == "LATE":
            out.update(signal="WAIT", score=0, confidence=0, win_probability=None,
                       probability_label="EXPIRED ENTRY WINDOW",
                       reason="WAIT: APEX analysis finished outside the live-feed entry window; wait for a fresh Generate.")
        generated_at = time.time()
        entry_deadline = float(entry_deadline_value) if entry_deadline_value is not None else float(now_ts)
        remaining = max(0.0, entry_deadline - effective_broker_now)
        out.update({
            "generation_id": gid, "generated_at": generated_at, "broker_now_ts": float(now_ts),
            "entry_price": entry_price, "valid_until": entry_deadline,
            "valid_until_wall": generated_at + remaining,
            "compute_ms": round((time.perf_counter() - started) * 1000.0, 3),
            "asset": asset, "timeframe": timeframe,
            "entry_age_seconds": out.get("entry_age_seconds"),
            "entry_window": out.get("entry_window", "UNKNOWN"),
            "expiry_seconds": cfg_snapshot.expiry_bars * cfg_snapshot.tf_seconds,
            "closed_candles": len(closed), "automatic_execution": False, "mode": "SIGNAL_ONLY",
        })
        if legacy_engine is not None:
            out["legacy_engine"] = legacy_engine
        if diagnostics is not None:
            out["background_diagnostics"] = diagnostics
        if record_signal and out.get("signal") in ("CALL", "PUT"):
            p_side = out.get("win_probability")
            p = (float(p_side) / 100.0) if p_side is not None else None
            validated = bool(out.get("validated", False))
            with self._connect() as con:
                con.execute("""INSERT INTO apex_signals
                    (generation_id,asset,timeframe,side,score,p,entry_price,entry_time,
                     expiry_seconds,model_validated,model_calibrated,probability_label)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (gid, asset, timeframe, out.get("signal"), out.get("score"), p,
                     float(entry_price), float(now_ts), out["expiry_seconds"],
                     int(validated), int(bool(out.get("calibrated"))), out.get("probability_label")))
        return out

    def start_training(self, asset=None, timeframe=None):
        asset, timeframe = asset or self.asset, timeframe or self.timeframe
        cfg_snapshot = replace(self.cfg)
        with self._training_lock:
            if self._training_thread and self._training_thread.is_alive():
                return {"started": False, "status": "ALREADY RUNNING", **self.training}
            self.training.update(running=True, status="TRAINING", error=None)
            self._training_thread = threading.Thread(
                target=self._train_worker, args=(asset, timeframe, cfg_snapshot), daemon=True)
            self._training_thread.start()
        return {"started": True, **self.training}

    def _train_worker(self, asset, timeframe, cfg_snapshot):
        try:
            with self._connect() as con:
                df = pd.read_sql_query("""SELECT ts,open,high,low,close FROM candles
                    WHERE asset=? AND timeframe=? ORDER BY ts""", con, params=(asset, timeframe))
            self.training["n_candles"] = len(df)
            # Purged walk-forward validation requires a substantial real-candle
            # history. A short archive is a normal warm-up state, not a model
            # crash; keep APEX explicitly uncalibrated until enough data exists.
            if len(df) < 1500:
                self.training.update(running=False,
                    status=f"INSUFFICIENT HISTORY • {len(df)}/1500 REAL CANDLES",
                    error=None, validation={}, n_candles=len(df))
                return
            model, _validation_table, _calibration_table = train_apex(df, cfg_snapshot)
            validation = model.validation
            path = self._model_path(asset, timeframe)
            model.save(path)
            if asset == self.asset and timeframe == self.timeframe and cfg_snapshot.tf_seconds == self.cfg.tf_seconds:
                self.model = model
                self.apex = Apex(self.cfg, model)
            self.training.update(running=False, status="TRAINED", error=None,
                                 validation=validation, n_candles=len(df), model_path=path)
        except Exception as exc:
            self.training.update(running=False, status="TRAINING FAILED",
                                 error=f"{type(exc).__name__}: {exc}",
                                 n_candles=self.count_candles(asset, timeframe))

    def status(self):
        return {**self.training, "running": bool(self.training.get("running")),
                "n_candles": self.count_candles(),
                "validation": (self.model.validation if self.model else self.training.get("validation", {})),
                "model_loaded": self.model is not None, "model_path": self._model_path(self.asset, self.timeframe)}

    def stats(self):
        be = 1.0 / (1.0 + self.payout)
        result = {}
        with self._connect() as con:
            for validated, label in ((1, "validated"), (0, "not_validated")):
                rows = con.execute("""SELECT outcome FROM apex_signals
                    WHERE outcome IS NOT NULL AND model_validated=?""", (validated,)).fetchall()
                n = len(rows); wins = sum(int(r["outcome"]) for r in rows)
                lo, hi = wilson(wins, n)
                result[label] = {"wins": wins, "trades": n,
                    "win_rate": wins / n if n else None,
                    "wilson_95_low": lo if n else None, "wilson_95_high": hi if n else None,
                    "break_even": be, "payout": self.payout}
        return result
