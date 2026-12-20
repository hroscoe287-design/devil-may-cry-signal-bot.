import asyncio
import json
import logging
import struct
import time
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import websockets

log = logging.getLogger("alucard.feed")
# Keep high-volume feed diagnostics off on the Render free tier.
log.setLevel(logging.INFO)


class PocketOptionFeed:
    """Signal-only Pocket Option market feed."""

    def __init__(self, url, auth_json, on_tick, on_history=None, asset="EURUSD_otc", period=60, assets=None, on_history_asset=None, on_assets=None):
        self.url = url
        self.auth_json = auth_json or ""
        self.on_tick = on_tick
        self.on_history = on_history
        self.asset = asset
        self.assets = set(str(x).lstrip("#") for x in (assets or [asset]))
        self.assets.add(str(asset).lstrip("#"))
        self.period = int(period)
        self.on_history_asset = on_history_asset
        self.on_assets = on_assets
        self.running = False
        self.connected = False
        self.authenticated = False
        self.last_tick = 0
        self.last_market_ts = 0.0
        self.last_tick_latency_ms = None
        self.last_tick_source = ""
        self.last_error = ""
        self.ws = None
        self._update_stream_samples = 0
        self._update_stream_rejected_samples = 0
        self._update_assets_samples = 0
        self._region_index = 0
        self._reconnect_requested = False

    def _url(self):
        raw = self.url.strip()
        if not raw:
            raw = "wss://api-us-south.po.market/socket.io/?EIO=4&transport=websocket"
        parsed = urlparse(raw)
        hosts = ["api-eu.po.market", "api-msk.po.market", "api-spb.po.market", "api-us-north.po.market", "api-us-south.po.market"]
        if parsed.netloc in hosts:
            host = hosts[self._region_index % len(hosts)]
            raw = urlunparse((parsed.scheme or "wss", host, parsed.path or "/socket.io/", "", parsed.query, ""))
        p = urlparse(raw)
        q = parse_qs(p.query)
        q["EIO"] = ["4"]
        q["transport"] = ["websocket"]
        return urlunparse((p.scheme or "wss", p.netloc, p.path or "/socket.io/", "", urlencode(q, doseq=True), ""))

    def _auth_payload(self):
        if not self.auth_json.strip():
            return None
        raw = self.auth_json.strip()
        data = None
        if raw.startswith("42"):
            try:
                packet = json.loads(raw[2:])
                if isinstance(packet, list) and len(packet) >= 2 and packet[0] == "auth":
                    data = packet[1]
            except Exception:
                data = None
        else:
            try:
                data = json.loads(raw)
            except Exception:
                data = {"session": raw}
        if isinstance(data, list):
            data = data[1] if len(data) >= 2 and data[0] == "auth" else None
        if isinstance(data, dict) and "command" in data:
            data = data.get("data") or {}
        if not isinstance(data, dict):
            log.error("PO_AUTH_JSON must be a Pocket Option auth object; received %s", type(data).__name__)
            return None

        # Pocket Option's chart socket expects the browser's session-based
        # auth frame. A sessionToken-only / chart-socket object is not valid.
        payload = dict(data)
        required = ("session", "uid", "isDemo")
        missing = [key for key in required if key not in payload or payload.get(key) in (None, "")]
        if missing:
            safe_keys = sorted(str(k) for k in payload.keys())[:20]
            log.error(
                "PO_AUTH_JSON has the wrong/incomplete auth shape; missing=%s present_keys=%s. "
                "Use the complete outgoing browser auth frame with session, uid, and isDemo.",
                missing, safe_keys,
            )
            return None
        if not isinstance(payload.get("session"), str) or len(payload["session"].strip()) < 10:
            log.error("PO_AUTH_JSON session field is not a valid session string")
            return None
        try:
            int(payload["uid"])
        except (TypeError, ValueError):
            log.error("PO_AUTH_JSON uid field is not numeric")
            return None
        if str(payload.get("isDemo")) not in {"0", "1", "True", "False"}:
            log.error("PO_AUTH_JSON isDemo field must be 0 or 1")
            return None

        # Normalize optional current Pocket Option auth fields without
        # changing the captured session/account identity.
        payload.setdefault("platform", 2)
        payload.setdefault("isFastHistory", True)
        payload.setdefault("isOptimized", True)
        log.info(
            "PO_AUTH_JSON shape validated: session_present=true uid_present=true "
            "isDemo=%s platform=%s",
            payload.get("isDemo"), payload.get("platform"),
        )
        return payload

    def _auth_packets(self):
        """Return auth frames in safest-to-most-normalized order."""
        packets = []
        raw = self.auth_json.strip()
        if raw.startswith("42"):
            try:
                packet = json.loads(raw[2:])
                if isinstance(packet, list) and len(packet) >= 2 and packet[0] == "auth":
                    # Never send a captured frame whose payload lacks the
                    # session-based fields required by the chart socket.
                    if self._auth_payload() is not None:
                        packets.append(raw)
            except Exception:
                pass
        payload = self._auth_payload()
        if payload is not None:
            rebuilt = "42" + json.dumps(["auth", payload], separators=(",", ":"))
            if rebuilt not in packets:
                packets.append(rebuilt)
        return packets

    def auth_packet(self):
        packets = self._auth_packets()
        return packets[0] if packets else None

    def _event_packet(self, event, payload):
        return "42" + json.dumps([event, payload], separators=(",", ":"))

    def _wire_asset(self, asset=None):
        """Return the symbol format expected by Pocket Option's wire protocol."""
        name = str(asset or self.asset)
        upper = name.upper().lstrip("#")
        stock_symbols = {"AAPL", "MSFT", "AMZN", "TSLA", "GOOGL", "META", "NFLX", "NVDA", "VISA", "BA", "AMD", "INTC", "PFE", "COIN", "BABA", "MCD", "PYPL", "CSCO", "JPM", "JNJ", "XOM", "AXP", "FB", "VIX", "CITI", "GME", "PLTR", "MARA"}
        if upper in stock_symbols or (upper.endswith("_OTC") and upper[:-4] in stock_symbols):
            return "#" + name.lstrip("#")
        return name.lstrip("#")

    @staticmethod
    def _display_asset(asset):
        return str(asset).lstrip("#") if asset is not None else asset

    async def _subscribe(self, ws):
        # Only subscribe to the currently selected market.
        wire_asset = self._wire_asset(self.asset)
        await ws.send(self._event_packet("subscribeSymbol", {"asset": wire_asset}))
        await ws.send(self._event_packet("changeSymbol", {
            "asset": wire_asset,
            "period": self.period,
        }))
        await ws.send(self._event_packet("subfor", {"asset": wire_asset}))
        # Explicitly request a real broker candle window so the indicator
        # engine can initialize instead of waiting indefinitely for history.
        end_time = int(time.time())
        end_time -= end_time % max(1, self.period)
        await ws.send(self._event_packet("loadHistoryPeriod", {
            "asset": wire_asset,
            "index": end_time,
            "time": end_time,
            "offset": 5000,
            "period": self.period,
        }))
        log.info("Pocket Option market subscription sent; timeframe=%ss", self.period)

    async def request_history(self):
        """Request a fresh window of real broker candles for the active subscription."""
        if not (self.ws and self.connected and self.authenticated):
            return False
        end_time = int(time.time())
        end_time -= end_time % max(1, self.period)
        await self.ws.send(self._event_packet("loadHistoryPeriod", {
            "asset": self._wire_asset(self.asset),
            "index": end_time,
            "time": end_time,
            "offset": 5000,
            "period": self.period,
        }))
        log.info("Manual Generate requested fresh broker candle history: %s/%ss",
                 self.asset, self.period)
        return True

    async def change_subscription(self, asset, period):
        """Switch the live Pocket Option subscription without restarting the service."""
        try:
            period = int(period)
        except (TypeError, ValueError):
            raise ValueError("Invalid timeframe period")

        if not asset:
            raise ValueError("Asset is required")

        self.asset = str(asset).lstrip("#")
        self.period = period
        # Keep exactly one active subscription: the currently selected asset.
        # This prevents stale subscriptions from consuming the feed and makes
        # Apply reliably switch the live stream to the selected instrument.
        self.assets = {self.asset}

        if self.ws and self.connected and self.authenticated:
            # A live changeSymbol command can be acknowledged without the
            # broker actually switching its history/tick stream. Reconnect
            # cleanly so authentication and the initial history request are
            # performed with the newly selected asset and timeframe.
            self._reconnect_requested = True
            log.info(
                "Pocket Option market changed to %s/%ss; reconnecting to load fresh broker history",
                self.asset,
                self.period,
            )
            await self.ws.close(code=1000, reason="Market/timeframe changed")
            return True

        log.info(
            "Pocket Option subscription queued for reconnect: %s/%ss",
            self.asset,
            self.period,
        )
        return False

    async def _keepalive(self, ws):
        while self.running:
            try:
                await ws.send(self._event_packet("ps", {}))
                await asyncio.sleep(15)
            except asyncio.CancelledError:
                raise
            except Exception:
                return

    def _number(self, value):
        try:
            value = float(value)
            return value if value > 0 else None
        except (TypeError, ValueError):
            return None

    def _replace_placeholders(self, value, attachments):
        if isinstance(value, dict):
            if value.get("_placeholder") is True and isinstance(value.get("num"), int):
                idx = value["num"]
                if 0 <= idx < len(attachments):
                    return attachments[idx]
                return value
            return {k: self._replace_placeholders(v, attachments) for k, v in value.items()}
        if isinstance(value, list):
            return [self._replace_placeholders(v, attachments) for v in value]
        return value

    def _decode_socket_packet(self, msg):
        if isinstance(msg, bytes):
            return None
        if not isinstance(msg, str) or (not msg.startswith("42") and not msg.startswith("45")):
            return None
        raw = msg[2:]
        attachments = 0
        if msg.startswith("45"):
            dash = raw.find("-")
            if dash < 1:
                return None
            try:
                attachments = int(raw[:dash])
            except ValueError:
                return None
            raw = raw[dash + 1:]
        try:
            packet = json.loads(raw)
        except Exception:
            return None
        if not isinstance(packet, list) or not packet:
            return None
        # Some current Pocket Option servers emit acknowledgement events
        # without a second data argument (for example ["auth/success"]).
        body = packet[1] if len(packet) > 1 else {}
        return str(packet[0]), body, attachments

    async def _handshake(self, ws):
        try:
            first = await asyncio.wait_for(ws.recv(), timeout=15)
        except asyncio.TimeoutError as exc:
            raise RuntimeError(f"Engine.IO handshake timed out at {urlparse(ws.remote_address[0] if False else self._url()).netloc}") from exc
        if isinstance(first, bytes):
            first = first.decode("utf-8", "ignore")
        if not str(first).startswith("0"):
            raise RuntimeError(f"unexpected Engine.IO handshake: {str(first)[:120]}")
        await ws.send("40")

        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=max(1, deadline - time.monotonic()))
            except asyncio.TimeoutError as exc:
                raise RuntimeError("Socket.IO namespace handshake timed out waiting for server acknowledgement") from exc
            if isinstance(msg, bytes):
                continue
            if str(msg) == "40" or str(msg).startswith("40"):
                return
            if str(msg) == "2":
                await ws.send("3")

        raise RuntimeError("Socket.IO namespace handshake timed out")

    async def _authenticate(self, ws):
        packets = self._auth_packets()
        if not packets:
            raise RuntimeError("PO_AUTH_JSON is not configured")
        await ws.send(packets[0])
        auth_attempt = 0

        auth_deadline = time.monotonic() + 45
        while time.monotonic() < auth_deadline:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=max(1, auth_deadline - time.monotonic()))
            except asyncio.TimeoutError as exc:
                raise RuntimeError("Timed out waiting for Pocket Option auth response; session may be stale or broker did not reply") from exc
            if isinstance(msg, bytes):
                continue

            text_msg = str(msg)
            if text_msg == "2":
                await ws.send("3")
                continue
            if text_msg.startswith("41"):
                raise RuntimeError(f"Pocket Option authorization rejected: {text_msg[:200]}")

            decoded = self._decode_socket_packet(text_msg)
            if decoded is None:
                continue
            event, body, count = decoded
            # Log event names and non-sensitive shape only; never log auth payload values.
            if event not in {"updateAssets"}:
                body_keys = sorted(body.keys())[:12] if isinstance(body, dict) else []
                log.info("Pocket Option auth-stage event: %s; body_type=%s; body_keys=%s",
                         event, type(body).__name__, body_keys)

            if count:
                attachments = []
                for _ in range(count):
                    attachment = await asyncio.wait_for(
                        ws.recv(), timeout=max(1, auth_deadline - time.monotonic())
                    )
                    attachments.append(attachment)
                body = self._replace_placeholders(body, attachments)

            if event in {"successauth", "auth/success", "user_ready"}:
                self.authenticated = True
                log.info("Pocket Option authorization accepted via %s", event)
                return
            if event in {"NotAuthorized", "auth/error", "auth_error"}:
                # Never log the auth payload or session token.
                raise RuntimeError("Pocket Option rejected the session; capture a fresh auth frame from the currently logged-in browser")
            if event == "updateAssets":
                if self.on_assets:
                    try:
                        self.on_assets(body)
                    except Exception:
                        log.exception("Could not parse auth-stage broker asset catalog")
                log.info("Pocket Option auth-stage assets event received; payload=%s",
                         self._safe_body_summary(body, 2200))
                if len(packets) > 1 and auth_attempt == 0:
                    auth_attempt = 1
                    await ws.send(packets[1])
                    log.info("Pocket Option auth retry: normalized session payload")

        raise RuntimeError("Pocket Option authorization response not received")

    def _price_bounds(self):
        name = self.asset.upper().lstrip("#")
        if "XAU" in name or "GOLD" in name:
            return 100.0, 10000.0
        if "XAG" in name or "SILVER" in name:
            return 5.0, 200.0
        if any(x in name for x in ("BTC", "ETH", "LTC", "XRP", "BCH", "DOGE", "ADA", "SOL", "DOT", "LINK", "AVAX", "BNB")):
            return 0.0000001, 1_000_000_000.0
        if any(x in name for x in ("US30", "NAS", "SPX", "DAX", "CAC", "FTSE", "100GBP", "E50", "D30")):
            return 10.0, 100_000.0
        if any(x in name for x in ("AAPL", "MSFT", "AMZN", "TSLA", "GOOGL", "META", "NFLX", "NVDA", "VISA", "BA", "AMD", "INTC", "PFE", "COIN", "BABA", "MCD", "PYPL", "CSCO", "JPM", "JNJ", "XOM")):
            return 0.01, 1_000_000.0
        # Pocket Option FX symbols include JPY and several high-quoted pairs
        # (for example CHFJPY, USDTRY). A 10.0 ceiling silently discarded
        # their valid updateStream prices, so use a broad FX-safe bound.
        return 0.000001, 100000.0

    def _valid_price(self, value, asset=None):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return False
        old_asset = self.asset
        try:
            if asset is not None:
                self.asset = str(asset).lstrip("#")
            low, high = self._price_bounds()
        finally:
            self.asset = old_asset
        return low <= value <= high

    def _extract_binary_tick(self, data):
        """Decode the compact Pocket Option stream frame."""
        if not isinstance(data, (bytes, bytearray)) or len(data) < 5:
            return None

        raw = bytes(data)

        try:
            decoded = json.loads(raw.decode("utf-8"))
            if isinstance(decoded, list):
                for item in decoded:
                    if not isinstance(item, (list, tuple)) or len(item) < 3:
                        continue
                    asset = self._display_asset(item[0]) if item[0] is not None else self.asset
                    try:
                        stamp = float(item[1])
                        price = float(item[2])
                    except (TypeError, ValueError):
                        continue
                    if self._valid_price(price, asset) and (not asset or asset.lower() in {str(x).lower() for x in self.assets}):
                        if stamp > 10_000_000_000:
                            stamp /= 1000.0
                        return self._display_asset(asset) or self.asset, price, stamp
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
            pass

        if len(raw) < 36:
            return None

        try:
            values = struct.unpack("<IdIfffff", raw[:36])
            if self._valid_price(values[1], self.asset):
                stamp = float(values[2])
                if stamp > 10_000_000_000:
                    stamp /= 1000.0
                return self._display_asset(self.asset), float(values[1]), stamp
        except struct.error:
            pass

        for offset in range(1, min(17, len(raw) - 35)):
            try:
                values = struct.unpack("<IdIfffff", raw[offset:offset + 36])
            except struct.error:
                continue
            if not self._valid_price(values[1], self.asset):
                continue
            stamp = float(values[2])
            if stamp <= 0:
                continue
            if stamp > 10_000_000_000:
                stamp /= 1000.0
            return self._display_asset(self.asset), float(values[1]), stamp

        return None

    def _extract_history(self, body):
        source = body
        if isinstance(source, (bytes, bytearray)):
            try:
                source = json.loads(bytes(source).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return []
        if isinstance(source, list):
            raw = source
            asset = self._display_asset(self.asset)
        elif isinstance(source, dict):
            asset = self._display_asset(source.get("asset") or source.get("symbol") or self.asset)
            raw = source.get("candles") or source.get("history") or source.get("data") or []
            if isinstance(raw, dict):
                raw = raw.get("candles") or raw.get("history") or raw.get("data") or []
        else:
            return []
        out = []
        for row in raw if isinstance(raw, list) else []:
            if not isinstance(row, (list, tuple)) or len(row) < 5:
                continue
            try:
                ts = float(row[0])
                o, c, h, l = map(float, row[1:5])
            except (TypeError, ValueError):
                continue
            if ts > 10_000_000_000:
                ts /= 1000.0
            if asset.lower() in {str(v).lower() for v in self.assets} and self._valid_price(o, asset) and self._valid_price(h, asset) and self._valid_price(l, asset) and self._valid_price(c, asset) and h >= max(o, c) and l <= min(o, c):
                out.append({"timestamp": ts, "open": o, "close": c, "high": h, "low": l})
        return out

    def _extract_event(self, event, body):
        candidates = []

        def walk(value, asset=None, timestamp=None):
            if isinstance(value, dict):
                current_asset = asset
                current_ts = timestamp
                for key, child in value.items():
                    lk = str(key).lower()
                    if lk in {"asset", "symbol", "pair", "active", "instrument"}:
                        current_asset = self._display_asset(child)
                    elif lk in {"time", "timestamp", "ts", "at"}:
                        try:
                            current_ts = float(child)
                        except (TypeError, ValueError):
                            pass
                    elif lk in {"price", "rate", "quote", "close", "value", "bid", "ask", "close_value"}:
                        number = self._number(child)
                        if number is not None and self._valid_price(number):
                            candidates.append((current_asset, number, current_ts))
                    walk(child, current_asset, current_ts)
            elif isinstance(value, list):
                # Pocket Option's live updateStream commonly arrives as positional
                # rows: [[asset, epoch_seconds, price]]. The generic recursive
                # walker below cannot infer meaning from primitive list items,
                # so decode this documented wire shape before descending.
                if len(value) >= 3 and isinstance(value[0], str):
                    row_asset = self._display_asset(value[0])
                    try:
                        row_ts = float(value[1])
                        row_price = self._number(value[2])
                    except (TypeError, ValueError):
                        row_ts, row_price = None, None
                    if (row_price is not None
                            and row_asset.lower() in {str(v).lower() for v in self.assets}
                            and self._valid_price(row_price, row_asset)):
                        candidates.append((row_asset, row_price, row_ts))
                else:
                    for child in value:
                        walk(child, asset, timestamp)
            elif isinstance(value, (bytes, bytearray)):
                parsed = self._extract_binary_tick(bytes(value))
                if parsed:
                    candidates.append(parsed)

        walk(body)
        preferred = [x for x in candidates if x[0] is None or str(x[0]).lower() in {str(v).lower() for v in self.assets}]
        if event == "updateStream" and preferred:
            asset, price, ts = preferred[0]
            return asset or self.asset, price, ts
        for asset, price, ts in preferred:
            if asset in self.assets:
                return asset, price, ts
        return None

    @staticmethod
    def _safe_body_summary(body, limit=1600):
        if isinstance(body, (bytes, bytearray)):
            raw = bytes(body)
            preview = raw[:limit]
            try:
                text = preview.decode("utf-8")
                return f"bytes={len(raw)} utf8={text!r}"
            except UnicodeDecodeError:
                return f"bytes={len(raw)} hex={preview[:96].hex()}"
        try:
            return json.dumps(body, separators=(",", ":"), default=str)[:limit]
        except Exception:
            return repr(body)[:limit]

    async def run(self):
        self.running = True
        delay = 2

        while self.running:
            try:
                url = self._url()
                log.info("connecting to Pocket Option websocket region %s", urlparse(url).netloc)
                async with websockets.connect(
                    url,
                    ping_interval=20,
                    ping_timeout=20,
                    max_size=16 * 1024 * 1024,
                    max_queue=32,
                    compression=None,
                    additional_headers={
                        "Origin": "https://pocketoption.com",
                        "User-Agent": "Mozilla/5.0",
                    },
                ) as ws:
                    self.ws = ws
                    self.connected = True
                    self.authenticated = False
                    self.last_error = ""
                    self._update_stream_samples = 0
                    self._update_stream_rejected_samples = 0
                    self._update_assets_samples = 0
                    delay = 2

                    await self._handshake(ws)
                    await self._authenticate(ws)
                    await self._subscribe(ws)
                    log.info(
                        "Pocket Option feed authenticated; subscribed to %s/%ss",
                        self.asset,
                        self.period,
                    )

                    keepalive_task = asyncio.create_task(self._keepalive(ws))
                    try:
                        while self.running:
                            msg = await ws.recv()

                            if isinstance(msg, bytes):
                                parsed_binary = self._extract_binary_tick(msg)
                                if parsed_binary:
                                    asset, price, ts = parsed_binary
                                    received_at = time.time()
                                    self.last_tick = received_at
                                    self.last_market_ts = float(ts or 0)
                                    self.last_tick_latency_ms = max(0.0, (received_at - self.last_market_ts) * 1000.0) if self.last_market_ts else None
                                    self.last_tick_source = "binary"
                                    self.on_tick(asset, price, ts)
                                    if self._update_stream_samples < 5:
                                        log.debug("Pocket Option binary market tick received: %s %.8f latency_ms=%.1f", asset, price, self.last_tick_latency_ms or 0.0)
                                else:
                                    log.debug("Pocket Option binary frame received: %d bytes hex=%s", len(msg), msg[:32].hex())
                                continue

                            text_msg = str(msg)
                            if text_msg == "2":
                                await ws.send("3")
                                continue
                            if text_msg == "3":
                                continue
                            if text_msg.startswith("1"):
                                raise RuntimeError(
                                    f"Pocket Option websocket closed: {text_msg[:200]}"
                                )

                            decoded = self._decode_socket_packet(text_msg)
                            if decoded is None:
                                if text_msg:
                                    log.debug("Pocket Option non-event message: %s", text_msg[:180])
                                continue

                            event, body, count = decoded

                            if count:
                                attachments = []
                                for _ in range(count):
                                    attachments.append(await ws.recv())
                                body = self._replace_placeholders(body, attachments)

                            if event == "updateAssets" and self.on_assets:
                                try:
                                    self.on_assets(body)
                                except Exception:
                                    log.exception("Could not parse broker asset catalog")
                            if event == "updateAssets" and self._update_assets_samples < 2:
                                self._update_assets_samples += 1
                                log.info(
                                    "Pocket Option updateAssets diagnostic %d: %s",
                                    self._update_assets_samples,
                                    self._safe_body_summary(body, 2200),
                                )

                            if event == "updateStream" and self._update_stream_samples < 5:
                                self._update_stream_samples += 1
                                log.info(
                                    "Pocket Option updateStream sample %d: %s",
                                    self._update_stream_samples,
                                    self._safe_body_summary(body, 2200),
                                )

                            if event != "updateStream":
                                log.debug("Pocket Option event received: %s body_type=%s attachments=%d", event, type(body).__name__, count)

                            if event in {"updateHistoryNewFast", "loadHistoryPeriod", "loadHistoryPeriodFast"} and (self.on_history or self.on_history_asset):
                                history = self._extract_history(body)
                                if history:
                                    if self.on_history_asset:
                                        history_asset = self._display_asset(body.get("asset") or body.get("symbol") or self.asset) if isinstance(body, dict) else self.asset
                                        history_period = (body.get("period") or body.get("timeframe") or self.period) if isinstance(body, dict) else self.period
                                        try:
                                            self.on_history_asset(history_asset, history, history_period)
                                        except TypeError:
                                            self.on_history_asset(history_asset, history)
                                    elif self.on_history:
                                        self.on_history(history)
                                    log.info("Pocket Option real broker candle history loaded: %d bars", len(history))

                            parsed = self._extract_event(event, body)
                            if parsed:
                                asset, price, ts = parsed
                                stamp = float(ts) if ts else time.time()
                                if stamp > 10_000_000_000:
                                    stamp /= 1000.0
                                received_at = time.time()
                                self.last_tick = received_at
                                self.last_market_ts = stamp
                                self.last_tick_latency_ms = max(0.0, (received_at - stamp) * 1000.0) if stamp else None
                                self.last_tick_source = event
                                self.on_tick(asset, price, stamp)
                                if self._update_stream_samples <= 5:
                                    log.debug("Pocket Option market tick received: %s %.8f latency_ms=%.1f", asset, price, self.last_tick_latency_ms or 0.0)
                            elif event == "updateStream":
                                if self._update_stream_rejected_samples < 5:
                                    self._update_stream_rejected_samples += 1
                                    log.debug(
                                        "Pocket Option rejected updateStream for %s: %s",
                                        self.asset,
                                        self._safe_body_summary(body, 1800),
                                    )
                            elif event in {"updateHistoryNewFast", "successauth"}:
                                log.debug("Pocket Option market event had no valid price: %s", event)
                    finally:
                        keepalive_task.cancel()
                        try:
                            await keepalive_task
                        except asyncio.CancelledError:
                            pass

            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.connected = False
                self.authenticated = False
                if self._reconnect_requested:
                    self._reconnect_requested = False
                    self.last_error = ""
                    log.info("Pocket Option reconnecting for selected market %s/%ss", self.asset, self.period)
                    delay = 1
                    continue
                self.last_error = repr(exc)
                self._region_index = (self._region_index + 1) % 5
                log.warning("feed disconnected: %s (%s); rotating websocket region", exc, type(exc).__name__)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)
            finally:
                self.connected = False
                self.authenticated = False
                self.ws = None

    async def stop(self):
        self.running = False
        if self.ws:
            await self.ws.close()
