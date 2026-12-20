import asyncio
import logging
import json
import time
import threading
import math
import os
import urllib.request
from contextlib import asynccontextmanager
import pandas as pd
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse
from config import APP_NAME, TIMEFRAMES, ASSETS, WS_URL, AUTH_JSON, DEFAULT_ASSET, DEFAULT_TIMEFRAME
from candles import CandleBuilder
from pocket_feed import PocketOptionFeed
from indicators import calculate
from engine import DMCSignalEngine
from momentum_persistence import MomentumPersistence
from di_fractal_filter import DIFractalFilter, build_events, label_events
from feature_lab import DanteFeatureLab
import outcomes

logging.basicConfig(level=logging.INFO)

@asynccontextmanager
async def lifespan(app):
    await startup()
    try:
        yield
    finally:
        await shutdown()

app = FastAPI(title=APP_NAME, lifespan=lifespan)
API_TOKEN = os.getenv("API_TOKEN", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
ALERT_COOLDOWN_CANDLES = max(1, int(os.getenv("ALERT_COOLDOWN_CANDLES", "2")))
last_alert_candle = {}

def _authorized(request):
    return not API_TOKEN or request.headers.get("authorization", "") == "Bearer " + API_TOKEN

def _send_telegram(message):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    try:
        payload = json.dumps({"chat_id": TELEGRAM_CHAT_ID, "text": message}).encode("utf-8")
        req = urllib.request.Request("https://api.telegram.org/bot" + TELEGRAM_BOT_TOKEN + "/sendMessage",
                                     data=payload, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=8) as response:
            response.read()
    except Exception:
        logging.getLogger("dmc.telegram").exception("Telegram alert failed")
state = {
    "asset": DEFAULT_ASSET,
    "timeframe": DEFAULT_TIMEFRAME,
    "price": None,
    "last_tick": 0,
    "market_ts": 0,
    "locked_signal_candle_ts": None,
    "last_saved_candle_ts": 0,
    "preview": {"label": "PREVIEW, NOT A SIGNAL", "values": {}},
    "signal": {"signal": "WAIT", "confidence": 0, "reason": "Waiting for live feed"},
    "indicators": {},
    "persistence": {"trigger": False, "direction": None, "mpi": None, "regime_hit_rate": None, "take": False, "components": None},
    "advanced_features": {},
    "advanced_features_candle_ts": None,
    "di_fractal_ai": {"trigger": False, "direction": None, "p_continue": None,
                      "take": False, "status": "WAITING FOR REAL CANDLE HISTORY",
                      "events": 0, "trained": False},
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

builder = CandleBuilder(TIMEFRAMES.get(DEFAULT_TIMEFRAME, 10),
                        candle_capacity(TIMEFRAMES.get(DEFAULT_TIMEFRAME, 10)))
# Keep the live indicator buffer small; the AI gets a separate real-candle archive.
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
    on_history_asset(state["asset"], TIMEFRAMES[state["timeframe"]], items)

def on_history_asset(asset, period, items):
    with refresh_mutex:
        if str(asset or "").lower() != str(state["asset"]).lower():
            return
        if int(period or 0) != TIMEFRAMES[state["timeframe"]]:
            return
        loaded = builder.load_candles(items)
        di_fractal_builder.load_candles(items)
        history_asset = state["asset"]
        history_timeframe = state["timeframe"]
        seconds = TIMEFRAMES[history_timeframe]
        market_ts = float(state.get("market_ts") or 0)
        closed_history = [c for c in builder.snapshot()
                          if int(c.get("ts", 0)) + seconds <= market_ts] if market_ts else []
    if loaded:
        if closed_history:
            try:
                outcomes.save_candles(history_asset, history_timeframe, closed_history)
            except Exception:
                logging.getLogger("dmc.outcomes").exception("Could not persist late-arriving closed candle history")
        request_refresh()

def on_tick(asset, price, ts):
    # Normalize broker symbols consistently before matching the active market.
    incoming = str(asset or "").strip().lstrip("#").lower()
    selected = str(state["asset"] or "").strip().lstrip("#").lower()
    if not incoming or incoming != selected:
        return
    state["price"] = price
    state["last_tick"] = time.time()
    market_ts = float(ts or 0)
    if market_ts > 10_000_000_000:
        market_ts /= 1000.0
    state["market_ts"] = market_ts
    builder.update(price, market_ts)
    di_fractal_builder.update(price, market_ts)
    seconds = TIMEFRAMES[state["timeframe"]]
    last_saved = int(state.get("last_saved_candle_ts") or 0)
    for candle in builder.snapshot():
        candle_ts = int(candle.get("ts", 0))
        if candle_ts > last_saved and candle_ts + seconds <= market_ts:
            outcomes.save_candle(state["asset"], state["timeframe"], candle)
            last_saved = candle_ts
    state["last_saved_candle_ts"] = last_saved
    try:
        outcomes.resolve_due(state["asset"], price, now_ts=market_ts)
    except Exception:
        logging.getLogger("dmc.outcomes").exception("Could not resolve due signal outcomes")
    request_refresh()

def evaluate_persistence(snapshot=None):
    # Reuse the exact candle snapshot used by refresh() so MPI and the
    # indicator engine cannot report values from different ticks.
    snapshot = builder.snapshot() if snapshot is None else snapshot
    # Use broker candle timestamps first; if timestamp alignment yields no
    # closed bars, fall back to the ordered history excluding its newest bucket.
    # This prevents a broker timestamp/timeframe offset from silently feeding
    # an empty frame (which made every MPI component display 0%).
    seconds = TIMEFRAMES[state["timeframe"]]
    now_bucket = int((state.get("market_ts") or 0) // seconds) * seconds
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


di_fractal_training_lock = threading.Lock()
di_fractal_training_state = {"running": False}

def _train_di_fractal_background(frame, latest_ts, train_key, event_count):
    global di_fractal_model, di_fractal_last_train_ts, di_fractal_last_train_key, di_fractal_status
    try:
        candidate = DIFractalFilter(di_period=14, fractal_window=3, expiry=2,
                                    payout=0.85, threshold=0.58, adx_smooth=7)
        candidate.fit(frame, verbose=False)
        if train_key == (state["asset"], state["timeframe"]):
            di_fractal_model = candidate
            di_fractal_last_train_ts = latest_ts
            di_fractal_last_train_key = train_key
            di_fractal_status = f"TRAINED • {event_count} RESOLVED REAL EVENTS"
    except Exception as exc:
        logging.getLogger("dmc.di_fractal_ai").exception("DI Fractal AI background training failed")
        di_fractal_status = f"TRAINING ERROR • {type(exc).__name__}: {exc}"
    finally:
        with di_fractal_training_lock:
            di_fractal_training_state["running"] = False


def _evaluate_di_fractal_ai_uncached(snapshot):
    global di_fractal_model, di_fractal_last_train_ts, di_fractal_last_attempt_ts, di_fractal_last_train_key, di_fractal_status
    seconds = TIMEFRAMES[state["timeframe"]]
    now_bucket = int((state.get("market_ts") or 0) // seconds) * seconds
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
        if len(events) >= 60:
            with di_fractal_training_lock:
                if not di_fractal_training_state["running"]:
                    di_fractal_training_state["running"] = True
                    threading.Thread(
                        target=_train_di_fractal_background,
                        args=(frame.copy(), latest_ts, train_key, len(events)),
                        daemon=True,
                    ).start()
        else:
            di_fractal_status = (f"QUICK START • {len(events)}/60 RESOLVED EVENTS • "
                                 "PROVISIONAL LIVE READ • TRAINING CONTINUES ON REAL CANDLES")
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
    now_bucket = int((state.get("market_ts") or 0) // seconds) * seconds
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


def _refresh_unlocked():
    snapshot = builder.snapshot()
    seconds = TIMEFRAMES[state["timeframe"]]
    market_ts = float(state.get("market_ts") or 0)
    closed = [x for x in snapshot if int(x.get("ts", 0)) + seconds <= market_ts]
    preview_result = calculate(snapshot, seconds, now_ts=market_ts) if snapshot else {"ready": False, "values": {}}
    state["preview"] = {"label": "PREVIEW, NOT A SIGNAL",
                        "ready": bool(preview_result.get("ready")),
                        "values": preview_result.get("values", {})}
    feed_ok = bool(feed and feed.connected and feed.authenticated)
    tick_age = time.time() - state["last_tick"] if state.get("last_tick") else None
    if not feed_ok or tick_age is None or tick_age > 2 * seconds:
        reason = ("WAIT: feed disconnected or unauthenticated; signal withheld" if not feed_ok
                  else "WAIT: latest broker tick is older than two candle lengths; signal withheld")
        state["signal"] = {"signal": "WAIT", "score": 0, "confidence": 0, "reason": reason,
                           "votes": [], "automatic_execution": False, "mode": "SIGNAL_ONLY"}
        return
    if not closed:
        state["signal"] = {"signal": "WAIT", "score": 0, "confidence": 0,
                           "reason": "WAIT: no completed broker candle yet",
                           "votes": [], "automatic_execution": False, "mode": "SIGNAL_ONLY"}
        return
    latest_closed = closed[-1]
    candle_ts = int(latest_closed.get("ts", 0))
    if candle_ts == state.get("locked_signal_candle_ts"):
        return
    result = calculate(closed, seconds, now_ts=market_ts)
    if not result.get("ready"):
        state["indicators"] = result.get("values", {})
        state["signal"] = {"signal": "WAIT", "score": 0, "confidence": 0,
                           "reason": result.get("reason", "Waiting for closed-candle history"),
                           "votes": [], "automatic_execution": False, "mode": "SIGNAL_ONLY"}
        return
    values = result.get("values") or {}
    values["outcome_stats"] = outcomes.stats_by_bucket(state["asset"], state["timeframe"])
    state["indicators"] = values
    state["persistence"] = evaluate_persistence(closed)
    try:
        values["di_fractal_ai"] = evaluate_di_fractal_ai(di_fractal_builder.snapshot())
        state["di_fractal_ai"] = values["di_fractal_ai"]
    except Exception:
        logging.getLogger("dmc.refresh").exception("DI/fractal evaluation failed")
        values["di_fractal_ai"] = {"trigger": False, "direction": None, "take": False,
                                   "status": "DI FRACTAL ANALYSIS UNAVAILABLE"}
    try:
        evaluated = engine.evaluate(result, state["persistence"])
        state["signal"] = evaluated if isinstance(evaluated, dict) else {
            "signal": "WAIT", "score": 0, "confidence": 0,
            "reason": "Signal engine returned no result; signal withheld",
            "votes": [], "automatic_execution": False, "mode": "SIGNAL_ONLY"}
    except Exception:
        logging.getLogger("dmc.engine").exception("Signal engine evaluation failed; withholding signal")
        state["signal"] = {"signal": "WAIT", "score": 0, "confidence": 0,
                           "reason": "Engine error; signal withheld", "votes": [],
                           "automatic_execution": False, "mode": "SIGNAL_ONLY"}
    state["signal"]["momentum_persistence"] = state["persistence"]
    state["signal"]["preview_label"] = "PREVIEW, NOT A SIGNAL"
    if candle_ts != state.get("advanced_features_candle_ts"):
        feature_values = dict(values)
        feature_values["di_direction"] = state["signal"].get("di_direction", "WAIT")
        state["advanced_features"] = feature_lab.analyze(
            closed, feature_values, state["signal"], state["asset"], state["timeframe"])
        state["advanced_features_candle_ts"] = candle_ts
    state["signal"]["advanced_features"] = state["advanced_features"]
    state["locked_signal_candle_ts"] = candle_ts
    side = state["signal"].get("signal")
    if side in ("CALL", "PUT"):
        expiry = int(state["signal"].get("recommended_duration_seconds") or seconds * 2)
        entry_reference = (snapshot[-1].get("open") if snapshot and
                           int(snapshot[-1].get("ts", 0)) > candle_ts else None)
        new_signal_logged = False
        if entry_reference is None:
            logging.getLogger("dmc.outcomes").warning(
                "Signal %s at candle %s is locked but has no next-candle open; outcome logging skipped",
                side, candle_ts)
        else:
            try:
                _, new_signal_logged = outcomes.log_signal(
                    state["asset"], state["timeframe"], side,
                    state["signal"].get("score", 0), entry_reference,
                    expiry, state["signal"].get("votes", []), candle_ts=candle_ts,
                    expires_at=candle_ts + seconds + expiry, return_created=True)
            except Exception:
                logging.getLogger("dmc.outcomes").exception("Could not log locked signal")
        previous_alert = last_alert_candle.get(state["asset"])
        if entry_reference is not None and new_signal_logged and TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID and (
                previous_alert is None or candle_ts - previous_alert >= ALERT_COOLDOWN_CANDLES * seconds):
            valid_until = candle_ts + seconds + expiry
            message = (f"DANTE SIGNAL • {state['asset']} • {state['timeframe']}\\n"
                       f"{side} • score {state['signal'].get('score', 0)}\\n"
                       f"Entry reference: {entry_reference}\\n"
                       f"Valid until: {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime(valid_until))}")
            threading.Thread(target=_send_telegram, args=(message,), daemon=True).start()
            last_alert_candle[state["asset"]] = candle_ts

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

async def startup():
    global feed, feed_task, refresh_event, refresh_task
    refresh_event = asyncio.Event()
    async def refresh_worker():
        while True:
            try:
                # A timeout is intentional: if the websocket disconnects and
                # stops producing ticks, the dashboard must still age out the
                # previous signal instead of leaving a stale CALL/PUT displayed.
                try:
                    await asyncio.wait_for(refresh_event.wait(), timeout=1.0)
                except asyncio.TimeoutError:
                    pass
                await asyncio.sleep(0.25)
                refresh_event.clear()
                await asyncio.to_thread(refresh)
            except asyncio.CancelledError:
                raise
            except Exception:
                logging.getLogger("dmc.refresh").exception("Background refresh failed")
    refresh_task = asyncio.create_task(refresh_worker())
    feed = PocketOptionFeed(WS_URL, AUTH_JSON, on_tick, on_history,
                            asset=state["asset"], period=TIMEFRAMES[state["timeframe"]],
                            on_history_asset=on_history_asset, on_assets=on_assets)
    feed_task = asyncio.create_task(feed.run())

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

@app.get("/api/stats")
async def api_stats(asset: str = None, timeframe: str = None):
    return outcomes.stats_by_bucket(asset, timeframe)

@app.get("/api/state")
async def api_state():
    return {
        **state, "candles": builder.snapshot()[-120:],
        "automatic_execution": False, "mode": "SIGNAL_ONLY",
        "feed_connected": bool(feed and feed.connected),
        "authenticated": bool(feed and feed.authenticated),
    }

@app.post("/api/generate")
async def generate(request: Request):
    if not _authorized(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    global generate_sequence
    generate_sequence += 1
    request_id = generate_sequence
    requested_at = time.time()
    # Ask Pocket Option for a fresh real-candle window on every manual Generate.
    # The websocket feed remains the only source; no synthetic candles are added.
    history_requested = False
    if feed:
        try:
            history_requested = await feed.request_history()
            if history_requested:
                await asyncio.sleep(0.65)
        except Exception:
            logging.getLogger("dmc.generate").exception("Manual broker history request failed")
    # Pause background refreshes, wait for any in-flight calculation, then
    # force a complete recalculation from the newest available broker snapshot.
    generate_in_progress.set()
    try:
        await asyncio.to_thread(_refresh_with_priority)
    finally:
        generate_in_progress.clear()
    signal_result = dict(state["signal"])
    signal_result["generation_id"] = request_id
    values = state.get("indicators", {})
    candles = builder.snapshot()
    votes = signal_result.get("votes", [])
    age = time.time() - state["last_tick"] if state["last_tick"] else None
    required = values.get("required_candles")
    history_ok = bool(values.get("history_ready"))
    checklist = [
        {"name": "Selected market and timeframe", "status": "PASS",
         "detail": f'{state["asset"]} • {state["timeframe"]} • evaluated using selected timeframe'},
        {"name": "Live broker feed", "status": "PASS" if feed and feed.connected and feed.authenticated else "CHECK",
         "detail": f'connected={bool(feed and feed.connected)} • authenticated={bool(feed and feed.authenticated)} • last tick age={round(age, 1) if age is not None else "unknown"}s'},
        {"name": "Real candle history", "status": "PASS" if history_ok else "WAIT",
         "detail": f'{len(candles)} real candles available' + (f' • {required} required' if required else '')},
    ]
    for vote in votes:
        direction = vote.get("direction", "WAIT")
        points = vote.get("points", 0)
        checklist.append({
            "name": vote.get("indicator", "Indicator"),
            "status": "ALIGNED" if direction in ("CALL", "PUT") and points >= float(vote.get("max_points") or 0) * DMCSignalEngine.COUNT_MIN_FRACTION else "NO VOTE",
            "direction": direction, "points": points,
            "max_points": vote.get("max_points", 0),
            "detail": vote.get("detail", ""),
        })
    checklist.extend([
        {"name": "Fractal timing",
         "status": "CONFIRMED" if any(v.get("indicator") == "Fractal" and "CONFIRMED" in v.get("detail", "") for v in votes) else "PROVISIONAL / WAIT",
         "detail": "Confirmed Fractal(2) waits for two right-side candles; an early candidate can earn partial credit after one closed right-side candle."},
        {"name": "Candle quality and fakeout protection",
         "status": signal_result.get("fakeout_protection", "WAIT"),
         "detail": f'quality={signal_result.get("candle_quality", "UNKNOWN")} • risk={signal_result.get("fakeout_risk", "UNKNOWN")}'},
    ])
    signal_result["analysis_checklist"] = checklist
    signal_result["checklist_summary"] = {
        "items": len(checklist),
        "aligned": sum(1 for item in checklist if item.get("status") == "ALIGNED"),
        "timeframe": state["timeframe"], "asset": state["asset"],
    }
    return {
        **signal_result, "momentum_persistence": state.get("persistence", {}),
        "indicators": values, "future_sight": values.get("future_sight", {}),
        "candles": candles[-120:],
        "persistence_gate_enabled": USE_PERSISTENCE_GATE,
        "di_fractal_ai": state.get("di_fractal_ai", {}),
        "asset": state["asset"], "timeframe": state["timeframe"],
        "price": state["price"], "candle_count": len(candles),
        "generated_at": time.time(),
        "generation_id": request_id,
        "generation_requested_at": requested_at,
        "broker_history_requested": history_requested,
        "latest_candle_ts": candles[-1].get("ts") if candles else None,
        "history_analysis": "LATEST REAL BROKER CANDLE HISTORY" if history_ok else "WAITING FOR REAL BROKER HISTORY",
        "live_tick_age": age, "feed_connected": bool(feed and feed.connected),
        "authenticated": bool(feed and feed.authenticated),
        "automatic_execution": False, "mode": "SIGNAL_ONLY",
    }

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
    if not _authorized(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    body = await request.json()
    asset = body.get("asset", state["asset"])
    tf = body.get("timeframe", state["timeframe"])
    known = set(x for group in ASSETS.values() for x in group) | set(broker_assets)
    if asset not in known:
        return {"ok": False, "error": "Unknown asset. Refresh the broker catalog first."}
    if tf not in TIMEFRAMES:
        return {"ok": False, "error": "Unsupported timeframe."}
    global di_fractal_model, di_fractal_last_train_ts, di_fractal_last_attempt_ts, di_fractal_last_train_key
    global di_fractal_status, di_fractal_builder, builder, _di_fractal_cache_key, _di_fractal_cache_value
    with refresh_mutex:
        di_fractal_model = None
        di_fractal_last_train_ts = None
        di_fractal_last_attempt_ts = None
        di_fractal_last_train_key = None
        di_fractal_status = "WAITING FOR NEW MARKET HISTORY"
        _di_fractal_cache_key = None
        _di_fractal_cache_value = None
        state.update(asset=asset, timeframe=tf, price=None, last_tick=0, market_ts=0,
                     locked_signal_candle_ts=None, last_saved_candle_ts=0,
                     preview={"label": "PREVIEW, NOT A SIGNAL", "values": {}},
                     persistence={"trigger": False, "direction": None, "mpi": None, "take": False},
                     signal={"signal": "WAIT", "score": 0, "confidence": 0,
                             "reason": "Loading selected market", "votes": [],
                             "automatic_execution": False, "mode": "SIGNAL_ONLY"},
                     indicators={}, advanced_features={}, advanced_features_candle_ts=None,
                     di_fractal_ai={"trigger": False, "direction": None, "p_continue": None,
                                    "take": False, "status": di_fractal_status,
                                    "events": 0, "trained": False})
        builder = CandleBuilder(TIMEFRAMES[tf], candle_capacity(TIMEFRAMES[tf]))
        di_fractal_builder = CandleBuilder(TIMEFRAMES[tf], 5000)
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
<div class="metric" style="margin:10px 0;border-color:#2f8d66"><span class="muted">JUDGMENT DIRECTION • DI PRIMARY</span><strong id="diAuthority" style="font-size:20px;color:#4fe08b">WAITING</strong><span class="muted" id="diProjection">Measuring crossover strength and continuation</span></div><div class="metric" id="diSeparationCard" style="margin:10px 0;border:1px solid #398c78"><b>DI SPREAD • SEPARATION DISTANCE</b><strong id="diSeparationReadout" style="display:block;font-size:22px;margin:7px 0">WAITING FOR +DI / −DI</strong><div style="margin:8px 0"><div style="display:flex;justify-content:space-between"><b style="color:#4fe08b">+DI • BUY PRESSURE</b><strong id="plusDiValue">—</strong></div><div id="plusDiSquares" style="display:grid;grid-template-columns:repeat(10,minmax(0,1fr));gap:5px;margin:6px 0"><span data-plus-square="1" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="2" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="3" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="4" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="5" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="6" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="7" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="8" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="9" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-plus-square="10" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span></div><span class="muted" id="plusDiTrend">Waiting for +DI slope</span></div><div style="margin:8px 0"><div style="display:flex;justify-content:space-between"><b style="color:#ff5964">−DI • SELL PRESSURE</b><strong id="minusDiValue">—</strong></div><div id="minusDiSquares" style="display:grid;grid-template-columns:repeat(10,minmax(0,1fr));gap:5px;margin:6px 0"><span data-minus-square="1" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="2" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="3" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="4" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="5" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="6" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="7" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="8" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="9" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-minus-square="10" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span></div><span class="muted" id="minusDiTrend">Waiting for −DI slope</span></div><div id="diSeparationSquares" style="display:grid;grid-template-columns:repeat(10,minmax(0,1fr));gap:5px;margin:9px 0"><span data-gap-square="1" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="2" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="3" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="4" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="5" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="6" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="7" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="8" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="9" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span><span data-gap-square="10" style="height:16px;border-radius:4px;border:1px solid #58616c;background:#252a33;display:block"></span></div><span class="muted" id="diSeparationDetail">Each square = 3 DI points • top-line growth earns DI Dominator points; the leader sets direction.</span></div><div class="metric" id="superXCard" style="margin:12px 0;border:2px solid #9b6cff;background:linear-gradient(110deg,#21182d,#171820)"><span class="muted">AI SUPER X • 300-POINT SELECTED-TIMEFRAME CONTINUATION ENGINE</span><strong id="superXVerdict" style="font-size:24px;color:#ffd36a">WAITING FOR DI CROSS</strong><div style="display:flex;justify-content:space-between;gap:10px;margin-top:8px"><b id="superXScore" style="font-size:28px">— / 100</b><b id="superXPoints">— / 300 pts</b></div><div class="meter"><div id="superXMeter" class="fill" style="background:#9b6cff"></div></div><span class="muted" id="superXDetail">Analyzes DI gap, velocity, acceleration, timeframe persistence, Williams %R and Bulls Power.</span><div class="muted" id="superXDuration" style="margin-top:7px">Expected continuation window: not established</div></div>
<p id="reason" class="muted">Waiting for live market data.</p><button class="generate" id="generate" onclick="generate()">⚔ GENERATE SIGNAL</button>
<p class="muted" id="result"></p><div class="metric" style="margin:12px 0;border-color:#b37a31"><b>FUTURE SIGHT • LAST 30 COMPLETED CANDLES • SIX VOTES</b><div id="futureSightAnalysis" style="margin-top:10px"><span class="muted">Press GENERATE SIGNAL to run Future Sight on the latest 30 real broker candles.</span></div></div><div class="metric" style="margin:12px 0;border-color:#7c65b5"><b>DANTE ADVANCED INTELLIGENCE • PATTERN / FAKEOUT / MTF / MEMORY</b><div id="advancedFeatureAnalysis" style="margin-top:10px"><span class="muted">Waiting for real broker candles and the next analysis refresh.</span></div></div><div class="metric" style="margin:12px 0;border-color:#3c8c72"><b>MOMENTUM PERSISTENCE • MPI 0–100</b><div class="muted">DI 14 • ADX smoothing 7 • fractal window 3 • threshold 60 • regime minimum 50% • gate OFF by default</div><div id="persistenceAnalysis" style="margin-top:10px"><span class="muted">Press GENERATE SIGNAL to calculate MPI from the latest completed real candles.</span></div></div><div class="metric" style="margin-top:12px"><b>GENERATE ANALYSIS CHECKLIST</b><div id="analysisChecklist" style="margin-top:10px"><span class="muted">Press GENERATE SIGNAL to inspect every scored component against the selected market and timeframe.</span></div></div></div>
<div class="panel chart-panel"><b>LIVE PRICE CHART • REAL POCKET OPTION CANDLES</b><div class="chart-legend"><span class="legend-sell">▼ RED DOWN = CALL confirmed fractal</span><span class="legend-buy">▲ GREEN UP = PUT confirmed fractal</span></div><div id="priceChart" class="chart"></div><div class="chart-divider"></div><b>DI DIRECTIONAL LINES • +DI / −DI</b><div class="chart-legend"><span class="legend-buy">+DI • bullish pressure</span><span class="legend-sell">−DI • bearish pressure</span></div><div id="diChart" class="chart di-chart"></div><p class="muted" id="chartStatus">Waiting for real broker candles…</p></div>
<div class="panel"><b>INDICATOR CONFLUENCE</b><p id="previewStatus" class="muted">PREVIEW, NOT A SIGNAL</p><div id="previewValues" class="grid" style="margin:8px 0"></div><div id="indicators" class="grid" style="margin-top:12px"></div><div id="scoreBreakdown" style="margin-top:14px"></div></div>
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
async function apply(){
 const r=await fetchJson('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({asset:document.getElementById('market').value,timeframe:document.getElementById('tf').value})},10000);
 if(r.ok!==true){alert(r.error||'Could not apply selection');return}
 document.getElementById('result').textContent='Loading selected market history…';
}
let generating=false;
async function generate(){
 if(generating)return;
 generating=true;
 const b=document.getElementById('generate');b.disabled=true;b.textContent='CHECKING INDICATORS…';
 document.getElementById('sig').textContent='CHECKING';
 document.getElementById('sig').className='signal wait';
 document.getElementById('reason').textContent='Requesting the latest real Pocket Option candles and recalculating Dante…';
 document.getElementById('result').textContent='Starting fresh analysis request…';
 document.getElementById('analysisChecklist').innerHTML='<span class="muted">Requesting latest broker candles, then recalculating DI, fractals, Future Sight and all confirmations…</span>';
 try{const r=await fetchJson('/api/generate?request='+Date.now(),{method:'POST',cache:'no-store',headers:{'Cache-Control':'no-cache'}},90000);
 if(!r||typeof r!=='object'||r.detail){throw new Error(r?.detail||'Invalid analysis response')}renderSignal({...r,...(r.indicators||{})});renderAnalysisChecklist(r);renderFutureSight(r.future_sight||{});renderPersistence(r.momentum_persistence||{});renderAdvancedFeatures(r.advanced_features||{});updateCharts(r.candles||[],r);document.getElementById("result").textContent="Fresh analysis #"+(r.generation_id??"—")+" • "+r.candle_count+" real candles • "+(r.broker_history_requested?"broker history requested":"broker history request unavailable")+" • refreshed "+new Date((r.generated_at||Date.now()/1000)*1000).toLocaleTimeString()+" • "+(r.live_tick_age===null?"No live tick received":"last tick "+r.live_tick_age.toFixed(1)+"s ago")+" • "+(r.feed_connected?"feed connected":"feed not connected")+" • "+(r.authenticated?"authenticated":"not authenticated");
 }catch(e){document.getElementById('analysisChecklist').textContent='Checklist unavailable: '+e.message;document.getElementById('result').textContent='Could not generate: '+e.message}
 finally{generating=false;b.disabled=false;b.textContent='⚔ GENERATE SIGNAL'}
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
 const names=[['Efficiency','efficiency'],['ADX rising','adx_rising'],['DI expansion','di_expansion'],['Close power','close_power'],['Vol expansion','vol_expansion'],['Room to run','room']];
 const score=p.mpi==null?0:Math.max(0,Math.min(100,Number(p.mpi)||0));
 const mpi=score.toFixed(1);
 const label=score>=90?'DEVIL TRIGGER':score>=80?'EXCELLENT':score>=75?'GREAT':score>=70?'GOOD':'NOT STRONG';
 const regime=p.regime_hit_rate==null?'INSUFFICIENT RESOLVED SETUPS':(Number(p.regime_hit_rate)*100).toFixed(1)+'%';
 const direction=p.direction||'WAIT';
 const color=score>=90?'#ff5964':score>=80?'#4fe08b':score>=70?'#ffd36a':'#aeb4c0';
 const parts=p.components||{}; host.innerHTML='<div style="display:flex;justify-content:space-between;gap:8px;align-items:center;flex-wrap:wrap"><strong style="font-size:34px;color:'+color+'">'+mpi+'/100</strong><b style="color:'+color+';font-size:18px">'+label+'</b></div><div style="font-weight:bold;margin:4px 0 8px;color:'+color+'">'+direction+'</div><div class="muted">'+(p.status||'Fresh MPI diagnostic')+' • Recent resolved-setup hit rate: '+regime+'</div><div class="meter"><div class="fill" style="width:'+score+'%;background:'+color+'"></div></div>'+names.map(([label,key])=>'<div style="display:flex;justify-content:space-between;padding:5px 0;border-bottom:1px solid #343540"><span>'+label+'</span><b>'+((parts[key]===undefined)?'—':(Number(parts[key])*100).toFixed(0)+'%')+'</b></div>').join('')+'<div class="muted" style="margin-top:8px">MPI take: '+(p.take?'YES':'NO')+' • Persistence gate: '+(p.gate_enabled?'ON':'OFF')+'. MPI is a continuation-strength score, not a win probability.</div>';
}
function renderAnalysisChecklist(r){
 const rows=r.analysis_checklist||[];const host=document.getElementById('analysisChecklist');
 if(!rows.length){host.textContent='No checklist data returned. Verify live candle history.';return;}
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
 const preview=s.preview||{};const previewNode=document.getElementById('previewStatus');if(previewNode)previewNode.textContent=(preview.label||'PREVIEW, NOT A SIGNAL')+' • '+(preview.ready?'LIVE INDICATOR PREVIEW READY':'WAITING FOR LIVE PREVIEW');
 const pv=preview.values||{};const previewFields=[['+DI',pv.plus_di],['−DI',pv.minus_di],['ATR EXPANSION',pv.atr_expansion_ratio],['BBW',pv.bbw_width],['LIVE PRICE',pv.price]];const previewHost=document.getElementById('previewValues');if(previewHost)previewHost.innerHTML=previewFields.map(([label,value])=>'<div class="metric"><span class="muted">'+label+'</span><strong>'+((value===null||value===undefined)?'—':(typeof value==='number'?value.toFixed(2):value))+'</strong></div>').join('');
 const raw=s.signal||"WAIT";const sig=raw==="CALL"?"UP":raw==="PUT"?"DOWN":raw;const el=document.getElementById("sig");el.textContent=sig;el.className="signal "+(sig==="UP"?"up":sig==="DOWN"?"down":"wait");
 const c=s.score??s.confidence??0;document.getElementById('confidence').textContent=c+' / 100 • '+(s.asset||'')+' • '+(s.timeframe||'');const overallSide=s.di_direction||'WAIT';const overall=document.getElementById('overallJudgment');overall.textContent=c+' '+overallSide;overall.style.color=overallSide==='CALL'?'#4fe08b':overallSide==='PUT'?'#ff5964':'#ffd36a';const dd=s.direction_dominator||{};document.getElementById('overallDetail').textContent=(s.raw_score??0)+' / '+(s.score_max??1520)+' raw points • '+(s.signal==='WAIT'?'ACTION: WAIT — '+(s.fakeout_protection==='BLOCKED'?'candle safety block':'score below threshold'):'ACTION: '+s.signal+' signal cleared score and candle checks')+' • DI DOMINATOR +50 • DIRECTION DOMINATOR '+(dd.signal||'WAIT')+' '+(dd.score??0)+'/200 (CALL '+(dd.call_points??0)+' / PUT '+(dd.put_points??0)+')';
 const rank=s.score_label||(c>=90?'DEVIL TRIGGER':c>=80?'EXCELLENT':c>=75?'GREAT':c>=70?'GOOD':'SHAKY');
 const rankEl=document.getElementById('scoreLabel');rankEl.textContent=(s.agreement_label?s.agreement_label+' • ':'')+rank;
 rankEl.style.color=(s.agreement_count>=7)?'#22c55e':(s.agreement_count===6)?'#60a5fa':(s.agreement_count===5)?'#eab308':'#ff5964';
 const p=s.win_probability==null?null:(Number.isFinite(Number(s.win_probability))?Number(s.win_probability):null);document.getElementById('winProbability').textContent=p===null?'—':p+'%';document.getElementById('probMeter').style.width=(p===null?0:p)+'%';document.getElementById('probLabel').textContent=s.probability_label||'Model estimate — not historically calibrated';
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
 document.getElementById('diProjection').textContent=stage+' • '+direction+spread+' • '+projection+cross+' • DI chooses direction; other indicators confirm';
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
let polling=false;
async function poll(){
 if(generating||polling)return;
 polling=true;
 try{
 const [s,h]=await Promise.all([fetchJson('/api/state',{},7000),fetchJson('/api/health',{},7000)]);
 if(generating)return; // A poll started before Generate must never overwrite its fresh response.
 renderSignal({...s.indicators,...s.signal,asset:s.asset,timeframe:s.timeframe});renderPersistence(s.persistence||{});renderAdvancedFeatures(s.advanced_features||s.signal?.advanced_features||{});
 updateCharts(s.candles||[],s.signal||{});
 const z=s.signal||{};
 const scoreSide=z.di_direction||'WAIT';const scoreSummary='<div style="padding:12px;margin:10px 0;border:1px solid #8b5960;border-radius:9px;background:#21191e"><div class="muted">OVERALL DIRECTIONAL SCORE</div><strong style="font-size:28px;color:'+(scoreSide==='CALL'?'#4fe08b':scoreSide==='PUT'?'#ff5964':'#ffd36a')+'">'+(z.score??0)+' / 100 • '+scoreSide+'</strong><div class="muted">'+(z.raw_score??0)+' / '+(z.score_max??1170)+' aligned points • ACTION '+(z.signal||'WAIT')+' • '+(z.score_label||'SHAKY')+'</div></div>';const warnings=Array.isArray(z.conflict_warnings)?z.conflict_warnings:[];const warningHtml=warnings.length?'<div style="padding:10px;margin:10px 0;border:1px solid #a87932;border-radius:8px;background:#251f16;color:#ffd58a"><b>⚠ DANTE CONFLICT CHECK</b>'+warnings.map(w=>'<div style="margin-top:5px">• '+escapeChecklist(w)+'</div>').join('')+'</div>':'';document.getElementById('scoreBreakdown').innerHTML=warningHtml+'<b class="muted">DANTE JUDGMENT • '+(z.votes||[]).length+' SCORED VOTES • '+(z.score_max??1170)+'-POINT BUDGET • DISPLAYED STRENGTH NORMALIZED TO 100 • CANDLE QUALITY / FAKEOUT FILTER</b>'+scoreSummary+((z.votes||[]).map(x=>'<div style="padding:9px 0;border-bottom:1px solid #343540"><div style="display:flex;justify-content:space-between;gap:10px"><span>'+x.indicator+' <small style="letter-spacing:0;color:#a6a8b2">• '+x.direction+'</small></span><b>'+(x.points??0)+' / '+(x.max_points??0)+'</b></div>'+((x.indicator==='DIRECTION DOMINATOR'||x.indicator==='BUYER vs SELLER DOMINANCE AI')?'<div class="muted" style="font-size:11px;white-space:normal;margin-top:5px">'+escapeChecklist(x.detail||'')+'</div>':'')+'</div>').join('')||'<p class="muted">Waiting for enough real candles to calculate indicator scores.</p>');
 const v=s.indicators||{};document.getElementById('indicators').innerHTML=['future_sight_candles_used','future_sight_ready','jaw','teeth','lips','adx','plus_di','minus_di','di_spread','di_spread_strength','di_spread_state','di_velocity','di_acceleration','di_crossover_status','di_crossover_target','di_crossover_eta_candles','di_crossover_eta_seconds','di_persistence_status','di_persistence_confidence','di_expected_hold_candles','di_expected_hold_seconds','di_recent_cross_flips','di_completed_spreads_used','supreme_side','supreme_strength','supreme_stage','supreme_spread_macd','supreme_roc','supreme_components','supreme_macd_fast','supreme_macd_slow','supreme_macd_signal','supreme_roc_lookback','supreme_persistence_lookback','supreme_normalization_lookback','supreme_velocity_scale','supreme_acceleration_scale','supreme_spread_macd_scale','supreme_roc_scale','di_spread_prev','ema9','ema21','macd_hist','aroon_up','aroon_down','osma_hist','fractal_up_arrow','fractal_down_arrow','fractal_early_up_arrow','fractal_early_down_arrow','fractal_period','aroon_period','osma_fast','osma_slow','osma_signal_period','selected_timeframe_seconds','reference_timeframe_seconds','indicator_scale_factor','required_candles','available_candles','history_ready','reference_trade_duration_seconds','vortex_plus','vortex_minus','vortex_spread','vortex_period','vortex_plus_prev','vortex_minus_prev','vortex_spread_prev2','vortex_velocity','vortex_acceleration','vortex_projected_spread','vortex_projected_side','vortex_cross_approaching','vortex_cross_eta_candles','bollinger_upper','bollinger_middle','bollinger_lower','bollinger_close','bollinger_period','bollinger_deviation','bollinger_width','bollinger_width_prev','bollinger_middle_slope','bollinger_expanding','bollinger_squeeze','bollinger_position','bollinger_false_breakout_side','bbw_period','bbw_deviation','bbw_width','bbw_width_prev','bbw_change_5_pct','bbw_slope','bbw_slope_pct','bbw_acceleration','bbw_expansion_ratio','bbw_expanding','bbw_accelerating','bbw_squeeze','bbw_squeeze_release','flow_efficiency_ratio','flow_efficiency_ratio_prev','flow_choppiness','flow_side','flow_er_period','flow_chop_period','flow_momentum_exhaustion'].map(k=>'<div><span class="muted">'+(k==='fractal_up_arrow'?'GREEN UP ARROW = PUT':k==='fractal_down_arrow'?'RED DOWN ARROW = CALL':k==='fractal_last_arrow_side'?'LAST CONFIRMED FRACTAL SIDE':k==='fractal_last_arrow_age'?'LAST CONFIRMED FRACTAL AGE (CANDLES)':k==='fractal_period'?'FRACTAL SETTING':k==='di_persistence_confidence'?'DI PERSISTENCE SCORE (HEURISTIC)':k.replaceAll('_',' ').toUpperCase())+'</span><br><b>'+(v[k]??'—')+'</b></div>').join('');
 document.getElementById("status").textContent="Feed: "+(h.feed_connected?"CONNECTED":"DISCONNECTED")+" • Auth: "+(h.authenticated?"OK":"NOT VERIFIED")+" • Auth configured: "+h.auth_configured+" • Live price: "+(s.price??"—")+" • Auto-trading: OFF"+(h.last_feed_error?" • "+h.last_feed_error:"");
 }catch(e){
  document.getElementById("status").textContent="Dashboard reconnecting • "+e.message+" • Auto-trading: OFF";
 }finally{polling=false;}
}
poll();
setInterval(poll,5000);
load().catch(e=>{document.getElementById('catalog').textContent='Catalog load failed • dashboard remains live • '+e.message;});
</script></body></html>""")