# Devil May Cry — Dante Edition

Independent Pocket Option signal-only service. Automatic execution is hard-disabled.

## Direction and duration are separate engines

**DI is the only direction authority.**
- +DI above −DI = CALL.
- −DI above +DI = PUT.
- Equal, missing, or invalid DI values = WAIT.
- No minimum DI-gap threshold is imposed on the direction comparison.
- ADX main-line values do not select or reverse direction.

**Supporting indicators estimate continuation and duration; they do not vote to reverse DI.**
- Vortex, confirmed fractal structure, Williams %R, Bulls Power, and Future Sight contribute continuation alignment.
- ATR and Bollinger expansion describe volatility/runway and can adjust the estimated duration.
- The dashboard reports estimated continuation candles/seconds and a separate continuation-alignment score.
- Duration is an estimate, not a guarantee or calibrated probability.
- APEX remains available as a diagnostic/model-training subsystem, but it is not the primary CALL/PUT decision maker.
- Automatic execution remains hard-disabled.

## Direction / duration output

The Generate response exposes:
- `signal` / `di_direction`: direction from the +DI / −DI leader.
- `direction_score`: DI leadership / spread-strength diagnostic, not a win probability.
- `recommended_duration_seconds` and `expected_duration_candles`: estimated continuation window.
- `duration_confidence`: alignment among available continuation indicators, not a win probability.
- `duration_support`: supporting indicator readings and their direction.

The direction and duration scores are deliberately separate. Supporting indicators can shorten the expected continuation window when they disagree with DI, but they cannot change CALL into PUT or PUT into CALL.

## Live data and deployment

- Uses available Pocket Option broker feed data; no synthetic candles are generated.
- Set `PO_AUTH_JSON` in the Render environment; credentials are not committed.
- Render service: `devil-may-cry-signal-bot`.
- Health endpoint: `/api/health`.

## APEX diagnostic and model-training engine

APEX is retained for diagnostic analysis and optional model training; the Generate direction comes from the DI leader and continuation duration is estimated separately. It evaluates only completed OHLC candles already in the Pocket Option in-memory feed buffer. Generate does not request broker history, sleep, wait for a refresh lock, or train the model. The NumPy/pandas evaluation runs in a worker thread. The legacy indicator stack supplies DI and continuation measurements to the direction/duration engine.

### Start and test

```bash
python -m pip install -r requirements.txt
python apex_indicator.py selftest
uvicorn main:app --host 0.0.0.0 --port 8000
```

Set `PO_AUTH_JSON` before starting so the feed can receive real broker candles and ticks. The bot does not fabricate candles or execute trades.

### Train the APEX diagnostic model

1. Start the service and let it collect real, closed candles for the selected market/timeframe.
2. Press **TRAIN APEX ON MY CANDLES** in the dashboard, or call:

```bash
curl -X POST http://localhost:8000/api/apex/train
```

Training runs in a background thread using the SQLite `candles` table. A model is saved as `apex_model_<asset>_<timeframe>.json` and hot-loaded for the active market after training completes. The training status and walk-forward validation are available at `GET /api/apex/status`. A model that has not passed the stated walk-forward test remains labelled NOT VALIDATED; an untrained model remains UNCALIBRATED.

### Outcome statistics

- `GET /api/stats` reports resolved APEX signal outcomes split by walk-forward validation state.
- Each group includes wins, resolved trades, win rate, and the 95% Wilson interval.
- Break-even is shown using the configured 85% payout: (1/(1+0.85)=54.05\%\).
- Outcomes are resolved from real broker tick prices at or after expiry; a tie is a loss. These statistics describe recorded results and do not promise future performance.

### Generate response fields

`POST /api/generate` returns DI direction, supporting-indicator continuation diagnostics, estimated duration, entry price, entry-window age/state, broker-clock `valid_until`, `compute_ms`, generation ID, and background-diagnostic age. APEX output is included only as a diagnostic.
