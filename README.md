# Devil May Cry — Dante Edition

Independent Pocket Option signal-only service. Automatic execution is hard-disabled.

## AI SUPER X — 300-point selected-timeframe continuation indicator

AI SUPER X is a dedicated 300-point scored vote. It evaluates the current +DI / −DI leader and the strength of the separation on the selected chart timeframe. It reports:

- CALL or PUT direction inherited strictly from the DI leader.
- Continuation force from 0–100 and a STRONG / MODERATE / WEAK label.
- 300-point contribution scaled by continuation force.
- Selected timeframe in seconds.
- Estimated useful continuation window in seconds, using the DI persistence estimate when available; otherwise it uses a conservative one-candle fallback only when force is sufficiently strong.
- Supporting diagnostics: DI gap, gap velocity, acceleration, Williams %R confirmation, and Bulls Power confirmation.

A weak, fading, or directionless DI move receives WAIT / 0 points. AI SUPER X does not reverse the DI leader. The continuation window is an estimate, not a guarantee or calibrated probability.

## Scoring budget

The active indicator weights total **1,520 raw points**:

| Indicator group | Maximum points |
|---|---:|
| Supreme DI Vote | 110 |
| DI Spread Strength | 85 |
| Fractal | 40 |
| Vortex | 50 |
| Williams %R | 40 |
| Bulls Power | 40 |
| ATR | 20 |
| Bollinger Bandwidth | 15 |
| LOGOS: Market Structure, Momentum, Volatility, Price Action | 120 |
| DI Dominator | 50 |
| Direction Dominator | 200 |
| Future Sight: six candle-analysis votes | 180 |
| Momentum Persistence (MPI) | 60 |
| DI Fractal Continuation AI | 60 |
| Buyer vs Seller Dominance AI | 150 |
| **AI SUPER X** | **300** |
| **Total** | **1,520** |

The displayed weighted strength is normalized to 0–100. The indicator agreement score is shown separately. Neither score is a calibrated win probability.

## Direction authority and safeguards

- +DI above −DI = CALL; −DI above +DI = PUT. ADX main-line values do not choose direction.
- Supporting indicators add confluence but do not silently reverse the DI leader.
- Future Sight conflict, DI carry-through, candle-quality, and fakeout checks can leave the final action at WAIT even when component scores are visible.
- MPI's optional gate is off by default.
- The bot is signal-only; automatic execution is hard-disabled.

## Live data and deployment

- Uses available Pocket Option broker feed data; no synthetic candles are generated.
- Set `PO_AUTH_JSON` in the Render environment; credentials are not committed.
- Render service: `devil-may-cry-signal-bot`.
- Health endpoint: `/api/health`.

## APEX primary signal engine

APEX is the default Generate engine (`ENGINE=apex`). It evaluates only completed OHLC candles already in the Pocket Option in-memory feed buffer. Generate does not request broker history, sleep, wait for a refresh lock, or train the model. The NumPy/pandas evaluation runs in a worker thread. The legacy Dante engine remains available as a collapsed diagnostic; set `ENGINE=legacy` only when intentionally switching the primary output back to the legacy engine.

### Start and test

```bash
python -m pip install -r requirements.txt
python apex_indicator.py selftest
uvicorn main:app --host 0.0.0.0 --port 8000
```

Set `PO_AUTH_JSON` before starting so the feed can receive real broker candles and ticks. The bot does not fabricate candles or execute trades.

### Train APEX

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

`POST /api/generate` returns the current signal, APEX votes and regime diagnostics, entry price, entry-window age/state, broker-clock `valid_until`, expiry, `compute_ms`, generation ID, and cached background-diagnostic age. The dashboard changes an expired CALL/PUT to WAIT and requires a new Generate request.
