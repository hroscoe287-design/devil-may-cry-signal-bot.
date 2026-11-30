# Devil May Cry — Dante Edition Independent Signal Bot

Independent Pocket Option signal-only service. It never places trades; automatic execution is hard-disabled.

## Four strategy teams: 100 points

| Strategy team | Maximum |
|---|---:|
| **ADX + DI + Fractal** — DI scores independently; a matching fresh fractal adds a strong confirmation bonus | **45** |
| **Aroon + OsMA** — directional dominance and momentum scored as one partnership | **30** |
| **Williams Alligator** — candle direction and trend development | **15** |
| **Supporting confirmation** — EMA (3), MACD (2), RSI (1), and candle quality/fakeout protection (4) | **10** |
| **Total** | **100** |

Internal indicator calculations are combined into these four strategy scores; they are not presented as separate strategies. Aroon and OsMA can contribute their full team score without waiting for a fractal. DI earns points as soon as it has a directional lead, with separation, velocity, and acceleration strengthening that score. A matching fresh period-3 fractal adds up to 10 points plus a partnership bonus of up to 5; no signal is held back solely because the fractal has not printed yet.

## Score labels

| Score | Dashboard label |
|---|---|
| 90–100 | **DEVIL TRIGGER** |
| 80–89 | **EXCELLENT** |
| 75–79 | **GREAT** |
| 70–74 | **GOOD** |
| 60–69 | **SHAKEY** |
| 0–59 | **WEAK** |

The score represents technical confluence, not a calibrated win probability.

## Signal gates and direction

A signal can qualify from **70/100**. DI must have a clear direction and agree with the weighted leader, but the fractal is a strength bonus rather than a mandatory condition. The softer DI quality floor is a spread of 1.5 and ADX of 8; strong opposing DI momentum or a pronounced candle rejection can still block a signal. If DI direction is unclear or disagrees with the weighted leader, the engine returns WAIT.

DI direction: +DI above -DI means CALL; -DI above +DI means PUT. A downward fractal arrow maps to CALL and an upward arrow maps to PUT, following the user's custom mapping. Fractal period remains 3.
## Direction mapping

- DI: +DI above -DI = CALL; -DI above +DI = PUT.
- Fractal: upward arrow = bearish/PUT; downward arrow = bullish/CALL (user-defined mapping).
- Aroon: Up above Down = CALL; Down above Up = PUT.
- OsMA: positive histogram = CALL; negative histogram = PUT.
- Alligator: Lips > Teeth > Jaw = CALL; Lips < Teeth < Jaw = PUT. Tight lines are treated as no directional confirmation.
- EMA: EMA9 above EMA21 = CALL; below = PUT.
- MACD: positive histogram = CALL; negative = PUT.
- RSI(5): above 50 and below 70 = CALL; below 50 and above 30 = PUT. Extreme/neutral readings do not add points.

The 4-point candle-quality/fakeout-protection score is awarded only when the latest candle agrees with DI, has a body/range ratio of at least 0.35, has an opposing wick ratio no greater than 0.45, and DI spread is at least 5. The separate strong-rejection-wick veto remains active, so extra candle points cannot override the confirmation gates.

## Timeframe adaptation

Aroon and OsMA lookbacks are recalculated when the selected chart timeframe changes, preserving their elapsed-time lookback from the 30-second reference settings (Aroon 10; OsMA 10/20/10). Fractal period remains 3.

## Safety and operation

- Signal-only mode; automatic execution is hard-disabled.
- No synthetic candles are created; Generate evaluates the latest available feed data.
- Broker asset updates are parsed dynamically; the seed catalog remains available while the broker catalog is pending.
- APIs: /api/health, /api/state, /api/assets, /api/timeframes.
- Set PO_AUTH_JSON in the Render environment; credentials are not committed.
- The displayed win-probability field is deliberately marked unvalidated and is not a measured historical win rate. Confirm authenticated live quotes before relying on a signal. Signals are not guarantees of profit.
