# Devil May Cry — Dante Edition Independent Signal Bot

Independent Pocket Option signal-only service. It never places trades; automatic execution is hard-disabled.

## Combined partnership scoring: 100 points

| Partnership / component | Maximum |
|---|---:|
| DI direction / ADX strength | 10 |
| DI separation / wide X | 7 |
| DI crossover velocity | 6 |
| DI acceleration | 4 |
| Confirmed Fractal (setting 3) | 15 |
| DI + Fractal agreement bonus | 10 |
| Aroon directional dominance | 7 |
| Aroon strength / movement | 2 |
| OsMA momentum direction | 6 |
| OsMA histogram expansion | 4 |
| Aroon + OsMA agreement bonus | 4 |
| Williams Alligator alignment | 6 |
| Williams Alligator mouth expansion | 4 |
| EMA alignment | 4 |
| MACD confirmation | 3 |
| RSI confirmation | 1 |
| Candle quality / fakeout protection | 7 |
| **Total** | **100** |

The two primary partnerships remain DI + Fractal (52 points) and Aroon + OsMA (23 points). Williams Alligator keeps its own 10-point score. EMA, MACD, RSI, and candle quality now contribute 15 points, with extra weight on clean-candle quality and fakeout protection.

A DI/fractal agreement earns a larger bonus when the DI spread is meaningfully separated and widening or DI velocity supports the same direction. Aroon/OsMA earns its full agreement bonus when both agree and Aroon dominance and OsMA momentum are strengthening.

## Score labels

| Score | Dashboard label |
|---|---|
| 0–69 | NOT STRONG |
| 70–79 | GREAT |
| 80–89 | EXCELLENT |
| 90–100 | DEVIL TRIGGER |

The score label describes technical confluence, not a win probability. **DI is the sole directional authority:** +DI leading −DI means CALL direction; −DI leading +DI means PUT direction. Supporting indicators can add strength points only to their own direction, but they cannot flip the signal direction. A CALL/PUT still requires the existing strong-signal gates: DI direction, score at least 80 on the DI-led side, DI direction confirmed (the DI vote itself is mandatory), minimum DI spread and ADX, and no strong opposing momentum/rejection.
## DI authority and crossover projection

The current DI leader always controls the proposed direction. Aroon, OsMA, Alligator, EMA, MACD, RSI, Fractal, and candle quality cannot reverse that direction. Their points count toward the DI-led score only when they support that side; opposing indicators cannot create an opposite signal.

The engine also labels DI movement using spread, spread change (velocity), and change in velocity (acceleration):
- CALL/PUT lead expanding: the current leader is pulling away and the DI gap is widening.
- CALL/PUT crossover building: the opposing DI leader is being approached as velocity moves the spread toward zero. The dashboard shows a rough candles-to-cross estimate using current spread divided by current velocity; this is a projection, not a promise.
- A strong velocity reversal remains a WAIT/veto condition until the DI direction establishes itself.

A downward fractal arrow confirms the user's bullish/CALL momentum-change mapping; an upward arrow confirms bearish/PUT. Fractal agreement earns the larger DI partnership bonus, especially when the DI spread is expanding. The dashboard explicitly shows the DI leader and crossover projection.

## Signal gates

A CALL/PUT is emitted only when ALL conditions pass:

- Score is at least 80/100.
- DI direction is the only directional authority; other indicators contribute strength points, not direction votes.
- DI is mandatory and must agree with the proposed direction.
- DI spread must be at least 5 points in magnitude.
- ADX must be at least 12.
- No material DI-velocity reversal or strong candle rejection wick. Opposing Aroon/OsMA/Alligator/EMA/MACD/RSI readings reduce the DI-aligned score; they do not flip or veto direction by themselves.
- Fractal period remains 3. A fresh confirmed fractal is strongly preferred; the engine does not count provisional early arrows as confirmation.

If DI strength, the DI-aligned score, or the DI/candle safety checks fail, the result is WAIT, while the dashboard still displays the DI leader, crossover projection, and each indicator's points.

## Direction mapping

- DI: +DI above -DI = CALL; -DI above +DI = PUT.
- Fractal: upward arrow = bearish/PUT; downward arrow = bullish/CALL (user-defined mapping).
- Aroon: Up above Down = CALL; Down above Up = PUT.
- OsMA: positive histogram = CALL; negative histogram = PUT.
- Alligator: Lips > Teeth > Jaw = CALL; Lips < Teeth < Jaw = PUT. Tight lines are treated as no directional confirmation.
- EMA: EMA9 above EMA21 = CALL; below = PUT.
- MACD: positive histogram = CALL; negative = PUT.
- RSI(5): above 50 and below 70 = CALL; below 50 and above 30 = PUT. Extreme/neutral readings do not add points.

The 7-point candle-quality score is awarded only when the latest candle agrees with DI, has a body/range ratio of at least 0.35, has an opposing wick ratio no greater than 0.45, and DI spread is at least 5. The separate strong-rejection-wick veto remains active, so extra candle points cannot override the confirmation gates.

## Timeframe adaptation

Aroon and OsMA lookbacks are recalculated when the selected chart timeframe changes, preserving their elapsed-time lookback from the 30-second reference settings (Aroon 10; OsMA 10/20/10). Fractal period remains 3.

## Safety and operation

- Signal-only mode; automatic execution is hard-disabled.
- No synthetic candles are created; Generate evaluates the latest available feed data.
- Broker asset updates are parsed dynamically; the seed catalog remains available while the broker catalog is pending.
- APIs: /api/health, /api/state, /api/assets, /api/timeframes.
- Set PO_AUTH_JSON in the Render environment; credentials are not committed.
- The displayed win-probability field is deliberately marked unvalidated and is not a measured historical win rate. Confirm authenticated live quotes before relying on a signal. Signals are not guarantees of profit.
