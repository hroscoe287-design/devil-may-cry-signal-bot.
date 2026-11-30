# Devil May Cry — Dante Edition Independent Signal Bot

Independent Pocket Option signal-only service. It never places trades; automatic execution is hard-disabled.

## Five strategy groups: 100 points

| Strategy group | Maximum |
|---|---:|
| **ADX + DI + Fractal** — DI leads; fresh period-3 fractal strengthens the combined strategy | **45** |
| **Aroon + OsMA** — directional dominance and momentum scored as one partnership | **25** |
| **Williams Alligator** — trend structure and candle direction | **15** |
| **Supertrend** — ATR-based trend confirmation (10, 3.0) | **5** |
| **Supporting indicators + Candle Quality** — EMA (2), MACD (2), RSI (2), Candle Quality/Fakeout Protection (4) | **10** |
| **Total** | **100** |

Internal calculations are combined into these five strategy groups; they are not independent votes. Aroon + OsMA can contribute their full group score without waiting for a fractal. DI direction remains the directional authority. A matching fresh period-3 fractal strengthens DI + Fractal, but a late or missing fractal is not an automatic veto.

## Score labels

| Score | Dashboard label |
|---|---|
| 90–100 | **DEVIL TRIGGER** |
| 80–89 | **EXCELLENT** |
| 75–79 | **GREAT** |
| 70–74 | **GOOD** |
| 60–69 | **SHAKEY** |
| 0–59 | **WEAK** |

The score is technical confluence, not a calibrated win probability. A score label alone does not mean a trade is approved; the DI direction and strategy confirmation gates still apply.

## Direction mapping and scoring

- DI: +DI above -DI = CALL; -DI above +DI = PUT. DI direction, spread, velocity, and acceleration carry the strongest combined weight.
- Fractal: upward arrow = bearish/PUT; downward arrow = bullish/CALL (user-defined mapping). Period remains 3.
- Aroon: Up above Down = CALL; Down above Up = PUT.
- OsMA: positive histogram = CALL; negative histogram = PUT. Agreement with Aroon strengthens the partnership score.
- Alligator: Lips > Teeth > Jaw = CALL; Lips < Teeth < Jaw = PUT. Full stacking, widening mouth, and candle agreement strengthen its 15-point group.
- Supertrend: ATR(10) with multiplier 3.0; bullish = CALL, bearish = PUT. It contributes up to 5 points when price confirms the trend. It is confirmation only and cannot overrule DI + Fractal.
- EMA: EMA9 above EMA21 = CALL; below = PUT; price must confirm for points.
- MACD: histogram direction and expansion provide supporting points.
- RSI(5): only non-extreme directional quality bands contribute points.
- Candle quality: up to 4 points for a candle aligned with DI, body/range ratio >= 0.35, opposing wick ratio <= 0.55, and DI spread >= 3. A pronounced rejection wick remains a risk blocker.

## Signal gates and direction

A score of 70 is the minimum qualification threshold. DI must have a clear direction, a spread of at least 3, and ADX of at least 12. The signal also requires Aroon + OsMA agreement or Alligator confirmation. Fractal is a strength bonus, not a mandatory gate. Strong opposing DI momentum, a pronounced candle rejection, or a strong opposing Alligator stack can still produce WAIT. Supertrend disagreement does not veto a signal by itself.

## Timeframe adaptation

Aroon and OsMA lookbacks preserve the elapsed-time lookback from the 30-second reference settings (Aroon 10; OsMA 10/20/10). Fractal period remains 3. Supertrend uses ATR(10) and multiplier 3.0 on the selected timeframe.

## Safety and operation

- Signal-only mode; automatic execution is hard-disabled.
- No synthetic candles are created; Generate evaluates the latest available feed data.
- Broker asset updates are parsed dynamically; the seed catalog remains available while the broker catalog is pending.
- APIs: /api/health, /api/state, /api/assets, /api/timeframes.
- Set PO_AUTH_JSON in the Render environment; credentials are not committed.
- The displayed win-probability field is deliberately marked unvalidated and is not a measured historical win rate. Confirm authenticated live quotes before relying on a signal. Signals are not guarantees of profit.
