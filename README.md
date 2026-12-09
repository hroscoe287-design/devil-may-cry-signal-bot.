# Devil May Cry — Dante Edition

Independent Pocket Option signal-only service. Automatic execution is hard-disabled.

## Fixed 100-point judgment system

Dante uses a fixed 100-point weighted budget. The DI direction/strength, separation, velocity, and acceleration calculations are bundled into one **SUPREME DI VOTE (45 points)**. These remain separate internal measurements for diagnostics, but they do not cast separate votes or appear as competing scoreboard rows.

| Component | Maximum |
|---|---:|
| **SUPREME DI VOTE** (direction/strength, separation, velocity, acceleration, persistence) | **45** |
| Confirmed / provisional Fractal (period 3) | 14 |
| **Primary DI + Fractal strategy** | **59** |
| SUPREME INDICATOR | 20 |
| SUPREME FLOW DETECTOR | 10 |
| Williams Alligator | 2 |
| Bollinger Bands | 2 |
| Vortex | 2 |
| Aroon Up / Down | 2 |
| OsMA | 1 |
| EMA 9/21 | 1 |
| MACD histogram | 1 |
| **Total** | **100** |

The composite DI ballot totals the directional points earned by each side from DI leadership, DI separation, spread velocity, and reinforcing acceleration. Only the side with the higher combined DI evidence receives the single 45-point vote. The ADX main line is not used as a directional vote. Fractal remains independent confirmation: lower/down arrow = bullish CALL/BUY; upper/up arrow = bearish PUT/SELL. Early DI velocity/acceleration can contribute before a crossover is fully established.

### SUPREME crossover and wide-X prediction

SUPREME reads the last three completed Pocket Option candles rather than relying on the DI lines alone:

- **Candle pressure:** weighs candle body direction, where each candle closes inside its high/low range, and upper/lower rejection wicks.
- **Breakout / breakdown:** checks whether a completed candle closes beyond the previous candle's high or low.
- **Crossover projection:** projects the current +DI/−DI spread forward using measured spread velocity plus half-weighted acceleration, then estimates how many candles remain if the gap keeps closing at that rate.
- **Wide-X continuation:** checks whether DI spread is widening in the current leader's direction and whether candle pressure agrees.
- **Early reversal rule:** SUPREME can predict the opposite direction before the lines cross only when the projected gap is approaching a crossover, DI momentum points toward the new side, and the completed candles confirm that same side. Conflicting candle pressure or no approaching cross means no early reversal signal.

These are evidence-based pattern filters, not certainty claims. A forecasted crossover can fail; signals still use live broker candles and remain signal-only.

### Supporting indicators

- Williams Alligator scores trend order and expanding mouth.
- Bollinger Bands use period 10, SMA, close price, and 1.9 standard deviations.
- Vortex uses period 7 and reports spread velocity/acceleration plus an estimated approaching crossover; this is an early warning, not a guaranteed reversal.
- Aroon (period 5) and OsMA are a confirmation pair; mixed readings earn no pair points and do not veto the primary DI/Fractal setup.
- EMA 9/21 and MACD histogram provide small supporting votes.
- Supreme Flow Detector scores directional market quality using efficiency, choppiness, ATR expansion, and exhaustion; it does not veto a valid DI prediction.

### Candle quality and fakeout protection

Candle quality and rejection-wick checks are safeguards, not extra points. A very small candle body or an extreme opposing wick blocks the signal while leaving the indicator score visible for diagnosis.

## Signal grades

- 0–69: NOT STRONG
- 70–74: GOOD
- 75–79: GREAT
- 80–89: EXCELLENT
- 90–100: DEVIL TRIGGER

A score is a weighted indicator-confluence score, not a measured win probability or a guarantee of profit.

## Settings and live data

- Aroon is fixed at period 3 on every selected timeframe. OsMA retains its one-minute reference settings of 10 / 20 / 10 and scales with selected candle timeframe.
- No synthetic candles are generated. Signals use available Pocket Option feed data.
- Set `PO_AUTH_JSON` in the Render environment; credentials are not committed.
- Signal-only mode; automatic execution is hard-disabled.
