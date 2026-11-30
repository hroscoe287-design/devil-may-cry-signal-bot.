# Devil May Cry — Dante Edition Independent Signal Bot

Independent Pocket Option signal-only service. It never places trades; automatic execution is hard-disabled.

## Combined partnership scoring: 100 points

| Partnership / component | Maximum |
|---|---:|
| DI direction / ADX strength | 10 |
| DI separation / wide X | 8 |
| DI crossover velocity | 7 |
| DI acceleration | 5 |
| Confirmed Fractal (setting 3) | 15 |
| DI + Fractal agreement bonus | 10 |
| Aroon directional dominance | 7 |
| Aroon strength / movement | 3 |
| OsMA momentum direction | 6 |
| OsMA histogram expansion | 4 |
| Aroon + OsMA agreement bonus | 5 |
| Williams Alligator alignment | 6 |
| Williams Alligator mouth expansion | 4 |
| EMA alignment | 3 |
| MACD confirmation | 2 |
| RSI confirmation | 1 |
| Candle quality / fakeout protection | 4 |
| **Total** | **100** |

The two primary partnerships are DI + Fractal (55 points) and Aroon + OsMA (25 points). Williams Alligator has its own 10-point score. EMA, MACD, RSI, and candle quality provide the remaining 10 points.

A DI/fractal agreement earns a larger bonus when the DI spread is meaningfully separated and widening or DI velocity supports the same direction. Aroon/OsMA earns its full agreement bonus when both agree and Aroon dominance and OsMA momentum are strengthening.

## Score labels

| Score | Dashboard label |
|---|---|
| 0–69 | NOT STRONG |
| 70–79 | GREAT |
| 80–89 | EXCELLENT |
| 90–100 | DEVIL TRIGGER |

The score label describes technical confluence, not a win probability. A CALL/PUT still requires the existing strong-signal gates: score at least 80, 4 of 5 primary directional votes, DI agreement, minimum DI spread and ADX, and no strong opposing momentum/rejection.
## Signal gates

A CALL/PUT is emitted only when ALL conditions pass:

- Score is at least 80/100.
- At least 4 of the 5 primary directional indicators agree.
- DI is mandatory and must agree with the proposed direction.
- DI spread must be at least 5 points in magnitude.
- ADX must be at least 12.
- No strong opposing OsMA momentum, material DI-velocity reversal, or strong candle rejection wick.
- Fractal period remains 3. A fresh confirmed fractal is strongly preferred; the engine does not count provisional early arrows as confirmation.

If any gate fails, the result is WAIT, while the dashboard still displays the leading score and each indicator's points.

## Direction mapping

- DI: +DI above -DI = CALL; -DI above +DI = PUT.
- Fractal: upward arrow = bearish/PUT; downward arrow = bullish/CALL (user-defined mapping).
- Aroon: Up above Down = CALL; Down above Up = PUT.
- OsMA: positive histogram = CALL; negative histogram = PUT.
- Alligator: Lips > Teeth > Jaw = CALL; Lips < Teeth < Jaw = PUT. Tight lines are treated as no directional confirmation.
- EMA: EMA9 above EMA21 = CALL; below = PUT.
- MACD: positive histogram = CALL; negative = PUT.
- RSI(5): above 50 and below 70 = CALL; below 50 and above 30 = PUT. Extreme/neutral readings do not add points.

The 2-point fakeout quality bonus is awarded only when the latest candle agrees with DI, has a body/range ratio of at least 0.35, has an opposing wick ratio no greater than 0.45, and DI spread is at least 5. It cannot override the confirmation gates.

## Timeframe adaptation

Aroon and OsMA lookbacks are recalculated when the selected chart timeframe changes, preserving their elapsed-time lookback from the 30-second reference settings (Aroon 10; OsMA 10/20/10). Fractal period remains 3.

## Safety and operation

- Signal-only mode; automatic execution is hard-disabled.
- No synthetic candles are created; Generate evaluates the latest available feed data.
- Broker asset updates are parsed dynamically; the seed catalog remains available while the broker catalog is pending.
- APIs: /api/health, /api/state, /api/assets, /api/timeframes.
- Set PO_AUTH_JSON in the Render environment; credentials are not committed.
- The displayed win-probability field is deliberately marked unvalidated and is not a measured historical win rate. Confirm authenticated live quotes before relying on a signal. Signals are not guarantees of profit.
