# Devil May Cry — Dante Edition Independent Signal Bot

Independent Pocket Option signal-only service. Automatic execution is hard-disabled.

## Three scoring strategies: 100 points

| Strategy | Maximum |
|---|---:|
| **DI Lines + Fractal** — +DI/-DI leader, DI spread/crossover, and matching confirmed fractal | **40** |
| **Aroon + OsMA** — Aroon direction/movement and OsMA direction/expansion, with an agreement bonus | **30** |
| **Supporting indicators** — Williams Alligator (15), Supertrend (5), EMA (2), MACD (2), RSI (2), Candle Quality/Fakeout Protection (4) | **30** |
| **Total** | **100** |

The ADX middle line is not calculated, displayed, scored, or used as a signal gate. Only the two directional lines from the DMI/ADX family are used: +DI and -DI.

## DI Lines + Fractal scoring (40)

- DI leader (+DI above -DI = CALL/BUY; -DI above +DI = PUT/SELL): **15 points**.
- DI separation in the leader's direction: **up to 10 points**.
- A fresh DI crossover into the current leader direction: **5 points**.
- Confirmed period-3 fractal matching the DI leader: **10 points**.
- Fractal mapping: downward/lower fractal arrow = bullish/CALL; upward/upper fractal arrow = bearish/PUT.
- A missing or late fractal does not veto a DI signal; it simply does not earn the 10 confirmation points.

## Aroon + OsMA scoring (30)

- Aroon directional dominance: **up to 8 points**.
- Aroon spread widening: **2 points**.
- OsMA histogram direction: **8 points**.
- OsMA histogram expansion in its current direction: **4 points**.
- Aroon and OsMA agreement: **up to 8 additional points** (strongest when both are strengthening).

## Supporting indicators (30)

- Williams Alligator: up to 15 points.
- Supertrend: up to 5 points.
- EMA alignment: up to 2 points.
- MACD: up to 2 points.
- RSI: up to 2 points.
- Candle quality/fakeout protection: up to 4 points.

## Score labels

| Score | Dashboard label |
|---|---|
| 90–100 | **DEVIL TRIGGER** |
| 80–89 | **EXCELLENT** |
| 75–79 | **GREAT** |
| 70–74 | **GOOD** |
| 60–69 | **SHAKEY** |
| 0–59 | **WEAK** |

The score is technical confluence, not a calibrated win probability. A score label alone does not mean a trade is approved; directional and confirmation gates still apply.

## Direction, gates, and timeframe adaptation

- DI direction is the directional authority; secondary strategies cannot reverse it.
- DI must have a clear leader and a spread of at least 1.5. There is no ADX-strength threshold.
- The signal still requires at least two aligned directional families and either Aroon+OsMA agreement or Alligator confirmation.
- Strong opposing DI momentum, a pronounced candle rejection, or a strongly expanding opposing Alligator stack can still produce WAIT.
- Aroon and OsMA preserve the elapsed-time lookback from the one-minute reference settings (Aroon 10; OsMA 10/20/10), scaled to the selected chart timeframe.
- Fractal period remains 3. Supertrend uses ATR(10) and multiplier 3.0.

## Safety and operation

- Signal-only mode; automatic execution is hard-disabled.
- No synthetic candles are created; Generate evaluates the latest available feed data.
- Broker asset updates are parsed dynamically; the seed catalog remains available while the broker catalog is pending.
- APIs: /api/health, /api/state, /api/assets, /api/timeframes.
- Set PO_AUTH_JSON in the Render environment; credentials are not committed.
- The displayed win-probability field is deliberately marked unvalidated and is not a measured historical win rate. Confirm authenticated live quotes before relying on a signal. Signals are not guarantees of profit.
