import asyncio
import logging
import json
import time
import threading
import math
import os
import sqlite3
from tick_features import TickFeatureTracker
import pandas as pd
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from config import APP_NAME, TIMEFRAMES, ASSETS, WS_URL, AUTH_JSON, DEFAULT_ASSET, DEFAULT_TIMEFRAME
from candles import CandleBuilder
from pocket_feed import PocketOptionFeed
from indicators import calculate, calculate_future_sight
from engine import DMCSignalEngine
from momentum_persistence import MomentumPersistence
from di_fractal_filter import DIFractalFilter, build_events, label_events
from feature_lab import DanteFeatureLab
from apex_runtime import ApexRuntime, expire_generated
from duration_engine import estimate_continuation_duration
import continuation_engine
import fast_fractal
import research_store
from strategy_intelligence_agent import StrategyIntelligenceAgent

logging.basicConfig(level=logging.INFO)
app = FastAPI(title=APP_NAME)
FRACTAL_MAX_AGE = int(os.getenv("FRACTAL_MAX_AGE", "4"))
tick_tracker = TickFeatureTracker()
SIGNALS_DB = os.getenv("SIGNALS_DB", "signals.db")
ENGINE_MODE = os.getenv("ENGINE", "apex").strip().lower()
if ENGINE_MODE not in ("apex", "legacy"):
    ENGINE_MODE = "apex"
apex_runtime = ApexRuntime(SIGNALS_DB, payout=0.85)
latest_broker_tick_ts = 0.0
_db_lock = threading.Lock()
_last_persisted_candle = None
_last_logged_signal_key = None
_closed_tick_feature_snapshot = None
_closed_tick_feature_ts = None

def _init_signals_db():
    with sqlite3.connect(SIGNALS_DB) as con:
        con.execute("""CREATE TABLE IF NOT EXISTS signal_outcomes (
            event_key TEXT PRIMARY KEY, created_at REAL NOT NULL, asset TEXT, timeframe TEXT,
            candle_ts INTEGER, signal TEXT, gate_reason TEXT, reason TEXT,
            indicators_json TEXT, tick_features_json TEXT,
            outcome INTEGER, resolved_at REAL)""")
        columns = {row[1] for row in con.execute("PRAGMA table_info(signal_outcomes)")}
        if "outcome" not in columns:
            con.execute("ALTER TABLE signal_outcomes ADD COLUMN outcome INTEGER")
        if "resolved_at" not in columns:
            con.execute("ALTER TABLE signal_outcomes ADD COLUMN resolved_at REAL")
        con.execute("""CREATE TABLE IF NOT EXISTS candle_features (
            candle_ts INTEGER NOT NULL, asset TEXT NOT NULL, timeframe TEXT NOT NULL,
            open REAL NOT NULL, close REAL NOT NULL, features_json TEXT NOT NULL,
            PRIMARY KEY(candle_ts, asset, timeframe))""")

_init_signals_db()

state = {
    "asset": DEFAULT_ASSET,
    "timeframe": DEFAULT_TIMEFRAME,
    "price": None,
    "last_tick": 0,
    "signal": {"signal": "WAIT", "confidence": 0, "reason": "Waiting for live feed"},
    "indicators": {},
    "persistence": {"trigger": False, "direction": None, "mpi": None, "regime_hit_rate": None, "take": False, "components": None},
    "advanced_features": {},
    "advanced_features_candle_ts": None,
    "di_fractal_ai": {"trigger": False, "direction": None, "p_continue": None,
                      "take": False, "status": "WAITING FOR REAL CANDLE HISTORY",
                      "events": 0, "trained": False},
    "generated": None,
    "background_diagnostics": {"updated_at": None, "persistence": {}, "di_fractal_ai": {}, "advanced_features": {}},
    "background_diagnostics_candle_ts": None,
}
def candle_capacity(tf_seconds):
    # Aroon stays fixed at period 5; OsMA scales from its 1m baseline.
    scale = max(1.0, float(tf_seconds)) / 60.0
    aroon_period = 5
    osma_fast = max(2, int(10 * scale + 0.5))
    osma_slow = max(osma_fast + 1, int(20 * scale + 0.5))
    osma_signal = max(2, int(10 * scale + 0.5))
    required = max(25, aroon_period + 1, osma_slow + osma_signal + 5)
    # Retain more real history for resolved MPI setups.
    return max(500, required + 50)

# Keep the full broker history window available to the fresh Generate pass.
# Pocket Option history requests ask for up to 5,000 real candles.
builder = CandleBuilder(TIMEFRAMES.get(DEFAULT_TIMEFRAME, 10),
                        max(5000, candle_capacity(TIMEFRAMES.get(DEFAULT_TIMEFRAME, 10))))
di_fractal_builder = CandleBuilder(TIMEFRAMES.get(DEFAULT_TIMEFRAME, 10), 5000)
engine = DMCSignalEngine()
USE_PERSISTENCE_GATE = os.getenv("USE_PERSISTENCE_GATE", "false").strip().lower() in ("1", "true", "yes", "on")
persistence_model = MomentumPersistence(expiry=2, di_period=14, adx_smooth=7, fractal_window=3,
                                         mpi_threshold=60.0, regime_min=0.50, lookback=30)
feature_lab = DanteFeatureLab()
# Trained only from real, completed broker candles. The model is retrained
# after 20 new closed candles and remains in memory for this service process.
di_fractal_model = None
di_fractal_last_train_ts = None
di_fractal_last_attempt_ts = None
di_fractal_last_train_key = None
di_fractal_status = "WAITING FOR REAL CANDLE HISTORY"
feed = None
feed_task = None
refresh_event = None
refresh_task = None
generation_history_event = None
broker_assets = {}

def flatten_catalog(obj):
    """Extract broker symbols from list, dict, JSON-string, or binary catalog payloads."""
    found = set()
    ignored = {"forex", "currency", "currencies", "crypto", "cryptocurrency",
               "commodities", "stocks", "indices", "otc", "assets", "symbols",
               "data", "result", "success", "name", "symbol", "ticker",
               "asset", "active_name", "active", "instrument", "category"}
    if isinstance(obj, (bytes, bytearray)):
        try:
            obj = obj.decode("utf-8")
        except UnicodeDecodeError:
            return []
    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except (TypeError, ValueError):
            obj = [obj]

    def add(value, from_name=False):
        if not isinstance(value, str):
            return
        s = value.strip().lstrip("#")
        if not s:
            return
        upper = s.upper()
        otc = upper.endswith(" OTC") or upper.endswith("_OTC")
        base = upper[:-4].strip() if upper.endswith("_OTC") or upper.endswith(" OTC") else upper
        compact = "".join(ch for ch in base if ch.isalpha())
        if from_name and len(compact) == 6 and base not in ignored:
            s = compact + ("_otc" if otc else "")
        low = s.lower()
        if (2 <= len(s) <= 32 and low not in ignored and
            any(ch.isalpha() for ch in s) and " " not in s and
            all(ch.isalnum() or ch in "_-./" for ch in s)):
            found.add(s)

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                key = str(k).strip()
                lk = key.lower()
                if lk in ("name", "symbol", "ticker", "asset", "active_name",
                          "active", "instrument", "asset_name", "assetname",
                          "displayname", "display_name"):
                    add(v, from_name=True)
                if any(ch.isalpha() for ch in key) and lk not in ignored:
                    add(key)
                walk(v)
        elif isinstance(x, (list, tuple)):
            # Pocket Option updateAssets rows are positional records:
            # [id, "#SYMBOL", display name, category, ...].
            # Treat only field 1 as the tradable symbol; the other strings
            # are labels/categories, not independent market symbols.
            if (len(x) >= 3 and isinstance(x[0], (int, float))
                    and isinstance(x[1], str)):
                add(x[1])
                return
            for v in x:
                if isinstance(v, str):
                    add(v)
                else:
                    walk(v)
    walk(obj)
    return sorted(found)

def asset_groups(names):
    groups = {"Forex": [], "Forex OTC": [], "Commodities": [],
              "Commodities OTC": [], "Crypto": [], "Crypto OTC": [],
              "Stocks": [], "Stocks OTC": [], "Indices": [], "Indices OTC": [],
              "Other": []}
    crypto = ("BTC", "ETH", "LTC", "XRP", "BCH", "DOGE", "ADA", "SOL",
              "DOT", "LINK", "AVAX", "BNB", "TRX", "TON", "SHIB")
    commodities = ("XAU", "XAG", "GOLD", "SILVER", "OIL", "WTI", "BRENT", "NATGAS")
    indices = ("US30", "US100", "NAS", "SPX", "SP500", "GER", "DAX",
               "UK100", "FTSE", "JPN", "JP225", "CAC", "AUS200", "HK")
    stocks = {"AAPL", "MSFT", "AMZN", "TSLA", "GOOGL", "META", "NFLX",
              "NVDA", "VISA", "BA", "AMD", "INTC", "PFE", "COIN", "BABA",
              "MCD", "PYPL", "CSCO", "JPM", "JNJ", "XOM", "GME", "PLTR"}
    for raw in sorted(set(names)):
        s = str(raw).lstrip("#")
        u = s.upper()
        otc = u.endswith("_OTC")
        base = u[:-4] if otc else u
        if any(x in base for x in crypto):
            group = "Crypto OTC" if otc else "Crypto"
        elif any(x in base for x in commodities):
            group = "Commodities OTC" if otc else "Commodities"
        elif base in stocks or base.replace("_", "") in stocks:
            group = "Stocks OTC" if otc else "Stocks"
        elif any(x in base for x in indices):
            group = "Indices OTC" if otc else "Indices"
        elif len(base) == 6 and base.isalpha():
            group = "Forex OTC" if otc else "Forex"
        else:
            group = "Other"
        groups[group].append(s)
    return {k: v for k, v in groups.items() if v}

def on_assets(payload):
    global broker_assets
    names = flatten_catalog(payload)
    if names:
        broker_assets = {x: True for x in names}
        log = logging.getLogger("dmc.assets")
        log.warning("Pocket Option broker catalog received: %d symbols", len(names))

def request_refresh():
    # Keep websocket callbacks lightweight; heavy indicator work runs off the event loop.
    if refresh_event is not None:
        refresh_event.set()

def on_history(items):
    loaded = builder.load_candles(items)
    di_fractal_builder.load_candles(items)
    if loaded:
        request_refresh()


def on_history_asset(asset, items, period=None):
    # Reject delayed history for a market or period that is no longer selected.
    incoming = str(asset or "").strip().lstrip("#").lower()
    selected = str(state["asset"] or "").strip().lstrip("#").lower()
    if incoming != selected:
        logging.getLogger("dmc.feed").warning("Discarded stale history for %s; selected market is %s", asset, state["asset"])
        return
    expected_period = int(TIMEFRAMES[state["timeframe"]])
    raw_period = period if period is not None else (feed.period if feed is not None else expected_period)
    try:
        supplied_period = int(str(raw_period).lower().removesuffix("s"))
    except (TypeError, ValueError):
        supplied_period = int(feed.period) if feed is not None else -1
    if supplied_period != expected_period or (feed is not None and int(feed.period) != expected_period):
        logging.getLogger("dmc.feed").warning("Discarded stale history period=%s; selected period=%s", raw_period, expected_period)
        return
    on_history(items)
    if items and generation_history_event is not None:
        generation_history_event.set()

def on_tick(asset, price, ts):
    global _closed_tick_feature_snapshot, _closed_tick_feature_ts, latest_broker_tick_ts
    # Normalize broker symbols consistently before matching the active market.
    incoming = str(asset or "").strip().lstrip("#").lower()
    selected = str(state["asset"] or "").strip().lstrip("#").lower()
    if not incoming or incoming != selected:
        return
    # Normalize and reject out-of-order broker ticks before changing price,
    # candle state, or the clock used by APEX entry timing.
    try:
        tick_ts = float(ts) if ts is not None else time.time()
        if tick_ts > 10_000_000_000:
            tick_ts /= 1000.0
    except (TypeError, ValueError):
        tick_ts = time.time()
    if latest_broker_tick_ts and tick_ts < latest_broker_tick_ts:
        logging.getLogger("dmc.feed").debug(
            "Discarded out-of-order tick ts=%s; latest broker ts=%s",
            tick_ts, latest_broker_tick_ts)
        return
    # Freeze the websocket-only feature vector from the final observed tick of
    # the previous candle before incorporating the first tick of the new bar.
    before = builder.snapshot()
    if before:
        incoming_bucket = int(tick_ts // TIMEFRAMES[state["timeframe"]]) * TIMEFRAMES[state["timeframe"]]
        if incoming_bucket > int(before[-1].get("ts", 0)):
            _closed_tick_feature_snapshot = tick_tracker.snapshot()
            _closed_tick_feature_ts = int(before[-1].get("ts", 0))
    state["price"] = price
    state["last_tick"] = time.time()
    latest_broker_tick_ts = tick_ts
    tick_tracker.update(price, state["last_tick"])
    builder.update(price, ts)
    di_fractal_builder.update(price, ts)
    request_refresh()

def _evaluate_persistence_uncached(snapshot=None):
    # Reuse the exact candle snapshot used by refresh() so MPI and the
    # indicator engine cannot report values from different ticks.
    snapshot = builder.snapshot() if snapshot is None else snapshot
    # Use broker candle timestamps first; if timestamp alignment yields no
    # closed bars, fall back to the ordered history excluding its newest bucket.
    # This prevents a broker timestamp/timeframe offset from silently feeding
    # an empty frame (which made every MPI component display 0%).
    seconds = TIMEFRAMES[state["timeframe"]]
    now_bucket = int(time.time() // seconds) * seconds
    closed = [x for x in snapshot
              if int(x.get("ts", 0)) + seconds <= now_bucket]
    if not closed and len(snapshot) > 1:
        closed = snapshot[:-1]
        logging.getLogger("dmc.persistence").debug(
            "MPI timestamp fallback used: snapshot=%d closed=%d timeframe=%s latest_ts=%s now_bucket=%s",
            len(snapshot), len(closed), seconds, snapshot[-1].get("ts"), now_bucket)
    frame = pd.DataFrame(closed, columns=["open", "high", "low", "close"]).astype(float).reset_index(drop=True)
    try:
        # The confirmed/setup test remains based on CLOSED candles, but the
        # displayed continuation score also reads the currently forming real
        # broker candle so MPI responds to live ticks instead of stepping only
        # once per completed timeframe candle.
        result = persistence_model.evaluate_latest(frame)
        live_frame = pd.DataFrame(snapshot, columns=["open", "high", "low", "close"]).astype(float).reset_index(drop=True)
        live_result = persistence_model.evaluate_latest(live_frame) if len(live_frame) else result
        closed_direction = result.get("direction")
        live_mpi = float(live_result.get("mpi") or 0.0)
        live_direction = live_result.get("direction") or closed_direction
        result["mpi"] = round(max(0.0, min(100.0, live_mpi)), 1)
        result["components"] = live_result.get("components") or result.get("components")
        result["direction"] = live_direction
        # Never let a forming candle create a confirmed trigger. The gate can
        # only pass when the closed-candle setup is confirmed and live MPI agrees.
        result["take"] = bool(
            result.get("trigger") and live_direction == closed_direction
            and live_mpi >= persistence_model.mpi_threshold
            and (result.get("regime_hit_rate") is None
                 or result.get("regime_hit_rate") >= persistence_model.regime_min)
        )
        result["live_preview"] = True
        base_status = result.get("status", "")
        if result.get("trigger"):
            result["status"] = "TRIGGER READY"
        elif len(frame) == 0 or "WARM-UP" in base_status or "NO CLOSED CANDLES" in base_status:
            result["status"] = base_status
        else:
            result["status"] = "NO NEW DI + FRACTAL SETUP • " + base_status
        result["gate_enabled"] = USE_PERSISTENCE_GATE
        result["closed_candles_used"] = len(frame)
        return result
    except Exception as exc:
        logging.getLogger("dmc.persistence").exception("MPI evaluation failed")
        return {"trigger": False, "direction": None, "mpi": None,
                "regime_hit_rate": None, "take": False, "components": None,
                "status": f"MPI ERROR • {type(exc).__name__}: {exc}",
                "gate_enabled": USE_PERSISTENCE_GATE}


_mpi_cache_key = None
_mpi_cache_value = None

def evaluate_persistence(snapshot=None):
    global _mpi_cache_key, _mpi_cache_value
    snap = builder.snapshot() if snapshot is None else snapshot
    seconds = TIMEFRAMES[state["timeframe"]]
    now_ts = latest_broker_tick_ts or time.time()
    from apex_indicator import drop_forming
    closed = drop_forming(snap, seconds, now_ts)
    key = (state["asset"], state["timeframe"], int(closed[-1].get("ts", 0)) if closed else 0, len(closed))
    if key == _mpi_cache_key and _mpi_cache_value is not None:
        return dict(_mpi_cache_value)
    result = _evaluate_persistence_uncached(snap)
    _mpi_cache_key, _mpi_cache_value = key, dict(result)
    return result


def _evaluate_di_fractal_ai_uncached(snapshot):
    global di_fractal_model, di_fractal_last_train_ts, di_fractal_last_attempt_ts, di_fractal_last_train_key, di_fractal_status
    seconds = TIMEFRAMES[state["timeframe"]]
    now_bucket = int(time.time() // seconds) * seconds
    closed = [x for x in snapshot if int(x.get("ts", 0)) + seconds <= now_bucket]
    if not closed and len(snapshot) > 1:
        closed = snapshot[:-1]
    # Quick start from 20 real closed candles; training has a separate threshold.
    if len(closed) < 20:
        di_fractal_status = f"QUICK START WARM-UP • {len(closed)}/20 CLOSED REAL CANDLES"
        return {"trigger": False, "direction": None, "p_continue": None, "take": False,
                "status": di_fractal_status, "events": 0, "trained": False, "provisional": False}
    frame = pd.DataFrame(closed, columns=["open", "high", "low", "close"]).astype(float).reset_index(drop=True)
    latest_ts = int(closed[-1].get("ts", 0))
    train_key = (state["asset"], state["timeframe"])
    needs_training = (di_fractal_model is None or di_fractal_last_train_key != train_key
                      or di_fractal_last_train_ts is None
                      or latest_ts - di_fractal_last_train_ts >= 20 * seconds)
    retry_due = (di_fractal_last_attempt_ts is None
                 or latest_ts - di_fractal_last_attempt_ts >= 20 * seconds)
    events = label_events(frame, build_events(frame, 14, 3, adx_smooth=7), 2)
    if needs_training and retry_due:
        di_fractal_last_attempt_ts = latest_ts
        try:
            if len(events) >= 60:
                candidate = DIFractalFilter(di_period=14, fractal_window=3, expiry=2,
                                            payout=0.85, threshold=0.58, adx_smooth=7)
                candidate.fit(frame, verbose=False)
                di_fractal_model = candidate
                di_fractal_last_train_ts = latest_ts
                di_fractal_last_train_key = train_key
                di_fractal_status = f"TRAINED • {len(events)} RESOLVED REAL EVENTS"
            else:
                di_fractal_status = (f"QUICK START • {len(events)}/60 RESOLVED EVENTS • "
                                     "PROVISIONAL LIVE READ • TRAINING CONTINUES ON REAL CANDLES")
        except Exception as exc:
            logging.getLogger("dmc.di_fractal_ai").exception("DI Fractal AI training failed")
            di_fractal_status = f"TRAINING ERROR • {type(exc).__name__}: {exc}"
    if di_fractal_model is not None and di_fractal_last_train_key == train_key:
        try:
            verdict = di_fractal_model.evaluate_latest(frame.tail(500).reset_index(drop=True))
            verdict["events"] = int(di_fractal_model.meta.get("events", len(events)))
            verdict["trained"] = True
            verdict["provisional"] = False
            verdict["status"] = (f"{di_fractal_status} • {verdict.get('direction') or 'NO NEW SETUP'}"
                                 if verdict.get("trigger") else f"{di_fractal_status} • NO NEW CONFIRMED SETUP")
            return verdict
        except Exception as exc:
            logging.getLogger("dmc.di_fractal_ai").exception("DI Fractal AI scoring failed")
            di_fractal_status = f"SCORING ERROR • {type(exc).__name__}: {exc}"
    # Until 60 resolved events exist, provide a bounded, explicitly provisional preview.
    try:
        live_events = build_events(frame, 14, 3, adx_smooth=7)
        if len(live_events) == 0 or int(live_events.index[-1]) != len(frame) - 1:
            return {"trigger": False, "direction": None, "p_continue": None, "take": False,
                    "status": f"{di_fractal_status} • WAITING FOR A FRESH CONFIRMED DI + FRACTAL SETUP",
                    "events": int(len(events)), "trained": False, "provisional": True}
        row = live_events.iloc[-1]
        spread = math.tanh(float(row["spread"]) / 20.0)
        slope = math.tanh(float(row["spread_slope"]) / 8.0)
        momentum = math.tanh((float(row["willr_mom"]) + float(row["power_mom"])) / 2.0)
        body = math.tanh(float(row["body"]))
        evidence = 0.30 * spread + 0.25 * slope + 0.20 * momentum + 0.15 * body + 0.10
        probability = max(0.50, min(0.75, 0.50 + 0.25 * evidence))
        direction = "CALL" if int(row["dir"]) > 0 else "PUT"
        return {"trigger": True, "direction": direction, "p_continue": round(probability, 4),
                "take": probability >= 0.62,
                "status": f"{di_fractal_status} • PROVISIONAL HEURISTIC • NOT TRAINED",
                "events": int(len(events)), "trained": False, "provisional": True}
    except Exception as exc:
        logging.getLogger("dmc.di_fractal_ai").exception("DI Fractal AI preview failed")
        return {"trigger": False, "direction": None, "p_continue": None, "take": False,
                "status": f"PREVIEW ERROR • {type(exc).__name__}: {exc}",
                "events": int(len(events)), "trained": False, "provisional": True}


# DI Fractal AI is based on completed broker candles. Cache its expensive
# event-labeling/training/scoring pass until the next completed candle arrives;
# live tick refreshes still update the main Dante engine immediately.
_di_fractal_cache_key = None
_di_fractal_cache_value = None

def evaluate_di_fractal_ai(snapshot):
    global _di_fractal_cache_key, _di_fractal_cache_value
    seconds = TIMEFRAMES[state["timeframe"]]
    now_bucket = int(time.time() // seconds) * seconds
    closed = [x for x in snapshot if int(x.get("ts", 0)) + seconds <= now_bucket]
    if not closed and len(snapshot) > 1:
        closed = snapshot[:-1]
    latest_ts = int(closed[-1].get("ts", 0)) if closed else 0
    key = (state["asset"], state["timeframe"], latest_ts, len(closed))
    if key == _di_fractal_cache_key and _di_fractal_cache_value is not None:
        return dict(_di_fractal_cache_value)
    result = _evaluate_di_fractal_ai_uncached(snapshot)
    _di_fractal_cache_key = key
    _di_fractal_cache_value = dict(result)
    return dict(result)


def _cache_background_diagnostics(snapshot, broker_now=None):
    seconds = TIMEFRAMES[state["timeframe"]]
    from apex_indicator import drop_forming
    closed = drop_forming(snapshot, seconds, broker_now or latest_broker_tick_ts or time.time())
    candle_ts = int(closed[-1].get("ts", 0)) if closed else 0
    if candle_ts != state.get("background_diagnostics_candle_ts"):
        state["background_diagnostics"] = {
            "updated_at": time.time(), "persistence": dict(state.get("persistence", {})),
            "di_fractal_ai": dict(state.get("di_fractal_ai", {})),
            "advanced_features": dict(state.get("advanced_features", {})),
        }
        state["background_diagnostics_candle_ts"] = candle_ts


def _persist_live_records(snapshot, gate_reasons=None):
    """Persist one signal/outcome diagnostic per live candle and closed-candle feature row."""
    global _last_persisted_candle, _last_logged_signal_key
    if not snapshot:
        return
    tick = tick_tracker.snapshot()
    values = state.get("indicators", {})
    latest_ts = int(snapshot[-1].get("ts", 0))
    event_key = f"{state['asset']}|{state['timeframe']}|{latest_ts}"
    try:
        with _db_lock, sqlite3.connect(SIGNALS_DB) as con:
            if event_key != _last_logged_signal_key:
                con.execute(
                    "INSERT OR IGNORE INTO signal_outcomes VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (event_key, time.time(), state["asset"], state["timeframe"], latest_ts,
                     state.get("signal", {}).get("signal", "WAIT"),
                     " • ".join(gate_reasons or []),
                     state.get("signal", {}).get("reason", ""),
                     json.dumps(values, default=str), json.dumps(tick, default=str),
                     None, None))
                _last_logged_signal_key = event_key
            # On the first tick of a new bar, snapshot[:-1] contains the most
            # recently closed broker candle. Calculate its indicator vector
            # from real candles only; tick fields are websocket-only.
            if len(snapshot) > 1:
                closed = snapshot[:-1]
                candle = closed[-1]
                candle_ts = int(candle.get("ts", 0))
                candle_key = (state["asset"], state["timeframe"], candle_ts)
                if candle_key != _last_persisted_candle:
                    closed_result = calculate(closed, TIMEFRAMES[state["timeframe"]])
                    feature_values = dict(closed_result.get("values", {}))
                    candle_tick_features = (
                        _closed_tick_feature_snapshot
                        if _closed_tick_feature_ts == candle_ts and _closed_tick_feature_snapshot is not None
                        else tick
                    )
                    feature_values.update(candle_tick_features)
                    if closed_result.get("ready"):
                        con.execute(
                            "INSERT OR IGNORE INTO candle_features "
                            "(candle_ts,asset,timeframe,open,close,features_json) VALUES (?,?,?,?,?,?)",
                            (candle_ts, state["asset"], state["timeframe"],
                             float(candle.get("open", 0)), float(candle.get("close", 0)),
                             json.dumps(feature_values, default=str)))
                        research_store.persist_candle(
                            state["asset"], state["timeframe"], candle_ts,
                            float(candle.get("open", 0)), float(candle.get("high", 0)),
                            float(candle.get("low", 0)), float(candle.get("close", 0)),
                            feature_values, state.get("signal", {}))
                    _last_persisted_candle = candle_key
            # Resolve previously logged signals only after the i+2 closed
            # candle exists; label is close[i+2] > open[i+1].
            pending = con.execute(
                "SELECT event_key,candle_ts FROM signal_outcomes "
                "WHERE asset=? AND timeframe=? AND outcome IS NULL",
                (state["asset"], state["timeframe"])).fetchall()
            for event_key, signal_ts in pending:
                sequence = con.execute(
                    "SELECT candle_ts,open,close FROM candle_features "
                    "WHERE asset=? AND timeframe=? AND candle_ts>=? "
                    "ORDER BY candle_ts LIMIT 3",
                    (state["asset"], state["timeframe"], signal_ts)).fetchall()
                if len(sequence) == 3 and int(sequence[0][0]) == int(signal_ts):
                    outcome = int(float(sequence[2][2]) > float(sequence[1][1]))
                    con.execute(
                        "UPDATE signal_outcomes SET outcome=?,resolved_at=? WHERE event_key=?",
                        (outcome, time.time(), event_key))
    except Exception:
        logging.getLogger("dmc.database").exception("Could not persist signal/candle features")


def _refresh_unlocked():
    # One immutable snapshot per refresh keeps all displayed scores aligned.
    # One immutable real-candle snapshot is shared by every engine in this refresh.
    snapshot = builder.snapshot()
    apex_snapshot = snapshot
    broker_now = latest_broker_tick_ts or time.time()
    try:
        from apex_indicator import drop_forming
        closed_for_apex = drop_forming(apex_snapshot, TIMEFRAMES[state["timeframe"]], broker_now)
        if not closed_for_apex and len(apex_snapshot) > 1:
            closed_for_apex = apex_snapshot[:-1]
        apex_runtime.persist_closed_candles(closed_for_apex, state["asset"], state["timeframe"])
        if state.get("price") is not None:
            apex_runtime.resolve_outcomes(broker_now, float(state["price"]), state["asset"], state["timeframe"])
    except Exception:
        logging.getLogger("dmc.apex").exception("APEX candle/outcome persistence failed")
    result = calculate(snapshot, TIMEFRAMES[state["timeframe"]])
    if result.get("ready"):
        state["indicators"] = result["values"]
        state["persistence"] = evaluate_persistence(snapshot)
        result["values"]["di_fractal_ai"] = evaluate_di_fractal_ai(snapshot)
        state["di_fractal_ai"] = result["values"]["di_fractal_ai"]
        evaluated = engine.evaluate(result, state["persistence"])
        state["signal"] = evaluated if isinstance(evaluated, dict) else {
            "signal": "WAIT", "score": 0, "confidence": 0,
            "reason": "Signal engine returned no result; waiting for next update",
            "votes": [], "automatic_execution": False, "mode": "SIGNAL_ONLY",
        }
        state["signal"]["momentum_persistence"] = state["persistence"]
        # Volatility/chop safety gate: this only converts a signal to WAIT.
        bbw_change = state["indicators"].get("bbw_change_5_pct")
        squeezed = bool(state["indicators"].get("bollinger_squeeze"))
        poor_quality = state["signal"].get("candle_quality") == "POOR"
        gate_reasons = []
        if bbw_change is not None and float(bbw_change) < -20.0 and squeezed:
            gate_reasons.append(f"BBW contraction {float(bbw_change):.1f}% with Bollinger squeeze")
        if poor_quality:
            gate_reasons.append("CANDLE QUALITY POOR")
        state["signal"]["volatility_chop_gate"] = "BLOCKED" if gate_reasons else "CLEAR"
        state["signal"]["volatility_chop_gate_reason"] = " • ".join(gate_reasons)
        if gate_reasons and state["signal"].get("signal") in ("CALL", "PUT"):
            state["signal"]["signal"] = "WAIT"
            state["signal"]["reason"] = "WAIT: volatility/chop gate • " + " • ".join(gate_reasons)
        # Optional gate is OFF by default and may only confirm the existing direction.
        if USE_PERSISTENCE_GATE and state["signal"].get("signal") in ("CALL", "PUT"):
            p = state["persistence"]
            if not (p.get("take") and p.get("direction") == state["signal"].get("signal")):
                old = state["signal"].get("reason", "")
                state["signal"]["signal"] = "WAIT"
                state["signal"]["reason"] = (
                    "WAIT: MPI persistence gate did not confirm the existing Dante signal. "
                    f"MPI={p.get('mpi')} • regime={p.get('regime_hit_rate')} • {old}"
                )
        latest_feature_ts = int(snapshot[-1].get("ts", 0)) if snapshot else 0
        if latest_feature_ts != state.get("advanced_features_candle_ts"):
            feature_values = dict(state.get("indicators", {}))
            feature_values["di_direction"] = state["signal"].get("di_direction", "WAIT")
            state["advanced_features"] = feature_lab.analyze(snapshot, feature_values, state["signal"], state["asset"], state["timeframe"])
            state["advanced_features_candle_ts"] = latest_feature_ts
        state["signal"]["advanced_features"] = state["advanced_features"]
        _cache_background_diagnostics(di_fractal_builder.snapshot(), broker_now)
        _persist_live_records(snapshot, gate_reasons)
    else:
        # Keep the selected timeframe's exact Aroon/OsMA settings visible while
        # real broker history is warming up; never substitute shorter periods.
        state["indicators"] = result.get("values", {})
        state["persistence"] = evaluate_persistence(snapshot)
        state["signal"] = {"signal": "WAIT", "score": 0, "confidence": 0,
                           "reason": result.get("reason", "Waiting for candle history"), "votes": [],
                           "automatic_execution": False, "mode": "SIGNAL_ONLY"}
        latest_feature_ts = int(snapshot[-1].get("ts", 0)) if snapshot else 0
        if latest_feature_ts != state.get("advanced_features_candle_ts"):
            state["advanced_features"] = feature_lab.analyze(snapshot, state["indicators"], state["signal"], state["asset"], state["timeframe"])
            state["advanced_features_candle_ts"] = latest_feature_ts
        state["signal"]["advanced_features"] = state["advanced_features"]
        state["background_diagnostics"] = {"updated_at": time.time(), "persistence": dict(state.get("persistence", {})),
            "di_fractal_ai": dict(state.get("di_fractal_ai", {})), "advanced_features": dict(state.get("advanced_features", {}))}

# Serialize live-feed refreshes and button-triggered refreshes so an older
# background calculation cannot overwrite the result of a newer button press.
refresh_mutex = threading.Lock()
generate_in_progress = threading.Event()
generate_sequence = 0

def refresh():
    # A manual Generate request has priority over background tick refreshes.
    if generate_in_progress.is_set():
        return
    with refresh_mutex:
        if generate_in_progress.is_set():
            return
        _refresh_unlocked()

def _refresh_with_priority():
    with refresh_mutex:
        _refresh_unlocked()

@app.on_event("startup")
async def startup():
    global feed, feed_task, refresh_event, refresh_task, generation_history_event
    refresh_event = asyncio.Event()
    generation_history_event = asyncio.Event()
    apex_runtime.configure(state["asset"], state["timeframe"], TIMEFRAMES[state["timeframe"]])
    async def refresh_worker():
        while True:
            await refresh_event.wait()
            # Coalesce rapid ticks into one calculation instead of recalculating
            # on every websocket message and starving HTTP/page requests.
            await asyncio.sleep(0.25)
            refresh_event.clear()
            try:
                await asyncio.to_thread(refresh)
            except Exception:
                logging.getLogger("dmc.refresh").exception("Background refresh failed")
    refresh_task = asyncio.create_task(refresh_worker())
    feed = PocketOptionFeed(WS_URL, AUTH_JSON, on_tick, None,
                            asset=state["asset"], period=TIMEFRAMES[state["timeframe"]],
                            on_history_asset=on_history_asset, on_assets=on_assets)
    feed_task = asyncio.create_task(feed.run())

@app.on_event("shutdown")
async def shutdown():
    if feed:
        await feed.stop()
    for task in (feed_task, refresh_task):
        if task:
            task.cancel()

@app.get("/api/health")
async def health():
    age = time.time() - state["last_tick"] if state["last_tick"] else None
    return {
        "service": APP_NAME, "feed_connected": bool(feed and feed.connected),
        "authenticated": bool(feed and feed.authenticated), "last_tick_age": age,
        "auth_configured": bool(AUTH_JSON), "last_feed_error": feed.last_error if feed else "",
        "automatic_execution": False, "mode": "SIGNAL_ONLY",
    }

@app.get("/api/state")
async def api_state():
    generated = expire_generated(state.get("generated"), time.time()) or {}
    return {
        **state, "generated": generated or None, "candles": builder.snapshot()[-120:],
        "tick_features": tick_tracker.snapshot(),
        "automatic_execution": False, "mode": "SIGNAL_ONLY",
        "feed_connected": bool(feed and feed.connected),
    }

async def _generate_once():
    # Fast bounded snapshot refresh: request current real broker history, allow
    # a short response window, then freeze one canonical snapshot for every
    # indicator. Never wait indefinitely or fabricate candles.
    history_requested = bool(
        feed and feed.connected and feed.authenticated and generation_history_event is not None
    )
    history_received = False
    if history_requested:
        try:
            # Clear the prior response before issuing this request so an old
            # event cannot make this Generate believe fresh history arrived.
            generation_history_event.clear()
            request_accepted = await asyncio.wait_for(
                feed.request_history(), timeout=0.50
            )
            if request_accepted:
                response_wait = max(
                    0.10, min(1.00, float(os.getenv("DANTE_SNAPSHOT_HISTORY_WAIT_SECONDS", "0.65")))
                )
                try:
                    await asyncio.wait_for(
                        generation_history_event.wait(), timeout=response_wait
                    )
                    history_received = True
                except asyncio.TimeoutError:
                    logging.getLogger("dmc.generate").info(
                        "Snapshot history wait expired after %.2fs; using latest live real-candle buffer",
                        response_wait,
                    )
            else:
                logging.getLogger("dmc.generate").warning(
                    "Broker did not accept the fresh snapshot history request"
                )
        except asyncio.TimeoutError:
            logging.getLogger("dmc.generate").warning(
                "Broker history request send timed out; using latest live real-candle buffer"
            )
        except Exception:
            logging.getLogger("dmc.generate").exception(
                "Fresh broker history request failed; using latest live real-candle buffer"
            )

    # Prepare one fresh, canonical real-candle snapshot for BOTH APEX and the
    # legacy indicator stack. The chart/archive builder can contain the broker
    # history even when the short live builder is temporarily empty after a
    # market/timeframe switch; merge by timestamp rather than reporting 0 bars.
    def prepare_generation_inputs():
        global _mpi_cache_key, _mpi_cache_value, _di_fractal_cache_key, _di_fractal_cache_value
        with refresh_mutex:
            # A button press is an explicit request for a full fresh pass.
            # Invalidate per-candle memoization so diagnostics and feature
            # analysis are recomputed even when no new candle has closed.
            _mpi_cache_key = _mpi_cache_value = None
            # DI-fractal event labeling/training is candle-based, not button-based.
            # Keep its completed-candle cache across repeated Generate presses;
            # it refreshes automatically when a new real candle closes.
            state["advanced_features_candle_ts"] = None
            state["background_diagnostics_candle_ts"] = None
            live_rows = builder.snapshot()
            archive_rows = di_fractal_builder.snapshot()
            merged = {}
            for row in (archive_rows + live_rows):
                try:
                    stamp = float(row.get("ts", row.get("timestamp", row.get("time", 0))))
                    if stamp > 10_000_000_000:
                        stamp /= 1000.0
                    if stamp <= 0:
                        continue
                    merged[int((stamp // TIMEFRAMES[state["timeframe"]]) * TIMEFRAMES[state["timeframe"]])] = {
                        "ts": int((stamp // TIMEFRAMES[state["timeframe"]]) * TIMEFRAMES[state["timeframe"]]),
                        "open": float(row["open"]), "high": float(row["high"]),
                        "low": float(row["low"]), "close": float(row["close"]),
                    }
                except (KeyError, TypeError, ValueError):
                    continue
            if merged:
                builder.load_candles([merged[k] for k in sorted(merged)])
            # Re-run the complete strategy stack on the same current candles
            # used by APEX; do not rely on a stale state.signal from an earlier
            # background refresh or a previous Generate press.
            _refresh_unlocked()
            fresh_signal = dict(state.get("signal") or {})
            fresh_signal["indicator_values"] = dict(state.get("indicators") or {})
            fresh_signal["momentum_persistence"] = dict(state.get("persistence") or {})
            return builder.snapshot(), fresh_signal, dict(state.get("background_diagnostics") or {})

    snapshot, legacy, diagnostics = await asyncio.to_thread(prepare_generation_inputs)
    timeframe_seconds = TIMEFRAMES[state["timeframe"]]
    tick_age = (time.time() - float(state.get("last_tick") or 0.0)) if state.get("last_tick") else float("inf")
    max_tick_age = max(5.0, min(15.0, timeframe_seconds * 0.75))
    if latest_broker_tick_ts <= 0 or state.get("price") is None or tick_age > max_tick_age:
        wait_result = {
            "signal": "WAIT", "final_direction": "WAIT", "strategy_direction": "WAIT",
            "score": 0.0, "confidence": 0.0, "overall_score": 0.0,
            "reason": "WAIT: Pocket Option live tick is missing or stale; no entry time can be synchronized.",
            "entry_window": "NO LIVE TICK", "entry_price": state.get("price"),
            "broker_tick_ts": latest_broker_tick_ts or None,
            "feed_tick_age_seconds": None if tick_age == float("inf") else round(tick_age, 2),
            "asset": state["asset"], "timeframe": state["timeframe"],
            "automatic_execution": False, "mode": "SIGNAL_ONLY"
        }
        state["generated"] = dict(wait_result)
        return {**wait_result, "engine_mode": ENGINE_MODE, "background_diagnostics": diagnostics}
    now_ts = latest_broker_tick_ts
    entry_price = state.get("price")
    legacy.pop("win_probability", None)
    legacy.pop("probability_label", None)
    updated_at = diagnostics.get("updated_at")
    diagnostics["age_seconds"] = round(max(0.0, time.time() - updated_at), 2) if updated_at else None
    diagnostics["generate_history_requested"] = history_requested
    diagnostics["generate_history_received"] = history_received
    diagnostics["real_candles_in_snapshot"] = len(snapshot)
    result = await apex_runtime.generate(snapshot, now_ts, entry_price, state["asset"],
                                         state["timeframe"], legacy_engine=legacy,
                                         diagnostics=diagnostics, record_signal=False)
    apex_result = dict(result)
    # A manual Generate press must never recycle a cached legacy direction when
    # APEX has no newly evaluable closed broker candles. Publish a fresh WAIT
    # generation instead; the UI can then clearly show the real-feed warm-up.
    if int(apex_result.get("closed_candles") or 0) == 0:
        generated_at = apex_result.get("generated_at", time.time())
        wait_reason = (
            "WAIT: no completed real candles are available in the selected market/timeframe live-feed buffer. "
            "Allow the broker feed to load real history, then Generate again."
        )
        wait_result = {
            "signal": "WAIT", "final_direction": "WAIT", "strategy_direction": "WAIT",
            "score": 0.0, "confidence": 0.0, "weighted_score": 0.0,
            "overall_score": 0.0, "raw_score": 0.0, "score_max": 2600,
            "raw_call_score": 0.0, "raw_put_score": 0.0,
            "call_score": 0.0, "put_score": 0.0,
            "consensus_score": 0.0, "agreement_count": 0, "agreement_total": 0,
            "votes": [], "reason": wait_reason,
            "apex_diagnostic": apex_result, "legacy_engine": legacy,
            "generation_id": apex_result.get("generation_id"),
            "generated_at": generated_at, "entry_price": entry_price,
            "valid_until": apex_result.get("valid_until"),
            "compute_ms": apex_result.get("compute_ms"),
            "expiry_seconds": apex_result.get("expiry_seconds"),
            "closed_candles": 0, "asset": state["asset"], "timeframe": state["timeframe"],
            "score_label": "NOT STRONG", "automatic_execution": False, "mode": "SIGNAL_ONLY",
        }
        state["generated"] = dict(wait_result)
        return {**wait_result, "engine_mode": ENGINE_MODE,
                "background_diagnostics": diagnostics,
                "automatic_execution": False, "mode": "SIGNAL_ONLY"}
    # DIRECTION / DURATION ARCHITECTURE:
    # DI is the sole authority for CALL/PUT. Supporting indicators estimate
    # continuation quality and likely duration; they never vote to reverse DI.
    values = dict(legacy.get("indicator_values") or {})
    votes = list(legacy.get("votes") or [])
    # Exact DI leader rule: whichever DI line is higher sets direction;
    # do not impose a minimum-gap threshold and never consult ADX main.
    try:
        plus_di_now = float(values.get("plus_di"))
        minus_di_now = float(values.get("minus_di"))
        di_side = "CALL" if plus_di_now > minus_di_now else "PUT" if minus_di_now > plus_di_now else "WAIT"
    except (TypeError, ValueError):
        plus_di_now = minus_di_now = None
        di_side = "WAIT"
    primary = dict(legacy)

    future_sight = calculate_future_sight(snapshot, timeframe_seconds)
    fs_keys = ("dominance", "momentum_acceleration", "swing_structure",
               "wick_rejection", "breakout_pressure", "reversal_continuation")
    fs_readings = [max(-1.0, min(1.0, float(future_sight.get(k) or 0.0))) for k in fs_keys]
    fs_active = [v for v in fs_readings if abs(v) >= 0.12]
    fs_net = sum(fs_active)
    fs_side = "CALL" if fs_net > 0 else "PUT" if fs_net < 0 else "WAIT"
    fs_quality = max(0.0, min(1.0, float(future_sight.get("quality") or 0.0)))
    fs_agreement = (abs(fs_net) / max(1e-9, sum(abs(v) for v in fs_active))) if fs_active else 0.0
    fs_strength = (0.55 * fs_agreement + 0.45 * (sum(abs(v) for v in fs_active) / len(fs_active) if fs_active else 0.0)) * (0.60 + 0.40 * fs_quality)
    fs_points = round(180.0 * fs_strength, 2) if future_sight.get("ready") else 0.0
    diagnostics["future_sight"] = {**future_sight, "direction": fs_side if fs_points else "WAIT",
        "points": fs_points, "max_points": 180, "strength": round(fs_strength * 100, 1),
        "readings": {k: future_sight.get(k, 0.0) for k in fs_keys}}

    duration_result = estimate_continuation_duration(values, future_sight, di_side, timeframe_seconds)
    expected_bars = duration_result["expected_duration_candles"]
    recommended_duration = duration_result["recommended_duration_seconds"]
    duration_strength = duration_result["duration_confidence"]
    duration_alignment = duration_result.get("duration_alignment", duration_strength)
    aligned_weight = duration_result["duration_aligned_weight"]
    opposing_weight = duration_result["duration_opposing_weight"]
    continuation = duration_result["duration_support"]

    # Closed-candle continuation research diagnostics. This score is not a
    # probability and is not used to change the DI-selected direction.
    research_rows = [c for c in snapshot if float(c.get("ts",0)) + timeframe_seconds <= float(now_ts)]
    research_frame = pd.DataFrame([{k:float(c[k]) for k in ("open","high","low","close")} for c in research_rows])
    if len(research_frame) >= 20:
        research_features = continuation_engine.build_features(research_frame)
        continuation_research = continuation_engine.continuation_score(research_features, di_side)
    else:
        continuation_research = {"score":None,"label":"LOW SAMPLE","is_probability":False,"components":{}}

    # Independent strategy-family agent: evaluates the same completed real
    # candle snapshot, groups correlated systems, and may confirm or abstain.
    # It cannot reverse the +DI/-DI leader and never consults the ADX main line.
    strategy_agent = StrategyIntelligenceAgent(
        min_di_gap=max(0.0, float(os.getenv("DANTE_MIN_PRIMARY_DI_GAP", "3.0"))),
        # Avoid weak two-family confirmations by default. Operators may tune
        # these thresholds explicitly, but the final agent must establish broad
        # independent agreement before it can approve a signal.
        min_active_families=max(1, int(os.getenv("DANTE_AGENT_MIN_FAMILIES", "3"))),
        min_alignment=max(0.50, min(1.0, float(os.getenv("DANTE_AGENT_MIN_ALIGNMENT", "0.68")))),
    )
    # Historical outcomes are scoped to the exact broker asset/timeframe.
    # These are descriptive resolved-signal priors, not a calibrated model.
    historical_performance = {}
    try:
        with _db_lock, sqlite3.connect(SIGNALS_DB) as con:
            history_rows = con.execute(
                "SELECT signal,outcome FROM signal_outcomes "
                "WHERE asset=? AND timeframe=? AND outcome IS NOT NULL "
                "ORDER BY resolved_at DESC LIMIT 300",
                (state["asset"], state["timeframe"]),
            ).fetchall()
        for side, target in (("CALL", 1), ("PUT", 0)):
            matched = [int(outcome) for signal, outcome in history_rows
                       if str(signal or "").upper() == side]
            if matched:
                historical_performance[side.lower()] = {
                    "samples": len(matched),
                    "hit_rate": sum(1 for outcome in matched if outcome == target) / len(matched),
                }
    except Exception:
        logging.getLogger("dmc.strategy_agent").exception("Could not load resolved signal history")

    strategy_extra_evidence = []
    for key, reading in zip(fs_keys, fs_readings):
        if abs(reading) >= 0.12:
            strategy_extra_evidence.append({
                "name": "FUTURE SIGHT • " + key.replace("_", " ").upper(),
                "family": "FUTURE SIGHT / CONTINUATION",
                "direction": "CALL" if reading > 0 else "PUT",
                "weight": min(1.0, abs(reading) * fs_quality),
            })
    for item in duration_result.get("duration_support", []):
        strategy_extra_evidence.append({
            "name": item.get("indicator", "CONTINUATION READING"),
            "direction": item.get("direction", "WAIT"),
            "family": "FUTURE SIGHT / CONTINUATION",
            "weight": min(1.0, max(0.0, float(item.get("weight", item.get("confidence", 0.5)) or 0.0))),
        })

    # Capture the exact live chart state at button-press time. Completed
    # candles remain the historical training/context window; the active broker
    # candle and latest broker tick are sent separately as provisional evidence.
    active_candle = None
    for candle in reversed(snapshot):
        try:
            candle_start = float(candle.get("ts", 0))
            if candle_start > 10_000_000_000:
                candle_start /= 1000.0
            if candle_start + timeframe_seconds > float(now_ts):
                active_candle = {
                    "timestamp": candle_start,
                    "open": float(candle["open"]), "high": float(candle["high"]),
                    "low": float(candle["low"]), "close": float(candle["close"]),
                }
                break
        except (KeyError, TypeError, ValueError):
            continue
    live_context = {
        "source": "POCKET OPTION AUTHENTICATED LIVE BROKER FEED",
        "asset": state["asset"], "timeframe": state["timeframe"],
        "captured_at": float(now_ts), "current_price": float(entry_price),
        "tick_age_seconds": round(max(0.0, time.time() - float(state.get("last_tick") or time.time())), 3),
        "is_forming": bool(active_candle),
        "forming_candle": active_candle,
        "completed_candles": len(research_rows),
    }
    strategy_agent_result = strategy_agent.analyze(
        research_frame.to_dict("records"), values,
        asset=state["asset"], timeframe=state["timeframe"],
        indicator_votes=votes,
        extra_evidence=strategy_extra_evidence,
        historical_performance=historical_performance,
        live_context=live_context,
    )
    diagnostics["live_chart_snapshot"] = live_context
    diagnostics["strategy_intelligence_agent"] = strategy_agent_result
    # The agent is the final direction voter. DI remains a heavily weighted
    # family, but it is no longer an unconditional override of the full vote.
    # The agent may rank the evidence, but it must never publish a direction
    # opposite to the live +DI/-DI leader. A thin DI gap is also not a valid
    # primary setup. This prevents a strong-looking but counter-DI family vote
    # (including a fast ZigZag reversal) from becoming a live entry.
    agent_direction = strategy_agent_result.get("decision", "WAIT")
    agent_matches_di = di_side in ("CALL", "PUT") and agent_direction == di_side
    strategy_agent_confirmed = bool(agent_matches_di and primary_strategy_valid)

    # Independently validate the entry window from the latest completed broker
    # candle. APEX's own direction/volatility decision must not control DI,
    # but the broker-clock timing guard still prevents stale entries.
    closed_rows = []
    for candle in snapshot:
        try:
            if float(candle.get("ts", 0)) + timeframe_seconds <= float(now_ts):
                closed_rows.append(candle)
        except (TypeError, ValueError):
            continue
    if not closed_rows and len(snapshot) > 1:
        closed_rows = list(snapshot[:-1])
    fractal_frame = pd.DataFrame([{k:float(c[k]) for k in ("open","high","low","close")} for c in closed_rows])
    fractal_setup = fast_fractal.latest_setup(fractal_frame,di_side,period=2,max_age=FRACTAL_MAX_AGE) if len(fractal_frame)>=4 else {
        "status":"NONE","trigger":False,"direction":"WAIT","age":None,"provisional":False,"standard":"NONE"}
    if closed_rows:
        last_closed_start = float(closed_rows[-1]["ts"])
        entry_candle_close = last_closed_start + timeframe_seconds
        entry_deadline = entry_candle_close + 0.5 * timeframe_seconds
        entry_age = max(0.0, float(now_ts) - entry_candle_close)
        entry_remaining = max(0.0, entry_deadline - float(now_ts))
        entry_window = "OPEN" if float(now_ts) < entry_deadline else "LATE"
    else:
        entry_candle_close = entry_deadline = entry_age = entry_remaining = None
        entry_window = "UNKNOWN"
    # Primary strategy: a meaningful +DI/-DI crossover AND an aligned,
    # recently confirmed fast or standard fractal. Secondary candle/chop
    # diagnostics remain visible but cannot overrule this core setup.
    spread = values.get("di_spread")
    spread_prev = values.get("di_spread_prev")
    try:
        gap_abs = abs(float(spread))
    except (TypeError, ValueError):
        gap_abs = 0.0
    try:
        gap_prev_abs = abs(float(spread_prev))
    except (TypeError, ValueError):
        gap_prev_abs = None
    gap_growth = gap_abs - gap_prev_abs if gap_prev_abs is not None else 0.0
    minimum_primary_gap = max(0.0, float(os.getenv("DANTE_MIN_PRIMARY_DI_GAP", "3.0")))
    di_gap_qualified = gap_abs >= minimum_primary_gap
    fractal_confirmed = bool(fractal_setup.get("trigger")) and fractal_setup.get("direction") == di_side
    # The original strategy is the DI crossover with meaningful separation.
    # Fractals are supporting confirmation/scoring only, never a mandatory gate:
    # waiting for a confirmed pivot was suppressing valid DI-led continuation.
    primary_strategy_valid = di_side in ("CALL", "PUT") and di_gap_qualified

    safety_blocks = []
    # Broker-clock synchronization is a hard operational safety check.
    if entry_window != "OPEN":
        safety_blocks.append("entry window is not open")
    fractal_confirmation_warning = (
        "FRACTAL NOT CONFIRMED • DI setup retained; fractal support points unavailable"
        if di_side in ("CALL", "PUT") and not fractal_confirmed else ""
    )
    di_gap_warning = (
        f"DI CROSSOVER TOO TIGHT • gap {gap_abs:.2f}; need {minimum_primary_gap:.2f}"
        if di_side in ("CALL", "PUT") and not di_gap_qualified else ""
    )
    # Continuation is an actual trade-qualification stage. DI still owns
    # CALL/PUT; independent indicators decide whether that direction has
    # enough follow-through to justify an entry. These are strength indices,
    # never calibrated win probabilities.
    research_score = continuation_research.get("score")
    active_readings = int(duration_result["duration_active_readings"])
    total_continuation_weight = aligned_weight + opposing_weight
    opposing_share = (opposing_weight / total_continuation_weight
                      if total_continuation_weight > 0 else 0.0)
    continuation_quality = None
    if di_side in ("CALL", "PUT") and active_readings >= 3:
        if research_score is not None:
            continuation_quality = round(
                0.65 * float(duration_strength) + 0.35 * float(research_score), 1
            )
        else:
            continuation_quality = round(float(duration_strength), 1)

    minimum_continuation_score = max(
        0.0, min(100.0, float(os.getenv("DANTE_MIN_CONTINUATION_SCORE", "52")))
    )
    minimum_continuation_readings = max(
        1, int(os.getenv("DANTE_MIN_CONTINUATION_READINGS", "3"))
    )
    insufficient_continuation = (
        di_side in ("CALL", "PUT") and active_readings < minimum_continuation_readings
    )
    weak_continuation = (
        di_side in ("CALL", "PUT") and continuation_quality is not None
        and continuation_quality < minimum_continuation_score
    )
    severe_opposition = (
        di_side in ("CALL", "PUT") and active_readings >= minimum_continuation_readings
        and opposing_share >= 0.70 and continuation_quality is not None
        and continuation_quality < 65.0
    )
    continuation_veto = bool(
        insufficient_continuation or weak_continuation or severe_opposition
    )
    continuation_gate_warning = (
        f"CONTINUATION DATA INSUFFICIENT • {active_readings}/{minimum_continuation_readings} independent readings; entry held"
        if insufficient_continuation else
        f"CONTINUATION TOO WEAK • {continuation_quality:.1f}/100; minimum {minimum_continuation_score:.1f}; entry held"
        if weak_continuation and continuation_quality is not None else
        f"CONTINUATION CONFLICT • {opposing_share:.0%} opposing pressure; entry held"
        if severe_opposition else
        "CONTINUATION SUPPORTIVE • direction has sufficient follow-through strength"
        if continuation_quality is not None and continuation_quality >= minimum_continuation_score else ""
    )

    # Continuation is a qualification check for the DI-approved direction,
    # not a loophole that permits a counter-DI signal.
    agent_continuation_veto = continuation_veto if agent_matches_di else False
    final_signal = (
        di_side if strategy_agent_confirmed and not safety_blocks
        and not agent_continuation_veto else "WAIT"
    )

    # The 100-point primary score is built ONLY from the original strategy:
    # 50 DI crossover quality + 35 confirmed fractal + 15 DI/fractal confluence.
    # Continuation and all other indicators are separately reported support.
    plus_di = values.get("plus_di")
    minus_di = values.get("minus_di")
    di_dom = next((v for v in votes if str(v.get("indicator", "")).upper() == "DI DOMINATOR"), {})
    di_quality = max(0.0, min(100.0, float(legacy.get("di_spread_strength") or 0.0)))
    gap_size_quality = min(1.0, gap_abs / 12.0)
    gap_growth_quality = min(1.0, max(0.0, gap_growth) / 4.0)
    previous_same_side = (
        (di_side == "CALL" and spread_prev is not None and float(spread_prev) > 0) or
        (di_side == "PUT" and spread_prev is not None and float(spread_prev) < 0)
    )
    crossover_stability = 1.0 if previous_same_side else (0.65 if gap_growth > 0 else 0.35)
    di_component = 50.0 * (
        0.45 * gap_size_quality +
        0.25 * gap_growth_quality +
        0.20 * (di_quality / 100.0) +
        0.10 * crossover_stability
    ) if di_side in ("CALL", "PUT") else 0.0

    max_fractal_age = max(1, int(fractal_setup.get("max_age", FRACTAL_MAX_AGE)))
    fast_age = fractal_setup.get("fast_age")
    standard_age = fractal_setup.get("standard_age")
    fast_quality = (max(0.0, 1.0 - float(fast_age) / (max_fractal_age + 1.0))
                    if fractal_setup.get("fast_trigger") and fast_age is not None else 0.0)
    standard_quality = (max(0.0, 1.0 - float(standard_age) / (max_fractal_age + 1.0))
                        if fractal_setup.get("standard_trigger") and standard_age is not None else 0.0)
    fractal_component = min(35.0, 25.0 * fast_quality + 25.0 * standard_quality)
    if fractal_setup.get("standard_trigger") and not fractal_setup.get("fast_trigger"):
        fractal_component = max(fractal_component, 28.0 * standard_quality)
    confluence_component = 15.0 if primary_strategy_valid else (
        8.0 if di_side in ("CALL", "PUT") and fractal_confirmed else 0.0
    )
    primary_strategy_score = round(max(0.0, min(100.0,
        di_component + fractal_component + confluence_component)), 1)

    # Unified indicator confluence: the DI leader still owns CALL/PUT.
    # Supporting indicators are grouped by independent jobs so correlated
    # indicators cannot dominate merely by being numerous. WAIT/neutral
    # readings are excluded; explicit opposing readings reduce group support.
    confluence_groups = {
        "STRUCTURE": (0.20, {"ZigZag", "Williams Alligator", "Bollinger Bands",
                              "Aroon Up / Down", "EMA", "LOGOS • MARKET STRUCTURE"}),
        "MOMENTUM / PRESSURE": (0.25, {"Vortex", "Williams %R", "Bulls Power", "OsMA", "MACD",
                                        "FUTURE SIGHT • CANDLE DOMINANCE",
                                        "FUTURE SIGHT • MOMENTUM ACCELERATION",
                                        "FUTURE SIGHT • WICK REJECTION",
                                        "BUYER vs SELLER DOMINANCE AI", "LOGOS • MOMENTUM"}),
        "VOLATILITY / MARKET QUALITY": (0.15, {"ATR", "Bollinger Bandwidth",
                                                "SUPREME FLOW DETECTOR", "LOGOS • VOLATILITY"}),
        "CONTINUATION / DURATION": (0.40, {"SUPREME INDICATOR", "DI DOMINATOR",
                                            "DIRECTION DOMINATOR",
                                            "FUTURE SIGHT • SWING STRUCTURE",
                                            "FUTURE SIGHT • BREAKOUT PRESSURE",
                                            "FUTURE SIGHT • REVERSAL / CONTINUATION",
                                            "MOMENTUM PERSISTENCE",
                                            "DI FRACTAL CONTINUATION AI", "AI SUPER X",
                                            "LOGOS • PRICE ACTION"}),
    }
    indicator_group_scores = {}
    indicator_group_details = {}
    for group_name, (group_weight, member_names) in confluence_groups.items():
        group_rows = [item for item in votes
                      if item.get("indicator") in member_names
                      and item.get("direction") in ("CALL", "PUT")
                      and float(item.get("max_points") or 0) > 0
                      and float(item.get("points") or 0) > 0]
        if not group_rows:
            continue
        available_points = sum(float(item.get("max_points") or 0) for item in group_rows)
        aligned_points = sum(float(item.get("points") or 0) for item in group_rows
                             if item.get("direction") == di_side)
        opposing_points = sum(float(item.get("points") or 0) for item in group_rows
                              if item.get("direction") != di_side)
        group_score = max(0.0, min(100.0,
            50.0 + 50.0 * (aligned_points - opposing_points) / max(1e-9, available_points)))
        indicator_group_scores[group_name] = round(group_score, 1)
        indicator_group_details[group_name] = {
            "score": round(group_score, 1), "weight": group_weight,
            "aligned_points": round(aligned_points, 2),
            "opposing_points": round(opposing_points, 2),
            "available_points": round(available_points, 2),
            "active_readings": len(group_rows),
        }
    if indicator_group_scores:
        active_group_weight = sum(confluence_groups[name][0] for name in indicator_group_scores)
        indicator_alignment_score = sum(
            indicator_group_scores[name] * confluence_groups[name][0]
            for name in indicator_group_scores
        ) / max(1e-9, active_group_weight)
    else:
        indicator_alignment_score = 50.0
    indicator_alignment_score = round(max(0.0, min(100.0, indicator_alignment_score)), 1)

    # The displayed decision score combines the original DI/fractal setup,
    # broad indicator agreement, and measured continuation/duration quality.
    # This is a strength index, not a win probability.
    # The final overall score belongs to the agent's complete multi-family
    # calculation; the legacy DI and duration scores remain diagnostics.
    direction_score = round(max(0.0, min(100.0,
        float(strategy_agent_result.get("strength") or 0.0))), 1)
    # The agent's explanation is the user-facing decision rationale. DI remains
    # a diagnostic/high-weight input and must not be presented as the sole authority.
    reason = str(strategy_agent_result.get("reason") or "WAIT: strategy evidence is insufficient.")
    if di_side in ("CALL", "PUT"):
        reason += f" DI diagnostic: {di_side} leader, gap {gap_abs:.2f}; DI is not the sole decision authority."
    if di_side != "WAIT" and primary.get("fakeout_protection") == "BLOCKED":
        reason += " Candle-quality warning is displayed separately."
    if fractal_confirmation_warning:
        reason += " " + fractal_confirmation_warning + "."
    if di_gap_warning:
        reason += " " + di_gap_warning + "."
    if continuation_gate_warning:
        reason += " " + continuation_gate_warning + "."
    if not primary_strategy_valid and di_side in ("CALL", "PUT"):
        reason += " WAIT: DI separation is below the minimum meaningful gap."
    if safety_blocks:
        reason += " Action is WAIT because " + ", ".join(safety_blocks) + "."
    if not strategy_agent_confirmed and di_side in ("CALL", "PUT"):
        reason += " STRATEGY INTELLIGENCE AGENT: " + str(strategy_agent_result.get("reason", "independent confirmation unavailable"))

    votes.append({"indicator": "DANTE STRATEGY INTELLIGENCE AGENT",
        "direction": strategy_agent_result.get("direction", "WAIT"),
        "points": round(float(strategy_agent_result.get("strength") or 0.0), 2),
        "max_points": 100,
        "detail": str(strategy_agent_result.get("reason", "No independent strategy-family confirmation."))})
    votes.append({"indicator": "PRIMARY DI CROSSOVER", "direction": di_side,
        "points": round(di_component, 2), "max_points": 50,
        "detail": f"DI gap {gap_abs:.2f}; gap growth {gap_growth:.2f}; DI spread quality {di_quality:.1f}/100. ADX main line excluded."})
    votes.append({"indicator": "PRIMARY FRACTAL CONFIRMATION", "direction": di_side if fractal_confirmed else "WAIT",
        "points": round(fractal_component, 2), "max_points": 35,
        "detail": f"{fractal_setup.get('status','NONE')}; fast age {fast_age}; standard age {standard_age}; provisional is not confirmation."})
    votes.append({"indicator": "DI + FRACTAL CONFLUENCE", "direction": di_side if primary_strategy_valid else "WAIT",
        "points": round(confluence_component, 2), "max_points": 15,
        "detail": "Original primary strategy agreement; supporting indicators cannot replace it."})
    zigzag_side = values.get("zigzag_direction", "WAIT")
    zigzag_age = values.get("zigzag_last_age")
    zigzag_freshness = max(0.0, 1.0 - float(zigzag_age or 0) / 25.0) if zigzag_age is not None else 0.0
    zigzag_points = round(15.0 * zigzag_freshness, 1) if zigzag_side == di_side and di_side in ("CALL", "PUT") else 0.0
    votes.append({"indicator": "ZIGZAG MARKET STRUCTURE", "direction": zigzag_side,
        "points": zigzag_points, "max_points": 15,
        "detail": f"{values.get('zigzag_status','No confirmed structure')}; last confirmed swing age {zigzag_age if zigzag_age is not None else '—'} candles. Supporting points only; DI remains direction authority."})
    votes.append({"indicator": "CONTINUATION / DURATION ENGINE", "direction": di_side if duration_strength >= 45 else "WAIT",
        "points": round(duration_strength, 1), "max_points": 100,
        "detail": f"{aligned_weight:.2f} aligned continuation weight / {aligned_weight + opposing_weight:.2f} observed; {len(continuation)} supporting readings; estimated {expected_bars or '—'} candles."})

    primary.update({
        "signal": final_signal, "final_direction": final_signal, "strategy_direction": final_signal,
        "agent_candidate_direction": agent_direction,
        "agent_direction_matches_di": bool(agent_matches_di),
        "agent_approval_reason": (
            "APPROVED: agent agrees with DI leader and primary gap is qualified"
            if strategy_agent_confirmed else
            f"BLOCKED: agent candidate {agent_direction} does not match DI leader {di_side}"
            if di_side in ("CALL", "PUT") and agent_direction in ("CALL", "PUT") and not agent_matches_di else
            f"BLOCKED: DI gap {gap_abs:.2f} is below minimum {minimum_primary_gap:.2f}"
            if di_side in ("CALL", "PUT") and not di_gap_qualified else
            "BLOCKED: no qualified DI direction"
        ),
        "di_direction": di_side, "direction_score": direction_score,
        "score": direction_score, "confidence": direction_score, "overall_score": direction_score,
        "primary_strategy_score": primary_strategy_score,
        "indicator_alignment_score": indicator_alignment_score,
        "strategy_intelligence_agent": strategy_agent_result,
        "strategy_agent_confirmed": strategy_agent_confirmed,
        "indicator_alignment_groups": indicator_group_details,
        "indicator_alignment_method": "GROUPED_CONFLUENCE • DI DIRECTION AUTHORITY • STRUCTURE 20% • MOMENTUM 25% • VOLATILITY 15% • CONTINUATION 40%",
        "score_label": strategy_agent_result.get("strength_label", "NOT STRONG"),
        "recommended_duration_seconds": recommended_duration,
        "expected_duration_candles": expected_bars,
        "duration_confidence": duration_strength,
        "continuation_score": duration_result.get("continuation_score", duration_strength),
        "continuation_score_components": duration_result.get("continuation_score_components", []),
        "continuation_points_earned": duration_result.get("continuation_points_earned", 0.0),
        "continuation_points_available": duration_result.get("continuation_points_available", 0.0),
        "duration_alignment": duration_alignment,
        "continuation_quality": continuation_quality,
        "continuation_research_score": research_score,
        "continuation_opposing_share": round(opposing_share, 3),
        "continuation_veto": continuation_veto,
        "continuation_gate_warning": continuation_gate_warning,
        "continuation_decision": (
            "BLOCKED_STRONG_CONFLICT" if continuation_veto else
            "SUPPORTIVE" if continuation_quality is not None and continuation_quality >= 65 else
            "MIXED" if continuation_quality is not None and continuation_quality >= 40 else
            "WEAK_OR_LOW_SAMPLE"
        ),
        "duration_support": continuation,
        "duration_aligned_weight": aligned_weight,
        "duration_opposing_weight": opposing_weight,
        "duration_active_readings": duration_result["duration_active_readings"],
        "duration_volatility_expanding": duration_result["duration_volatility_expanding"],
        "duration_note": duration_result["duration_note"],
        "continuation_research": continuation_research,
        "continuation_research_label": continuation_research.get("label","UNAVAILABLE"),
        "fast_fractal": fractal_setup,
        "fractal_confirmation_warning": fractal_confirmation_warning,
        "fractal_is_mandatory_gate": False,
        "primary_strategy_valid": primary_strategy_valid,
        "primary_strategy_name": "DI CROSSOVER + MEANINGFUL SEPARATION • FRACTAL SUPPORT",
        "primary_score_components": {"di_crossover": round(di_component, 2),
            "fractal_confirmation": round(fractal_component, 2),
            "di_fractal_confluence": round(confluence_component, 2)},
        "di_gap": round(gap_abs, 4), "di_gap_growth": round(gap_growth, 4),
        "minimum_primary_di_gap": minimum_primary_gap,
        "di_gap_qualified": di_gap_qualified,
        "fractal_status": fractal_setup.get("status","NONE"),
        "fractal_age": fractal_setup.get("age"),
        "future_sight": diagnostics["future_sight"],
        "future_sight_points": fs_points, "future_sight_max_points": 180,
        "votes": votes, "reason": reason,
        "win_probability": None, "probability_label": "NOT A WIN PROBABILITY • DIRECTION / DURATION SCORES ONLY",
        "calibrated": False, "validated": False,
        "score_basis": "FINAL AGENT VOTE: 7 INDEPENDENT FAMILIES • EXISTING DANTE/ORIGINAL VOTES • CAUSAL OHLC STRATEGIES • FUTURE SIGHT • RESOLVED ASSET/TIMEFRAME HISTORY",
        "di_plus": plus_di, "di_minus": minus_di, "di_spread": spread,
        "di_dominator_direction": di_dom.get("direction", "WAIT"),
        "apex_primary": False, "apex_role": "DIAGNOSTIC ONLY",
        "apex_raw_direction": apex_result.get("signal", "WAIT"),
        "apex_diagnostic": apex_result, "legacy_engine": legacy,
        "raw_score": direction_score, "score_max": 100,
        "raw_call_score": round(float(strategy_agent_result.get("call_evidence") or 0.0) * 100, 2),
        "raw_put_score": round(float(strategy_agent_result.get("put_evidence") or 0.0) * 100, 2),
        "call_score": round(float(strategy_agent_result.get("call_evidence") or 0.0) * 100, 2),
        "put_score": round(float(strategy_agent_result.get("put_evidence") or 0.0) * 100, 2),
        "agreement_count": int(strategy_agent_result.get("active_families") or 0),
        "agreement_total": len(strategy_agent_result.get("families") or {}),
        "vote_method": "DANTE FINAL MULTI-FAMILY WEIGHTED AGENT • HISTORICAL CONTEXT • DI HIGH-WEIGHT INPUT",
        "agent_final_decision": final_signal,
        "agent_candidate_decision": agent_direction,
        "agent_final_strength": direction_score,
        "agent_final_strength_label": strategy_agent_result.get("strength_label", "NOT STRONG"),
        "agent_historical_context": strategy_agent_result.get("historical_context", {}),
        "closed_candles": len(closed_rows),
        "generation_id": apex_result.get("generation_id"), "generated_at": apex_result.get("generated_at"),
        "entry_price": entry_price, "valid_until": entry_deadline,
        "valid_until_wall": time.time() + entry_remaining if entry_remaining is not None else time.time(),
        "entry_timestamp": float(now_ts),
        "entry_candle_open_ts": int(float(now_ts) // timeframe_seconds) * timeframe_seconds,
        "entry_candle_close_ts": entry_candle_close,
        "entry_deadline_ts": entry_deadline,
        "entry_age_seconds": round(entry_age, 2) if entry_age is not None else None,
        "entry_window": entry_window,
        "valid_for_seconds": round(entry_remaining, 2) if entry_remaining is not None else None,
        "broker_tick_ts": now_ts, "feed_tick_age_seconds": round(tick_age, 2),
        "compute_ms": apex_result.get("compute_ms"), "expiry_seconds": recommended_duration or timeframe_seconds,
        "asset": state["asset"], "timeframe": state["timeframe"],
        "automatic_execution": False, "mode": "SIGNAL_ONLY",
    })
    state["generated"] = dict(primary)
    result = primary
    return {**result, "engine_mode": "di_direction_duration", "background_diagnostics": diagnostics,
            "automatic_execution": False, "mode": "SIGNAL_ONLY"}


@app.post("/api/generate")
async def generate():
    """Serialize each manual run and prevent background refreshes overwriting it."""
    global generate_sequence
    # The lock prevents two taps/clients from sharing or overwriting a generation.
    if not hasattr(generate, "_lock"):
        generate._lock = asyncio.Lock()
    async with generate._lock:
        generate_sequence += 1
        request_id = generate_sequence
        generate_in_progress.set()
        try:
            payload = await _generate_once()
            payload = dict(payload or {})
            payload["generation_request_id"] = request_id
            # Use the request sequence as the visible generation ID so every
            # button press is distinguishable even if the model runtime reuses one.
            payload["generation_id"] = request_id
            payload["generated_at"] = payload.get("generated_at") or time.time()
            payload["asset"] = state.get("asset")
            payload["timeframe"] = state.get("timeframe")
            payload["automatic_execution"] = False
            payload["mode"] = "SIGNAL_ONLY"
            state["generated"] = dict(payload)
            # Durable research history is independent of the local SQLite cache.
            await asyncio.to_thread(research_store.persist_generation, payload)
            return payload
        finally:
            generate_in_progress.clear()


@app.post("/api/apex/train")
async def api_apex_train():
    return apex_runtime.start_training(state["asset"], state["timeframe"])


@app.get("/api/apex/status")
async def api_apex_status():
    return apex_runtime.status()


@app.get("/api/stats")
async def api_stats():
    return {"asset": state["asset"], "timeframe": state["timeframe"], "payout": 0.85,
            "break_even": 1.0 / 1.85, "models": apex_runtime.stats(),
            "note": "Resolved from real broker tick prices; ties are losses. Statistics are descriptive, not predictive."}


@app.get("/api/assets")
async def api_assets():
    seed = {x for group in ASSETS.values() for x in group}
    live = set(broker_assets)
    names = sorted(seed | live)
    categories = asset_groups(names)
    return {
        "source": "Pocket Option live updateAssets catalog + seed fallback" if live else "seed catalog; waiting for Pocket Option live catalog",
        "complete_from_broker": bool(live),
        "broker_asset_count": len(live),
        "fallback_asset_count": len(seed),
        "assets": names,
        "categories": categories,
        "count": len(names),
    }

@app.get("/api/timeframes")
async def api_timeframes():
    return {"timeframes": TIMEFRAMES}

@app.post("/api/config")
async def config(request: Request):
    body = await request.json()
    asset = body.get("asset", state["asset"])
    tf = body.get("timeframe", state["timeframe"])
    known = set(x for group in ASSETS.values() for x in group) | set(broker_assets)
    if asset not in known:
        return {"ok": False, "error": "Unknown asset. Refresh the broker catalog first."}
    if tf not in TIMEFRAMES:
        return {"ok": False, "error": "Unsupported timeframe."}
    global di_fractal_model, di_fractal_last_train_ts, di_fractal_last_attempt_ts, di_fractal_last_train_key, di_fractal_status, di_fractal_builder, builder, latest_broker_tick_ts, _mpi_cache_key, _mpi_cache_value, _di_fractal_cache_key, _di_fractal_cache_value
    di_fractal_model = None
    di_fractal_last_train_ts = None
    di_fractal_last_attempt_ts = None
    di_fractal_last_train_key = None
    di_fractal_status = "WAITING FOR NEW MARKET HISTORY"
    with refresh_mutex:
        state.update(asset=asset, timeframe=tf, price=None, last_tick=0,
                     signal={"signal": "WAIT", "confidence": 0, "reason": "Loading selected market"},
                     generated=None, indicators={}, advanced_features={}, advanced_features_candle_ts=None,
                     background_diagnostics={"updated_at": None, "persistence": {}, "di_fractal_ai": {}, "advanced_features": {}},
                     background_diagnostics_candle_ts=None,
                     di_fractal_ai={"trigger": False, "direction": None, "p_continue": None,
                                    "take": False, "status": di_fractal_status, "events": 0, "trained": False})
        builder = CandleBuilder(TIMEFRAMES[tf], candle_capacity(TIMEFRAMES[tf]))
        di_fractal_builder = CandleBuilder(TIMEFRAMES[tf], 5000)
        latest_broker_tick_ts = 0.0
        _mpi_cache_key = _mpi_cache_value = None
        _di_fractal_cache_key = _di_fractal_cache_value = None
    apex_runtime.configure(asset, tf, TIMEFRAMES[tf])
    if feed:
        await feed.change_subscription(asset, TIMEFRAMES[tf])
    return {"ok": True, "asset": asset, "timeframe": tf, "automatic_execution": False}

@app.get("/", response_class=HTMLResponse)
async def dashboard():
    return HTMLResponse("""<!doctype html>
<html><head><meta name="viewport" content="width=device-width,initial-scale=1">
<title>DEVIL MAY CRY — SIGNAL LAB</title>
<style>
*{box-sizing:border-box}body{margin:0;background:linear-gradient(180deg,rgba(5,6,11,.68),rgba(5,6,11,.91)),#090a10;color:#f5f5f5;font:15px Arial,sans-serif}
header{padding:22px;background:linear-gradient(90deg,#100d12,#451015);border-bottom:2px solid #b52a32}
h1{margin:0;font-size:28px;letter-spacing:3px}small{color:#e0a5a5;letter-spacing:2px}
.wrap{max-width:1000px;margin:auto;padding:16px}.panel{background:#14151d;border:1px solid #56323a;border-radius:12px;padding:16px;margin:12px 0;box-shadow:0 8px 25px #0008}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
select,button{width:100%;padding:13px;border-radius:8px;background:#222530;color:white;border:1px solid #69434a}
button{background:#a51f2a;font-weight:bold;margin-top:10px;cursor:pointer}.generate{background:linear-gradient(90deg,#b31f2a,#68121b);font-size:18px;padding:16px}
.signal{font-size:38px;font-weight:900;text-align:center;padding:20px}.up{color:#4fe08b}.down{color:#ff5964}.wait{color:#ffd36a}\n.metrics{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:12px 0}.metric{background:#20212b;border:1px solid #56323a;border-radius:10px;padding:14px;text-align:center}.metric strong{display:block;font-size:30px;margin-top:6px}.metric .muted{letter-spacing:1px}.probfill{height:9px;background:#30313a;border-radius:10px;overflow:hidden;margin-top:10px}.probfill>div{height:100%;width:50%;background:linear-gradient(90deg,#a51f2a,#4fe08b)}
.muted{color:#a6a8b2;font-size:12px}.status{display:flex;gap:8px;flex-wrap:wrap}.chip{background:#242631;border:1px solid #41434e;border-radius:20px;padding:7px 10px;font-size:12px}
.meter{height:9px;background:#30313a;border-radius:10px;overflow:hidden;margin:12px 0}.fill{height:100%;width:0;background:#b52a32}
.chart-panel{overflow:hidden}.chart{width:100%;height:310px;min-height:250px;background:#101116;border:1px solid #343540;border-radius:8px;margin-top:10px}.di-chart{height:210px;min-height:190px}.chart-divider{height:1px;background:#343540;margin:18px 0}.chart-legend{display:flex;gap:16px;flex-wrap:wrap;margin-top:10px;font-size:12px}.legend-buy{color:#4fe08b}.legend-sell{color:#ff5964}@media(max-width:600px){.chart{height:270px}.di-chart{height:190px}}@media(max-width:600px){.grid{grid-template-columns:1fr}h1{font-size:21px}}
</style></head><body>
<header><h1>DEVIL MAY CRY</h1><small>DANTE EDITION • INDEPENDENT AI SIGNAL LAB • ANALYZE BEFORE YOU ACT</small></header>
<div class="wrap">
<div class="panel"><b>MARKET SELECTOR</b><input id="assetSearch" type="search" placeholder="Search all Pocket Option assets…" oninput="filterAssets()" style="width:100%;margin:10px 0;padding:13px;border-radius:8px;background:#222530;color:white;border:1px solid #69434a"><div class="grid" style="margin-top:10px"><select id="market"></select><select id="tf"></select></div>
<button onclick="apply()">APPLY MARKET & TIMEFRAME</button><p class="muted" id="catalog">Loading Pocket Option catalog…</p></div>
<div class="panel"><div class="status"><span class="chip">SIGNAL-ONLY MODE</span><span class="chip">AUTO-TRADING OFF</span></div>
<div id="sig" class="signal wait">WAIT</div><div class="metric" style="margin:12px 0;border:1px solid #a51f2a;background:linear-gradient(110deg,#21151a,#171820)"><span class="muted">OVERALL JUDGMENT • SCORE + DIRECTION</span><strong id="overallJudgment" style="font-size:38px;letter-spacing:1px">0 WAIT</strong><span class="muted" id="overallDetail">Generate to score the latest candle history</span></div><div class="metrics"><div class="metric"><span class="muted">SIGNAL SCORE</span><strong id="confidence">0 / 100</strong><div id="scoreLabel" style="font-weight:900;letter-spacing:1.5px;color:#ff5964;margin-top:5px">SHAKY</div></div><div class="metric"><span class="muted">WIN PROBABILITY</span><strong id="winProbability">—%</strong><div class="probfill"><div id="probMeter"></div></div><span class="muted" id="probLabel">Awaiting analysis</span></div></div><div class="meter"><div id="meter" class="fill"></div></div><div class="metrics"><div class="metric"><span class="muted">RECOMMENDED DURATION</span><strong id="duration">—</strong><span class="muted" id="momentumState">Waiting for DI analysis</span></div><div class="metric"><span class="muted">FAKEOUT RISK</span><strong id="fakeoutRisk">—</strong><span class="muted" id="fakeoutWarning">Monitoring DI movement</span></div></div>
<div class="metric" style="margin:10px 0"><span class="muted">CANDLE QUALITY • BODY / REJECTION WICK</span><strong id="candleQuality">—</strong><span class="muted" id="candleQualityDetail">Waiting for candle analysis</span></div>
<div class="metric" style="margin:10px 0;border-color:#2f8d66"><span class="muted">JUDGMENT DIRECTION • DI PRIMARY</span><strong id="diAuthority" style="font-size:20px;color:#4fe08b">WAITING</strong><span class="muted" id="diProjection">Measuring crossover strength and continuation</span></div><div class="metric" id="diSeparationCard" style="margin:10px 0;border:1px solid #398c78"><b>DI SPREAD • SEPARATION DISTANCE</b><strong id="diSeparationReadout" style="display:block;font-size:22px;margin:7px 0">WAITING FOR +DI / −DI</strong><div style="margin:8px 0"><div style="display:flex;justify-content:space-between"><b style="color:#4fe08b">+DI • BUY PRESSURE</b><strong id="plusDiValue">—</strong></div><div id="plusDiSquares" style="display:grid;grid-template-columns:repeat(10,minmax(0,1fr));gap:5px;margin:6px 0"><span data-plus-square="1" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="2" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="3" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="4" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="5" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="6" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="7" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="8" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="9" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="10" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span></div><span class="muted" id="plusDiTrend">Waiting for +DI slope</span></div><div style="margin:8px 0"><div style="display:flex;justify-content:space-between"><b style="color:#ff5964">−DI • SELL PRESSURE</b><strong id="minusDiValue">—</strong></div><div id="minusDiSquares" style="display:grid;grid-template-columns:repeat(10,minmax(0,1fr));gap:5px;margin:6px 0"><span data-minus-square="1" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="2" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="3" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="4" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="5" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="6" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="7" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="8" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="9" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="10" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span></div><span class="muted" id="minusDiTrend">Waiting for −DI slope</span></div><div id="diSeparationSquares" style="display:grid;grid-template-columns:repeat(10,minmax(0,1fr));gap:5px;margin:9px 0"><span data-gap-square="1" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="2" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="3" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="4" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="5" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="6" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="7" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="8" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="9" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="10" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span></div><span class="muted" id="diSeparationDetail">Each square = 3 DI points • top-line growth earns DI Dominator points; the leader sets direction.</span></div><div class="metric" id="superXCard" style="margin:12px 0;border:2px solid #9b6cff;background:linear-gradient(110deg,#21182d,#171820)"><span class="muted">DURATION ENGINE • SUPPORTING INDICATORS ESTIMATE CONTINUATION</span><strong id="superXVerdict" style="font-size:24px;color:#ffd36a">WAITING FOR DI CROSS</strong><div style="display:flex;justify-content:space-between;gap:10px;margin-top:8px"><b id="superXScore" style="font-size:28px">— / 100</b><b id="superXPoints">— / 300 pts</b></div><div class="meter"><div id="superXMeter" class="fill" style="background:#9b6cff"></div></div><span class="muted" id="superXDetail">Uses Vortex, confirmed fractals, Williams %R, Bulls Power, Future Sight and volatility expansion. It cannot change DI direction.</span><div class="muted" id="superXDuration" style="margin-top:7px">Expected continuation window: not established</div></div>
<p id="reason" class="muted">Waiting for live market data.</p><button class="generate" id="generate" type="button" onclick="window.danteGenerateSignal()">⚔ GENERATE SIGNAL</button>
<p class="muted" id="result"></p><div class="metric" style="margin:12px 0;border-color:#b37a31"><b>DANTE • LIVE ENTRY WINDOW</b><div class="metrics"><div class="metric"><span class="muted">ENTRY PRICE</span><strong id="apexEntryPrice">—</strong></div><div class="metric"><span class="muted">VALID FOR</span><strong id="apexCountdown">—</strong></div></div><div class="muted" id="apexTiming">Expiry — • entry age — • entry window — • compute — ms</div><div class="muted" id="apexExpiryWarning"></div><button id="trainApex" onclick="trainApex()">TRAIN APEX ON MY CANDLES</button><div class="muted" id="apexTrainingStatus">Model status: loading</div><div class="muted" id="apexDiagnostics">Background diagnostics (age —)</div></div><details style="margin:10px 0;padding:10px;border:1px solid #41434e;border-radius:8px"><summary>legacy engine (diagnostic only)</summary><pre id="legacyDiagnostic" style="white-space:pre-wrap;overflow-wrap:anywhere;color:#a6a8b2;font-size:11px"></pre></details><div class="metric" style="margin:12px 0;border-color:#b37a31"><b>FUTURE SIGHT • LAST 30 COMPLETED CANDLES • SIX VOTES</b><div id="futureSightAnalysis" style="margin-top:10px"><span class="muted">Press GENERATE SIGNAL to run Future Sight on the latest 30 real broker candles.</span></div></div><div class="metric" style="margin:12px 0;border-color:#7c65b5"><b>DANTE ADVANCED INTELLIGENCE • PATTERN / FAKEOUT / MTF / MEMORY</b><div id="advancedFeatureAnalysis" style="margin-top:10px"><span class="muted">Waiting for real broker candles and the next analysis refresh.</span></div></div><div class="metric" style="margin:12px 0;border-color:#3c8c72"><b>MOMENTUM PERSISTENCE • MPI 0–100</b><div class="muted">DI 14 • ADX main line excluded • fractal window 3 • threshold 60 • regime minimum 50% • gate OFF by default</div><div id="persistenceAnalysis" style="margin-top:10px"><span class="muted">Press GENERATE SIGNAL to calculate MPI from the latest completed real candles.</span></div></div><div class="metric" style="margin-top:12px;border-color:#a51f2a;text-align:left"><div style="display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap"><b style="letter-spacing:1px">⚔ DANTE AI COMMAND CENTER</b><span class="chip" id="agentPanelStatus">AGENT STANDBY</span></div><div class="muted" style="margin:7px 0 12px">FINAL STRATEGY INTELLIGENCE • LIVE SNAPSHOT + SEVEN INDEPENDENT FAMILIES • SIGNAL-ONLY</div><div class="grid"><div class="metric"><span class="muted">AGENT DECISION</span><strong id="agentDecision" style="font-size:25px">WAIT</strong></div><div class="metric"><span class="muted">DIRECTION STRENGTH</span><strong id="agentStrength" style="font-size:25px">— / 100</strong></div><div class="metric"><span class="muted">ACTIVE FAMILIES</span><strong id="agentFamiliesCount" style="font-size:25px">—</strong></div><div class="metric"><span class="muted">FAMILY ALIGNMENT</span><strong id="agentAlignment" style="font-size:25px">—</strong></div></div><div id="agentReason" class="muted" style="white-space:normal;margin:10px 0">Press GENERATE SIGNAL to run the final agent against the latest authenticated broker snapshot.</div><div style="border-top:1px solid #343540;padding-top:10px;margin-top:10px"><b>LIVE CHART SNAPSHOT</b><div id="agentLiveSnapshot" class="muted" style="white-space:normal;margin-top:6px">Waiting for a fresh Generate snapshot.</div></div><div style="border-top:1px solid #343540;padding-top:10px;margin-top:10px"><b>INDEPENDENT STRATEGY FAMILIES</b><div id="agentFamilyRows" style="margin-top:6px"><span class="muted">Family evidence will appear after analysis.</span></div></div><div style="border-top:1px solid #343540;padding-top:10px;margin-top:10px"><b>INDICATOR EVIDENCE LOG</b><div id="agentEvidenceRows" style="margin-top:6px"><span class="muted">No analysis has been run yet.</span></div></div><div class="muted" style="margin-top:10px">Strength is not a win probability. The forming candle is provisional and cannot confirm a closed-candle fractal. Automatic execution remains OFF.</div></div><div class="metric" style="margin-top:12px"><b>GENERATE ANALYSIS CHECKLIST</b><div id="analysisChecklist" style="margin-top:10px"><span class="muted">Press GENERATE SIGNAL to inspect every scored component against the selected market and timeframe.</span></div></div></div>
<div class="panel chart-panel"><b>LIVE PRICE CHART • REAL POCKET OPTION CANDLES</b><div class="chart-legend"><span class="legend-sell">▼ RED DOWN = CALL confirmed fractal</span><span class="legend-buy">▲ GREEN UP = PUT confirmed fractal</span></div><div id="priceChart" class="chart"></div><div class="chart-divider"></div><b>DI DIRECTIONAL LINES • +DI / −DI</b><div class="chart-legend"><span class="legend-buy">+DI • bullish pressure</span><span class="legend-sell">−DI • bearish pressure</span></div><div id="diChart" class="chart di-chart"></div><p class="muted" id="chartStatus">Waiting for real broker candles…</p></div>
<div class="panel"><b>INDICATOR CONFLUENCE</b><div id="indicators" class="grid" style="margin-top:12px"></div><div id="scoreBreakdown" style="margin-top:14px"></div></div>
<div class="panel"><b>LIVE FEED STATUS</b><p id="status" class="muted">Connecting…</p></div>
</div>
<script defer src="https://unpkg.com/lightweight-charts@5.0.8/dist/lightweight-charts.standalone.production.js"></script>
<script>
let priceChart,diChart,candleSeries,plusSeries,minusSeries,fractalMarkers,chartReady=false,chartsFitted=false;
function initCharts(){
 if(chartReady||!window.LightweightCharts)return;
 const L=window.LightweightCharts,common={layout:{background:{type:'solid',color:'#101116'},textColor:'#c8c9d1'},grid:{vertLines:{color:'#242631'},horzLines:{color:'#242631'}},rightPriceScale:{borderColor:'#41434e'},timeScale:{borderColor:'#41434e',timeVisible:true,secondsVisible:true},crosshair:{mode:L.CrosshairMode.Normal}};
 priceChart=L.createChart(document.getElementById('priceChart'),{...common,width:document.getElementById('priceChart').clientWidth,height:310});
 candleSeries=priceChart.addSeries(L.CandlestickSeries,{upColor:'#4fe08b',downColor:'#ff5964',borderUpColor:'#4fe08b',borderDownColor:'#ff5964',wickUpColor:'#4fe08b',wickDownColor:'#ff5964'});
 diChart=L.createChart(document.getElementById('diChart'),{...common,width:document.getElementById('diChart').clientWidth,height:210});
 plusSeries=diChart.addSeries(L.LineSeries,{color:'#4fe08b',lineWidth:2,title:'+DI'});
 minusSeries=diChart.addSeries(L.LineSeries,{color:'#ff5964',lineWidth:2,title:'−DI'});
 fractalMarkers=L.createSeriesMarkers(candleSeries,[]);chartReady=true;
 const resize=()=>{const p=document.getElementById('priceChart'),d=document.getElementById('diChart');if(p)priceChart.applyOptions({width:p.clientWidth});if(d)diChart.applyOptions({width:d.clientWidth})};
 if(window.ResizeObserver){const ro=new ResizeObserver(resize);ro.observe(document.getElementById('priceChart'));ro.observe(document.getElementById('diChart'))}else window.addEventListener('resize',resize);
}
function chartDmi(candles){
 const n=14;let trE=null,pE=null,mE=null,prevH=null,prevL=null,prevC=null;const p=[],m=[];
 for(const c of candles){const h=+c.high,l=+c.low,cl=+c.close;if(prevC===null){p.push(null);m.push(null);prevH=h;prevL=l;prevC=cl;continue}
 const up=h-prevH,down=prevL-l,plus=up>down&&up>0?up:0,minus=down>up&&down>0?down:0,tr=Math.max(h-l,Math.abs(h-prevC),Math.abs(l-prevC));
 trE=trE===null?tr:trE+(tr-trE)/n;pE=pE===null?plus:pE+(plus-pE)/n;mE=mE===null?minus:mE+(minus-mE)/n;p.push(trE?100*pE/trE:null);m.push(trE?100*mE/trE:null);prevH=h;prevL=l;prevC=cl}
 return {p,m};
}
function updateCharts(candles,signal){
 if(!chartReady)initCharts();if(!chartReady||!Array.isArray(candles)||!candles.length)return;
 const valid=candles.filter(c=>Number.isFinite(+c.ts)&&['open','high','low','close'].every(k=>Number.isFinite(+c[k])));if(!valid.length)return;
 candleSeries.setData(valid.map(c=>({time:+c.ts,open:+c.open,high:+c.high,low:+c.low,close:+c.close})));
 const d=chartDmi(valid),pd=[],md=[];valid.forEach((c,i)=>{if(Number.isFinite(d.p[i]))pd.push({time:+c.ts,value:d.p[i]});if(Number.isFinite(d.m[i]))md.push({time:+c.ts,value:d.m[i]})});plusSeries.setData(pd);minusSeries.setData(md);
 const marks=[],period=2;for(let i=period;i<valid.length-period;i++){let hi=true,lo=true,ph=+valid[i].high,pl=+valid[i].low;for(let j=i-period;j<=i+period;j++){if(j===i)continue;if(+valid[j].high>=ph)hi=false;if(+valid[j].low<=pl)lo=false}if(i+period<valid.length-1){if(hi)marks.push({time:+valid[i].ts,position:'aboveBar',color:'#4fe08b',shape:'arrowUp',text:'PUT'});if(lo)marks.push({time:+valid[i].ts,position:'belowBar',color:'#ff5964',shape:'arrowDown',text:'CALL'})}}
 const last=valid[valid.length-1],side=signal&&signal.signal;if(side==='CALL'||side==='BUY'||side==='UP')marks.push({time:+last.ts,position:'aboveBar',color:'#ff5964',shape:'arrowDown',text:'CALL SIGNAL'});if(side==='PUT'||side==='SELL'||side==='DOWN')marks.push({time:+last.ts,position:'belowBar',color:'#4fe08b',shape:'arrowUp',text:'PUT SIGNAL'});
 marks.sort((a,b)=>a.time-b.time);fractalMarkers.setMarkers(marks);if(!chartsFitted){priceChart.timeScale().fitContent();diChart.timeScale().fitContent();chartsFitted=true;}
 document.getElementById('chartStatus').textContent=valid.length+' real candles • period-2 confirmed fractals • DI lines calculated from OHLC • '+(side==='CALL'?'BUY bias':side==='PUT'?'SELL bias':'no active signal');
}
let catalog={}, allAssetGroups={};
function filterAssets(){const q=document.getElementById("assetSearch").value.trim().toLowerCase();const sel=document.getElementById("market");const chosen=sel.value;sel.innerHTML="";for(const [group,items] of Object.entries(allAssetGroups)){const matches=items.filter(name=>name.toLowerCase().includes(q));if(!matches.length)continue;const o=document.createElement("optgroup");o.label=group;for(const name of matches){const op=document.createElement("option");op.value=name;op.textContent=name;o.append(op)}sel.append(o)}if([...sel.options].some(o=>o.value===chosen))sel.value=chosen;}
async function fetchJson(url,options={},timeoutMs=8000){
 const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),timeoutMs);
 try{const response=await fetch(url,{...options,signal:controller.signal,cache:'no-store'});if(!response.ok)throw new Error(url+' returned HTTP '+response.status);return await response.json();}
 finally{clearTimeout(timer);}
}
async function load(){
 const sel=document.getElementById("market"),tf=document.getElementById('tf');
 const results=await Promise.allSettled([fetchJson('/api/assets'),fetchJson('/api/timeframes')]);
 if(results[0].status==='fulfilled'){
  const a=results[0].value;catalog=a;allAssetGroups=a.categories||{};filterAssets();
  document.getElementById('catalog').textContent=a.count+' symbols • '+a.source+(a.complete_from_broker?' • broker catalog received':' • broker catalog pending');
 }else{
  document.getElementById('catalog').textContent='Market catalog temporarily unavailable • live dashboard will keep updating • '+results[0].reason.message;
 }
 if(results[1].status==='fulfilled'){
  const t=results[1].value;tf.innerHTML=Object.keys(t.timeframes||{}).map(x=>'<option value="'+x+'">'+x+'</option>').join('');
 }else{
  tf.innerHTML='<option value="10s">10s</option>';document.getElementById('catalog').textContent+=' • timeframe list unavailable; using 10s';
 }
 if([...sel.options].some(o=>o.value==='EURUSD_otc'))sel.value='EURUSD_otc';
 if([...tf.options].some(o=>o.value==='10s'))tf.value='10s';
}
let appliedAsset=null,appliedTimeframe=null;
async function apply(){
 const asset=document.getElementById('market').value;
 const timeframe=document.getElementById('tf').value;
 const r=await fetchJson('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({asset,timeframe})},15000);
 if(r.ok!==true){alert(r.error||'Could not apply selection');return false}
 appliedAsset=asset;appliedTimeframe=timeframe;activeGenerated=false;
 document.getElementById('result').textContent='Loading selected market history…';
 return true;
}
let generating=false,activeGenerated=false;
async function generate(){
 if(generating)return;
 generating=true;
 const b=document.getElementById('generate');b.disabled=true;b.textContent='RUNNING FULL DANTE ANALYSIS…';
 document.getElementById('result').textContent='Refreshing every analysis module from the selected market and timeframe…';
 setAgentPanelStatus('AGENT ANALYZING LIVE SNAPSHOT…');
 try{
  const asset=document.getElementById('market').value;
  const timeframe=document.getElementById('tf').value;
  if(asset!==appliedAsset||timeframe!==appliedTimeframe){
   const configured=await apply();
   if(!configured)throw new Error('Could not apply selected market/timeframe');
  }
  const r=await fetchJson('/api/generate',{method:'POST',cache:'no-store',headers:{'Cache-Control':'no-cache','Pragma':'no-cache'}},60000);
  if(!r||typeof r!=='object'||r.detail)throw new Error(r?.detail||'Invalid APEX response');
  renderApexResponse(r);
  activeGenerated=true;
  document.getElementById('result').textContent='DANTE generation #'+(r.generation_id??'—')+' • '+(r.closed_candles??0)+' closed real candles • '+(r.compute_ms??'—')+' ms • DI DIRECTION + DURATION • signal-only';
 }catch(e){document.getElementById('result').textContent='Could not generate: '+e.message;}
 finally{generating=false;b.disabled=false;b.textContent='⚔ GENERATE SIGNAL';}
}
window.danteGenerateSignal=generate;

function setAgentPanelStatus(message){const el=document.getElementById('agentPanelStatus');if(el)el.textContent=message;}
function renderDanteCommandCenter(response){
 const agent=response?.strategy_intelligence_agent||response?.background_diagnostics?.strategy_intelligence_agent||{};
 const live=agent.live_chart_analysis||response?.background_diagnostics?.live_chart_snapshot||{};
 const decision=agent.decision||response?.agent_final_decision||'WAIT';
 const strength=Number(agent.strength??response?.agent_final_strength??response?.score);
 const families=agent.families&&typeof agent.families==='object'?agent.families:{};
 const familyEntries=Object.entries(families);
 const color=side=>side==='CALL'?'#4fe08b':side==='PUT'?'#ff6873':'#ffd36a';
 const set=(id,value)=>{const el=document.getElementById(id);if(el)el.textContent=value;return el;};
 setAgentPanelStatus(agent.status==='CONFIRMED'?'AGENT DECISION READY':agent.status||'AGENT RETURNED WAIT');
 const decisionEl=set('agentDecision',decision);if(decisionEl)decisionEl.style.color=color(decision);
 set('agentStrength',Number.isFinite(strength)?strength.toFixed(1)+' / 100':'— / 100');
 set('agentFamiliesCount',(agent.active_families??familyEntries.filter(([,v])=>['CALL','PUT'].includes(v.direction)).length)+' / '+(familyEntries.length||7));
 set('agentAlignment',agent.family_alignment==null?'—':Number(agent.family_alignment).toFixed(1)+'%');
 set('agentReason',agent.reason||response?.reason||'No agent explanation was returned.');
 const liveText=[live.asset||response?.asset||'Market unavailable',live.timeframe||response?.timeframe||'Timeframe unavailable',live.source||'Live source unavailable','Price '+(live.current_price??'—'),'Tick age '+(live.tick_age_seconds==null?'—':Number(live.tick_age_seconds).toFixed(2)+'s'),'Forming candle '+(live.forming_candle_received?'RECEIVED':'NOT RECEIVED'),'Provisional evidence '+(live.forming_candle_used_as_provisional_evidence?'USED':'NOT USED'),'Closed candles '+(live.completed_candles_context??response?.closed_candles??'—')].join(' • ');
 set('agentLiveSnapshot',liveText);
 const familyHost=document.getElementById('agentFamilyRows');
 if(familyHost){familyHost.replaceChildren();if(!familyEntries.length){familyHost.textContent='No family breakdown was returned.';}else familyEntries.forEach(([name,row])=>{const line=document.createElement('div');line.style.cssText='display:flex;justify-content:space-between;gap:10px;padding:8px 0;border-bottom:1px solid #343540';const left=document.createElement('div');left.style.minWidth='0';const title=document.createElement('b');title.textContent=name;const detail=document.createElement('div');detail.className='muted';detail.style.whiteSpace='normal';detail.textContent=(row.member_count??(row.members||[]).length)+' readings • CALL '+(row.call_weight??0)+' / PUT '+(row.put_weight??0);left.append(title,detail);const right=document.createElement('b');right.style.cssText='white-space:nowrap';right.style.color=color(row.direction);right.textContent=(row.direction||'WAIT')+' • '+(Number(row.confidence||0)*100).toFixed(0)+'%';line.append(left,right);familyHost.append(line);});}
 const evidenceHost=document.getElementById('agentEvidenceRows');
 if(evidenceHost){evidenceHost.replaceChildren();const evidence=Array.isArray(agent.indicator_evidence)?agent.indicator_evidence:[];if(!evidence.length){evidenceHost.textContent='No directional evidence was returned.';}else evidence.slice(0,14).forEach(item=>{const line=document.createElement('div');line.style.cssText='display:flex;justify-content:space-between;gap:8px;padding:5px 0;border-bottom:1px solid #343540';const name=document.createElement('span');name.style.cssText='min-width:0;white-space:normal';name.textContent=(item.name||'Indicator')+' • '+(item.family||'');const side=document.createElement('b');side.style.cssText='white-space:nowrap;color:'+color(item.direction);side.textContent=(item.direction||'WAIT')+' '+(Number(item.weight||0)*100).toFixed(0)+'%';line.append(name,side);evidenceHost.append(line);});}
}
function renderApexResponse(r){
 if(!r||typeof r!=='object')return;
 activeGenerated=true;
 renderDanteCommandCenter(r);
 const signal=['CALL','PUT'].includes(r.signal)?r.signal:'WAIT';
 const score=Math.max(0,Math.min(100,Number(r.score)||0));
 const sideColor=signal==='CALL'?'#4fe08b':signal==='PUT'?'#ff5964':'#ffd36a';
 const sig=document.getElementById('sig');
 sig.textContent=signal==='CALL'?'CALL':signal==='PUT'?'PUT':'WAIT';
 sig.className='signal '+(signal==='CALL'?'up':signal==='PUT'?'down':'wait');
 document.getElementById('overallJudgment').textContent=score.toFixed(score%1?1:0)+' '+signal;
 document.getElementById('overallJudgment').style.color=sideColor;
 document.getElementById('overallDetail').textContent=(r.asset||'')+' • '+(r.timeframe||'')+' • '+(r.closed_candles??0)+' closed real candles • DI direction + duration engine';
 document.getElementById('confidence').textContent=score.toFixed(score%1?1:0)+' / 100';
 document.getElementById('scoreLabel').textContent=r.score_label||'DI LEADERSHIP';
 document.getElementById('scoreLabel').style.color=sideColor;
 const probability=null; // Direction and duration scores are not win probabilities.
 document.getElementById('winProbability').textContent=probability==null||!Number.isFinite(probability)?'—%':probability.toFixed(1)+'%';
 document.getElementById('probMeter').style.width=probability==null? '0%':Math.max(0,Math.min(100,probability))+'%';
 document.getElementById('probLabel').textContent=r.probability_label||'UNCALIBRATED — NO PROBABILITY';
 document.getElementById('probLabel').style.color=r.validated?'#4fe08b':'#ffd36a';
 document.getElementById('meter').style.width=score+'%';
 document.getElementById('duration').textContent=r.recommended_duration_seconds==null?'WAIT':r.recommended_duration_seconds+' sec';
 document.getElementById('momentumState').textContent=(r.expected_duration_candles==null?'Duration unavailable':r.expected_duration_candles+' estimated candles')+' • continuation '+(r.duration_confidence??0)+'%';
 const durationStrength=Number(r.duration_confidence)||0;
 const durationLabel=durationStrength>=80?'STRONG CONTINUATION':durationStrength>=60?'GOOD CONTINUATION':durationStrength>=40?'MIXED CONTINUATION':'WEAK / INSUFFICIENT';
 document.getElementById('superXVerdict').textContent=durationLabel;
 document.getElementById('superXScore').textContent=durationStrength.toFixed(1)+' / 100';
 document.getElementById('superXPoints').textContent=(r.expected_duration_candles??'—')+' candles';
 document.getElementById('superXMeter').style.width=durationStrength+'%';
 const durationSupport=Array.isArray(r.duration_support)?r.duration_support:[];
 document.getElementById('superXDetail').textContent=durationSupport.length?durationSupport.map(x=>x.indicator+': '+x.direction).join(' • '):'Waiting for supporting continuation readings.';
 document.getElementById('superXDuration').textContent='Expected continuation: '+(r.expected_duration_candles??'—')+' candles / '+(r.recommended_duration_seconds??'—')+' seconds. Estimate only.';
 document.getElementById('fakeoutRisk').textContent='CANDLE QUALITY';
 document.getElementById('fakeoutWarning').textContent=r.reason||'No directional edge; APEX abstains.';
 document.getElementById('candleQuality').textContent=r.entry_window||'—';
 document.getElementById('candleQuality').style.color=r.entry_window==='OPEN'?'#4fe08b':'#ffd36a';
 document.getElementById('candleQualityDetail').textContent=(r.entry_age_seconds==null?'Entry age unavailable':'Entry age '+r.entry_age_seconds+' sec')+' • '+(r.closed_candles??0)+' closed candles';
 const legacySide=r.di_direction||r.final_direction||'WAIT';
 document.getElementById('diAuthority').textContent=legacySide+' • PRIMARY DIRECTION';
 document.getElementById('diAuthority').style.color=legacySide==='CALL'?'#4fe08b':legacySide==='PUT'?'#ff5964':'#ffd36a';
 document.getElementById('diProjection').textContent=(r.expected_duration_candles??'—')+' estimated candles • '+(r.duration_confidence??0)+'% continuation alignment • '+(r.reason||'');
 document.getElementById('reason').textContent=r.reason||'';
 document.getElementById('apexEntryPrice').textContent=r.entry_price==null?'—':String(r.entry_price);
 document.getElementById('apexCountdown').textContent=r.valid_for_seconds==null?(r.expiry_seconds==null?'—':r.expiry_seconds+' sec'):r.valid_for_seconds+' sec';
  const entryClock=r.entry_timestamp?new Date(r.entry_timestamp*1000).toLocaleTimeString():'—';
  document.getElementById('apexTiming').textContent='Feed entry '+entryClock+' • expires in '+(r.valid_for_seconds??'—')+'s • candle age '+(r.entry_age_seconds??'—')+'s • '+(r.entry_window||'—')+' • feed age '+(r.feed_tick_age_seconds??'—')+'s • compute '+(r.compute_ms??'—')+' ms';
 document.getElementById('apexExpiryWarning').textContent=r.entry_window==='LATE'?'LATE ENTRY — wait for the next completed candle.':r.entry_window==='OPEN'?'Entry window open; verify the live quote before acting.':'Signal-only analysis; no order is placed.';
 const votes=Array.isArray(r.votes)?r.votes:[];
 document.getElementById('indicators').innerHTML=votes.length?votes.map(v=>'<div class="metric"><b>'+escapeChecklist(v.indicator||'APEX vote')+'</b><strong style="font-size:20px;color:'+(v.direction==='CALL'?'#4fe08b':v.direction==='PUT'?'#ff5964':'#ffd36a')+'">'+escapeChecklist(v.direction||'WAIT')+'</strong><span class="muted">'+escapeChecklist(v.points??0)+' / '+escapeChecklist(v.max_points??100)+' • '+escapeChecklist(v.detail||'')+'</span></div>').join(''):'<div class="muted">APEX feature votes will appear after a valid candle evaluation.</div>';
 document.getElementById('scoreBreakdown').textContent='Final Strategy Intelligence Agent strength '+score.toFixed(1)+'/100 • continuation confidence '+(r.duration_confidence??0)+'/100 • APEX is diagnostic only; neither score is a win probability.';
 const info=r.indicators||{};
 document.getElementById('apexDiagnostics').textContent='Background diagnostics age '+(r.background_diagnostics?.age_seconds??'—')+' sec • regime '+(info.regime||'—')+' • variance ratio '+(info.variance_ratio??'—')+' • volatility percentile '+(info.vol_percentile??'—');
 if(r.background_diagnostics?.advanced_features)renderAdvancedFeatures(r.background_diagnostics.advanced_features);
 if(r.background_diagnostics?.persistence)renderPersistence(r.background_diagnostics.persistence);
 if(r.background_diagnostics?.future_sight)renderFutureSight(r.background_diagnostics.future_sight);
 renderAnalysisChecklist(r);
 document.getElementById('legacyDiagnostic').textContent=JSON.stringify(r.legacy_engine||{},null,2);
}
async function refreshApexStatus(){
 try{
  const s=await fetchJson('/api/apex/status',{},7000);
  const v=s.validation||{};
  document.getElementById('apexTrainingStatus').textContent='Model status: '+(s.status|| (s.model_loaded?'LOADED':'UNCALIBRATED'))+' • '+(s.n_candles??0)+' stored candles'+(s.running?' • training in progress':'')+(s.error?' • '+s.error:'')+(v.validated?' • walk-forward validated':' • not validated');
 }catch(e){
  document.getElementById('apexTrainingStatus').textContent='Model status unavailable • '+e.message;
 }
}
async function trainApex(){
 const button=document.getElementById('trainApex');
 button.disabled=true;button.textContent='TRAINING APEX…';
 try{
  const r=await fetchJson('/api/apex/train',{method:'POST',headers:{'Content-Type':'application/json'}},10000);
  document.getElementById('apexTrainingStatus').textContent=(r.status|| (r.started?'TRAINING STARTED':'TRAINING'))+(r.n_candles==null?'':' • '+r.n_candles+' candles')+(r.error?' • '+r.error:'');
  await refreshApexStatus();
 }catch(e){document.getElementById('apexTrainingStatus').textContent='Training request failed • '+e.message;}
 finally{button.disabled=false;button.textContent='TRAIN APEX ON MY CANDLES';}
}

function escapeChecklist(value){return String(value??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));}

function renderFutureSight(fs){
 const host=document.getElementById('futureSightAnalysis');if(!host)return;
 const specs=[['Candle dominance','dominance'],['Momentum acceleration','momentum_acceleration'],['Swing structure','swing_structure'],['Wick rejection','wick_rejection'],['Breakout pressure','breakout_pressure'],['Reversal / continuation','reversal_continuation']];
 const used=Number(fs.candles_used||0),ready=!!fs.ready;
 const color=d=>d==='CALL'?'#4fe08b':d==='PUT'?'#ff5964':'#ffd36a';
 const rows=specs.map(([label,key])=>{const score=Number(fs[key]||0),direction=score>=0.12?'CALL':score<=-0.12?'PUT':'WAIT';const points=direction==='WAIT'?0:(30*Math.min(1,Math.abs(score))).toFixed(1);return '<div style="display:flex;justify-content:space-between;gap:8px;padding:8px 0;border-bottom:1px solid #343540"><span>'+label+'<div class="muted">Reading '+score.toFixed(3)+'</div></span><b style="color:'+color(direction)+';white-space:nowrap">'+direction+' • '+points+'/30</b></div>';}).join('');
 host.innerHTML='<div style="font-weight:bold;color:'+(ready?'#4fe08b':'#ffd36a')+';margin-bottom:8px">'+(ready?'30/30 COMPLETED CANDLES ANALYZED':'WAITING • '+used+'/30 COMPLETED CANDLES')+'</div>'+rows+'<div class="muted" style="margin-top:8px">'+(fs.status||'Six independent directional readings; neutral readings do not favor either side.')+'</div>';
}

function renderAdvancedFeatures(data){
 const host=document.getElementById('advancedFeatureAnalysis');if(!host)return;
 if(!data||!Object.keys(data).length){host.textContent='Waiting for feature analysis.';return;}
 const f=data.fakeout_prediction||{},p=data.candle_pattern_memory||{},r=data.market_regime||{},m=data.multi_timeframe||{},mem=data.signal_memory||{};
 const safe=escapeChecklist;const color=x=>x==='HIGH'?'#ff5964':x==='MEDIUM'?'#ffd36a':x==='LOW'?'#4fe08b':'#aeb4c0';
 const horizons=mem.horizons||{};
 const mtf=(m.aggregates||[]).map(x=>'<div style="display:flex;justify-content:space-between;padding:5px 0;border-bottom:1px solid #343540"><span>'+safe(x.aggregation)+'</span><b>'+safe(x.direction)+'</b></div>').join('');
 const warnings=(f.warnings||[]).map(x=>'<li>'+safe(x)+'</li>').join('');
 host.innerHTML='<div class="grid"><div><div class="muted">FAKEOUT RISK</div><b style="color:'+color(f.risk)+';font-size:22px">'+safe(f.risk||'—')+' • '+Number(f.score||0)+'/100</b><ul class="muted">'+warnings+'</ul></div><div><div class="muted">MARKET REGIME</div><b style="font-size:20px">'+safe(r.name||'—')+'</b><div class="muted">'+safe(r.confidence||0)+'% heuristic confidence</div><div class="muted">'+safe(r.reason||'')+'</div></div></div><hr style="border-color:#343540"><div><div class="muted">CANDLE DNA • HISTORICAL ANALOGS</div><b>'+safe(p.status||'—')+' • '+safe(p.matches||0)+' matches</b><div class="muted">Nearest similarity '+safe(p.nearest_similarity??'—')+' • average next-candle move '+safe(p.historical_follow_through??'—')+'</div><div class="muted">'+safe(p.description||'')+'</div></div><hr style="border-color:#343540"><div><div class="muted">MULTI-TIMEFRAME PROXY</div>'+mtf+'<div class="muted">'+safe(m.note||'')+'</div></div><hr style="border-color:#343540"><div><div class="muted">SIGNAL MEMORY • '+safe(mem.recorded_signals||0)+' recorded signals</div><div class="grid"><div><b>1 candle</b><div>'+safe(horizons['1']?.accuracy??'—')+(horizons['1']?.accuracy==null?'':'%')+' accuracy • '+safe(horizons['1']?.resolved||0)+' resolved</div></div><div><b>2 candles</b><div>'+safe(horizons['2']?.accuracy??'—')+(horizons['2']?.accuracy==null?'':'%')+' accuracy • '+safe(horizons['2']?.resolved||0)+' resolved</div></div></div><div class="muted">'+safe(mem.storage||'')+'</div></div><div class="muted" style="margin-top:8px">'+safe(data.accuracy_note||'')+' • Diagnostics add no votes and cannot change DI direction.</div>';
}
function renderPersistence(p){
 const host=document.getElementById('persistenceAnalysis');if(!host)return;
 const names=[['Efficiency','efficiency'],['DI expansion','di_expansion'],['Close power','close_power'],['Vol expansion','vol_expansion'],['Room to run','room']];
 const score=p.mpi==null?0:Math.max(0,Math.min(100,Number(p.mpi)||0));
 const mpi=score.toFixed(1);
 const label=score>=90?'DEVIL TRIGGER':score>=80?'EXCELLENT':score>=75?'GREAT':score>=70?'GOOD':'NOT STRONG';
 const regime=p.regime_hit_rate==null?'INSUFFICIENT RESOLVED SETUPS':(Number(p.regime_hit_rate)*100).toFixed(1)+'%';
 const direction=p.direction||'WAIT';
 const color=score>=90?'#ff5964':score>=80?'#4fe08b':score>=70?'#ffd36a':'#aeb4c0';
 const parts=p.components||{}; host.innerHTML='<div style="display:flex;justify-content:space-between;gap:8px;align-items:center;flex-wrap:wrap"><strong style="font-size:34px;color:'+color+'">'+mpi+'/100</strong><b style="color:'+color+';font-size:18px">'+label+'</b></div><div style="font-weight:bold;margin:4px 0 8px;color:'+color+'">'+direction+'</div><div class="muted">'+(p.status||'Fresh MPI diagnostic')+' • Recent resolved-setup hit rate: '+regime+'</div><div class="meter"><div class="fill" style="width:'+score+'%;background:'+color+'"></div></div>'+names.map(([label,key])=>'<div style="display:flex;justify-content:space-between;padding:5px 0;border-bottom:1px solid #343540"><span>'+label+'</span><b>'+((parts[key]===undefined)?'—':(Number(parts[key])*100).toFixed(0)+'%')+'</b></div>').join('')+'<div class="muted" style="margin-top:8px">MPI take: '+(p.take?'YES':'NO')+' • Persistence gate: '+(p.gate_enabled?'ON':'OFF')+'. MPI is a continuation-strength score, not a win probability.</div>';
}
function renderAnalysisChecklist(r){
 const host=document.getElementById('analysisChecklist');
 const supplied=Array.isArray(r.analysis_checklist)?r.analysis_checklist:[];
 const votes=Array.isArray(r.votes)?r.votes:[];
 const rows=supplied.length?supplied:[
  {name:'APEX decision gate',status:r.signal==='WAIT'?'BLOCKED':'PASS',direction:r.signal||'WAIT',detail:r.reason||'APEX evaluated the completed broker candles.',points:r.score??0,max_points:100},
  ...votes.map(v=>({name:v.indicator||'APEX feature',status:v.direction===r.signal&&r.signal!=='WAIT'?'ALIGNED':v.direction==='WAIT'?'WAIT':'CHECK',direction:v.direction||'WAIT',detail:v.detail||'APEX feature vote.',points:v.points??0,max_points:v.max_points??100}))
 ];
 if(!rows.length){host.textContent='No APEX checklist or feature-vote details were returned.';return;}
 const summary=r.checklist_summary||{};
 const color=status=>status==='ALIGNED'||status==='PASS'||status==='CONFIRMED'||status==='CLEAR'?'#4fe08b':status==='CHECK'||status==='PROVISIONAL / WAIT'||status==='WAIT'?'#ffd36a':'#a6a8b2';
 host.innerHTML='<div class="muted" style="margin-bottom:9px">'+escapeChecklist(summary.asset||r.asset)+' • '+escapeChecklist(summary.timeframe||r.timeframe)+' • '+rows.length+' checks • '+(summary.aligned||0)+' directional votes</div>'+rows.map(x=>{
  const status=escapeChecklist(x.status||'CHECK');
  const points=x.points===undefined?'':(' • '+escapeChecklist(x.points)+' / '+escapeChecklist(x.max_points));
  const direction=x.direction?(' • '+escapeChecklist(x.direction)):'';
  return '<div style="display:flex;justify-content:space-between;gap:10px;padding:9px 0;border-bottom:1px solid #343540"><div style="min-width:0"><b>'+escapeChecklist(x.name)+'</b><div class="muted" style="font-size:11px;white-space:normal;margin-top:3px">'+escapeChecklist(x.detail||'')+'</div></div><b style="white-space:nowrap;color:'+color(status)+'">'+status+direction+points+'</b></div>';
 }).join('');
}
function renderSignal(s){
 const raw=s.signal||"WAIT";const sig=raw==="CALL"?"UP":raw==="PUT"?"DOWN":raw;const el=document.getElementById("sig");el.textContent=sig;el.className="signal "+(sig==="UP"?"up":sig==="DOWN"?"down":"wait");
 const c=s.score??s.confidence??0;document.getElementById('confidence').textContent=c+' / 100 • '+(s.asset||'')+' • '+(s.timeframe||'');const overallSide=s.agent_final_decision||s.strategy_direction||s.signal||'WAIT';const overall=document.getElementById('overallJudgment');overall.textContent=c+' '+overallSide;overall.style.color=overallSide==='CALL'?'#4fe08b':overallSide==='PUT'?'#ff5964':'#ffd36a';const dd=s.direction_dominator||{};document.getElementById('overallDetail').textContent=(s.raw_score??0)+' / '+(s.score_max??1520)+' raw points • '+(s.signal==='WAIT'?'ACTION: WAIT — '+(s.fakeout_protection==='BLOCKED'?'candle safety block':'score below threshold'):'ACTION: '+s.signal+' signal cleared score and candle checks')+' • DI DOMINATOR +50 • DIRECTION DOMINATOR '+(dd.signal||'WAIT')+' '+(dd.score??0)+'/200 (CALL '+(dd.call_points??0)+' / PUT '+(dd.put_points??0)+')';
 const rank=s.score_label||(c>=90?'DEVIL TRIGGER':c>=80?'EXCELLENT':c>=75?'GREAT':c>=70?'GOOD':'SHAKY');
 const rankEl=document.getElementById('scoreLabel');rankEl.textContent=(s.agreement_label?s.agreement_label+' • ':'')+rank;
 rankEl.style.color=(s.agreement_count>=7)?'#22c55e':(s.agreement_count===6)?'#60a5fa':(s.agreement_count===5)?'#eab308':'#ff5964';
 const p=(s.win_probability===null||s.win_probability===undefined||!Number.isFinite(Number(s.win_probability)))?null:Number(s.win_probability);document.getElementById('winProbability').textContent=p===null?'—':p+'%';document.getElementById('probMeter').style.width=(p===null?0:p)+'%';document.getElementById('probLabel').textContent=s.probability_label||'UNCALIBRATED';document.getElementById('probLabel').style.color=/VALIDATED/i.test(s.probability_label||'')&&!/NOT VALIDATED/i.test(s.probability_label||'')?'#4fe08b':/NOT VALIDATED/i.test(s.probability_label||'')?'#ffd36a':'#ff5964';
 document.getElementById('meter').style.width=c+'%';
 document.getElementById('duration').textContent=s.recommended_duration_seconds==null?'WAIT':s.recommended_duration_seconds+' sec';
 document.getElementById('momentumState').textContent=(s.momentum_state||'—').replaceAll('_',' ');
 document.getElementById('fakeoutRisk').textContent=s.fakeout_risk||'—';
 document.getElementById('fakeoutWarning').textContent=s.fakeout_warning||'Monitoring DI movement';
 const cq=document.getElementById('candleQuality');
 cq.textContent=(s.candle_quality||'—')+' • '+(s.candle_quality_score??'—')+'/100';
 cq.style.color=s.candle_quality==='HIGH'?'#4fe08b':s.candle_quality==='GOOD'?'#60a5fa':s.candle_quality==='POOR'?'#ff5964':'#ffd36a';
 document.getElementById('candleQualityDetail').textContent='Body '+Math.round((s.candle_body_ratio||0)*100)+'% • opposing wick '+Math.round((s.opposing_wick_ratio||0)*100)+'% • protection '+(s.fakeout_protection||'—');
 const leader=s.di_direction||'WAIT';const di=s.di_direction||'WAIT';const auth=document.getElementById('diAuthority');
 auth.textContent=leader==='CALL'?'JUDGMENT LEADER • BUY':leader==='PUT'?'JUDGMENT LEADER • SELL':'NO CLEAR LEADER';
 auth.style.color=leader==='CALL'?'#4fe08b':leader==='PUT'?'#ff5964':'#ffd36a';
 if(leader!=='WAIT'&&di!==leader)auth.textContent+=' • DI DISAGREES — LOWER CONFIDENCE';
 const projection=(s.di_projection||'DI_UNCLEAR').replaceAll('_',' ');
 const stage=(s.setup_stage||'WAITING FOR DI SETUP').replaceAll('_',' ');
 const direction=(s.di_direction||'WAIT').replaceAll('CALL','BUY').replaceAll('PUT','SELL');
 const spread=s.di_spread==null?'':' • DI spread '+Number(s.di_spread).toFixed(2);
 const cross=s.projected_crossing_candles==null?'':' • estimated cross in '+s.projected_crossing_candles+' candles if current DI velocity persists';
 document.getElementById('diProjection').textContent=stage+' • '+direction+spread+' • '+projection+cross+' • DI is a high-weight input; the Strategy Intelligence Agent makes the final direction decision';
 const diGap=Number(s.di_spread);const gapValid=s.di_spread!=null&&Number.isFinite(diGap);const gapAbs=gapValid?Math.abs(diGap):0;const priorGap=Number(s.di_spread_prev);const priorValid=s.di_spread_prev!=null&&Number.isFinite(priorGap);const priorAbs=priorValid?Math.abs(priorGap):null;const gapChange=priorValid?gapAbs-priorAbs:null;const gapSquares=Math.min(10,Math.floor(gapAbs/3));const gapSide=gapValid?(diGap>0?'CALL':diGap<0?'PUT':'TIED'):'WAIT';const gapGrowing=gapChange!==null&&gapChange>0.05;const gapShrinking=gapChange!==null&&gapChange< -0.05;const gapTrend=gapGrowing?'GROWING':gapShrinking?'SHRINKING':gapChange===null?'TREND WAITING':'HOLDING STEADY';const diValues=s.indicators||{};const plus=Number(diValues.plus_di),minus=Number(diValues.minus_di),plusPrev=Number(diValues.plus_di_prev),minusPrev=Number(diValues.minus_di_prev);const plusValid=diValues.plus_di!=null&&Number.isFinite(plus),minusValid=diValues.minus_di!=null&&Number.isFinite(minus);const plusDelta=plusValid&&diValues.plus_di_prev!=null&&Number.isFinite(plusPrev)?plus-plusPrev:null;const minusDelta=minusValid&&diValues.minus_di_prev!=null&&Number.isFinite(minusPrev)?minus-minusPrev:null;const paintLine=(selector,value,delta,color)=>{const count=value==null?0:Math.min(10,Math.floor(Math.max(0,value)/3));document.querySelectorAll(selector).forEach(el=>{const n=Number(el.getAttribute(selector.slice(1,-1)));const lit=n<=count;el.style.background=lit?color:'#252a33';el.style.borderColor=color;el.style.opacity=lit?'1':'0.55';});};const plusGapProxy=!plusValid&&gapValid&&gapSide==='CALL'?gapAbs:null;const minusGapProxy=!minusValid&&gapValid&&gapSide==='PUT'?gapAbs:null;const plusBarValue=plusValid?plus:plusGapProxy;const minusBarValue=minusValid?minus:minusGapProxy;paintLine('[data-plus-square]',plusBarValue,plusDelta,'#258b59');paintLine('[data-minus-square]',minusBarValue,minusDelta,'#b63848');document.getElementById('plusDiValue').textContent=plusValid?plus.toFixed(2):'—';document.getElementById('minusDiValue').textContent=minusValid?minus.toFixed(2):'—';const lineTrend=(delta)=>delta===null?'slope unavailable':delta>0.05?'GROWING +'+delta.toFixed(2):delta< -0.05?'FALLING '+delta.toFixed(2):'HOLDING STEADY';document.getElementById('plusDiTrend').textContent=(plusBarValue!==null?Math.min(10,Math.floor(plusBarValue/3))+'/10 squares • ':'')+(plusGapProxy!==null?'gap-control proxy • raw +DI unavailable':lineTrend(plusDelta));document.getElementById('minusDiTrend').textContent=(minusBarValue!==null?Math.min(10,Math.floor(minusBarValue/3))+'/10 squares • ':'')+(minusGapProxy!==null?'gap-control proxy • raw −DI unavailable':lineTrend(minusDelta));const gapReadout=document.getElementById('diSeparationReadout');gapReadout.textContent=gapValid?(gapSide+' • '+gapAbs.toFixed(2)+' DI GAP • '+gapTrend):'WAITING FOR DI DATA';gapReadout.style.color=gapSide==='CALL'?'#4fe08b':gapSide==='PUT'?'#ff6873':'#ffd36a';document.querySelectorAll('[data-gap-square]').forEach(el=>{const n=Number(el.dataset.gapSquare);el.style.background=n<=gapSquares?(gapSide==='CALL'?'#258b59':gapSide==='PUT'?'#b63848':'#8a7335'):'#252a33';el.style.borderColor=n<=gapSquares?(gapGrowing?'#ffffff':gapSide==='CALL'?'#4fe08b':gapSide==='PUT'?'#ff6873':'#ffd36a'):'#58616c';el.style.opacity=gapShrinking&&n<=gapSquares?'0.55':'1';});const gapTier=gapAbs>=27?'VERY WIDE':gapAbs>=21?'STRONG':gapAbs>=15?'GOOD':gapAbs>=9?'BUILDING':'NARROW';const gapChangeText=gapChange===null?'change unavailable':(gapChange>0?'+':'')+gapChange.toFixed(2)+' DI since prior candle';const gapControl=gapSide==='CALL'?'+DI BUY PRESSURE IN CONTROL':gapSide==='PUT'?'−DI SELL PRESSURE IN CONTROL':'NO DI SIDE IN CONTROL';const gapControlColor=gapSide==='CALL'?'#4fe08b':gapSide==='PUT'?'#ff5964':'#ffd36a';const gapCard=document.getElementById('diSeparationCard');gapCard.style.borderColor=gapControlColor;gapCard.style.boxShadow='inset 0 0 0 1px '+gapControlColor+'33';document.getElementById('diSeparationDetail').innerHTML='<b style="color:'+gapControlColor+'">CONTROL: '+gapControl+'</b><br>Gap: '+gapTier+' • '+gapSquares+'/10 squares • '+gapTrend+' ('+gapChangeText+') • Green = CALL control (+DI above −DI); red = PUT control (−DI above +DI). Individual line growth feeds DI Dominator.';
const sx=s.wide_x_momentum||{};const sxColor=sx.strength_label==='STRONG'?'#4fe08b':sx.strength_label==='MODERATE'?'#ffd36a':'#ff6873';
 const sxVerdict=document.getElementById('superXVerdict');sxVerdict.textContent=sx.verdict||'WAITING FOR DI CROSS';sxVerdict.style.color=sxColor;
 document.getElementById('superXScore').textContent=(sx.score??'—')+' / 100 • '+(sx.strength_label||'UNRATED');
 document.getElementById('superXPoints').textContent=(sx.points??'—')+' / '+(sx.max_points??300)+' pts';
 document.getElementById('superXMeter').style.width=Math.max(0,Math.min(100,Number(sx.score)||0))+'%';
 document.getElementById('superXDetail').textContent='Selected '+(sx.selected_timeframe_seconds??'—')+'s timeframe • DI gap '+(sx.gap??'—')+' • gap velocity '+(sx.gap_velocity??'—')+' • acceleration '+(sx.gap_acceleration??'—')+' • Williams '+(sx.williams_r_confirms?'CONFIRMS':'NO')+' • Bulls '+(sx.bulls_power_confirms?'CONFIRMS':'NO');
 document.getElementById('superXDuration').textContent='Estimated continuation window: '+(sx.expected_hold_seconds==null?'not established':sx.expected_hold_seconds+' seconds')+' • This is an estimate, not a guarantee.';

 document.getElementById('reason').textContent=s.reason||'';
}
function renderLiveDiDiagnostics(stateSnapshot){
 const signal=stateSnapshot?.signal||{};
 const values=stateSnapshot?.indicators||{};
 const plus=values.plus_di,minus=values.minus_di;
 const plusPrev=values.plus_di_prev,minusPrev=values.minus_di_prev;
 const valid=x=>x!==null&&x!==undefined&&Number.isFinite(Number(x));
 const p=valid(plus)?Number(plus):null,m=valid(minus)?Number(minus):null;
 const pp=valid(plusPrev)?Number(plusPrev):null,mp=valid(minusPrev)?Number(minusPrev):null;
 const gap=valid(signal.di_spread)?Number(signal.di_spread):(p!==null&&m!==null?p-m:null);
 const prior=valid(values.di_spread_prev)?Number(values.di_spread_prev):null;
 const side=gap===null?'WAIT':gap>0?'CALL':gap<0?'PUT':'TIED';
 const leader=signal.di_direction||side;
 const authority=document.getElementById('diAuthority');
 if(authority){authority.textContent=leader+' • DI DIAGNOSTIC ONLY';authority.style.color=leader==='CALL'?'#4fe08b':leader==='PUT'?'#ff5964':'#ffd36a';}
 const projection=document.getElementById('diProjection');
 if(projection)projection.textContent=(signal.di_direction_basis||'DI leader not established')+' • gap '+(gap===null?'—':gap.toFixed(2))+' • '+(signal.di_spread_state||'DI diagnostic; APEX remains primary');
 const readout=document.getElementById('diSeparationReadout');
 if(readout){readout.textContent=gap===null?'DI DATA UNAVAILABLE':side+' • '+Math.abs(gap).toFixed(2)+' DI GAP'+(prior===null?'':' • '+(Math.abs(gap)>Math.abs(prior)?'WIDENING':Math.abs(gap)<Math.abs(prior)?'CONTRACTING':'STEADY'));readout.style.color=side==='CALL'?'#4fe08b':side==='PUT'?'#ff6873':'#ffd36a';}
 const plusValue=document.getElementById('plusDiValue'),minusValue=document.getElementById('minusDiValue');
 if(plusValue)plusValue.textContent=p===null?'—':p.toFixed(2);
 if(minusValue)minusValue.textContent=m===null?'—':m.toFixed(2);
 const delta=(now,old)=>now===null||old===null?null:now-old;
 const pd=delta(p,pp),md=delta(m,mp);
 const trend=d=>d===null?'slope unavailable':d>0.05?'GROWING +'+d.toFixed(2):d< -0.05?'FALLING '+d.toFixed(2):'HOLDING STEADY';
 const pt=document.getElementById('plusDiTrend'),mt=document.getElementById('minusDiTrend');
 if(pt)pt.textContent=trend(pd);if(mt)mt.textContent=trend(md);
 const paint=(selector,value,color)=>{const count=value===null?0:Math.min(10,Math.floor(Math.max(0,value)/3));document.querySelectorAll(selector).forEach(el=>{const n=Number(el.getAttribute(selector.slice(1,-1)));el.style.background=n<=count?color:'#252a33';el.style.borderColor=color;el.style.opacity=n<=count?'1':'0.55';});};
 paint('[data-plus-square]',p,'#258b59');paint('[data-minus-square]',m,'#b63848');
 const squares=Math.min(10,Math.floor(Math.abs(gap||0)/3));
 document.querySelectorAll('[data-gap-square]').forEach(el=>{const n=Number(el.dataset.gapSquare);el.style.background=n<=squares?(side==='CALL'?'#258b59':side==='PUT'?'#b63848':'#8a7335'):'#252a33';});
}
let polling=false;
async function poll(){
 if(generating||polling)return;
 polling=true;
 try{
 const [s,h]=await Promise.all([fetchJson('/api/state',{},7000),fetchJson('/api/health',{},7000)]);
 if(generating)return; // A poll started before Generate must never overwrite its fresh response.
 renderLiveDiDiagnostics(s);
 if(!activeGenerated&&s.generated){renderApexResponse(s.generated);}
 updateCharts(s.candles||[],s.generated||{});
 document.getElementById("status").textContent="Feed: "+(h.feed_connected?"CONNECTED":"DISCONNECTED")+" • Auth: "+(h.authenticated?"OK":"NOT VERIFIED")+" • Auth configured: "+h.auth_configured+" • Live price: "+(s.price??"—")+" • Auto-trading: OFF"+(h.last_feed_error?" • "+h.last_feed_error:"");
 }catch(e){
  document.getElementById("status").textContent="Dashboard reconnecting • "+e.message+" • Auto-trading: OFF";
 }finally{polling=false;}
}
poll();
refreshApexStatus();
setInterval(poll,5000);
load().catch(e=>{document.getElementById('catalog').textContent='Catalog load failed • dashboard remains live • '+e.message;});
</script></body></html>""")