# Devil May Cry — Dante Edition

Independent Pocket Option signal-only service. Automatic execution is hard-disabled.

## Weighted scoring — 100 points

| Indicator | Maximum |
|---|---:|
| DI direction (+DI / -DI) | 10 |
| DI crossover | 10 |
| DI wide-X strength | 18 |
| Confirmed period-3 fractal | 20 |
| Aroon | 9 |
| OsMA | 9 |
| Williams Alligator | 7 |
| EMA alignment | 5 |
| MACD | 4 |
| RSI | 3 |
| Candle quality / fakeout protection | 5 |
| **Total** | **100** |

The main DI + fractal strategy carries **58 points**. The wide-X component scores separation, widening, velocity, and acceleration. A small X is deliberately capped at 10/18, so it remains eligible but scores below a genuinely wide X (up to 18/18).

## X alerts and duration guidance

- **BIG X INCOMING**: DI spread is wide (15+) and expanding with aligned momentum. The duration recommendation can use a longer fraction of the selected chart timeframe.
- **SMALL X DEVELOPING — QUICK MOVE POSSIBLE**: DI spread is under 8 and momentum is developing in the DI direction. Dante recommends a shorter duration and marks reversal exposure as moderate or lower only when supporting indicators align.
- A weakening or reversing DI spread raises the caution level and can shorten the suggested duration.
- Duration guidance is informational only; it does not execute trades or guarantee that a shorter trade will avoid reversal.

## Fractal mapping

- Downward/lower fractal arrow = bullish / CALL / BUY.
- Upward/upper fractal arrow = bearish / PUT / SELL.
- Period 3 remains the confirmed fractal setting. A provisional early candidate may contribute a smaller score but is not treated as confirmed.
- Fractal points are scored on the fractal's mapped direction even when DI disagrees.

## Signal decision

- BUY/CALL or SELL/PUT is selected from the larger weighted directional total.
- Minimum weighted score: 40/100.
- DI/fractal disagreement is **not** an automatic WAIT rule. The dashboard identifies disagreement as lower confidence; other indicator points can still qualify the overall weighted score.
- No separate minimum DI spread, indicator-alignment count, or Aroon+OsMA/Alligator confirmation gate blocks an otherwise qualifying weighted score.
- The ADX main line is not used; only +DI and -DI are considered.
- Aroon and OsMA preserve the one-minute reference lookback and scale with the selected timeframe.

## Safety and live data

- Signal-only mode; automatic execution is hard-disabled.
- No synthetic candles are generated. Signals use available Pocket Option feed data.
- The broker asset catalog is loaded dynamically with a seed fallback.
- Set `PO_AUTH_JSON` in the Render environment; credentials are not committed.
- The displayed win-probability field is uncalibrated and is not a measured historical win rate. Signals are not guarantees of profit.
