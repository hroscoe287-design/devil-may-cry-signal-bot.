# Devil May Cry — Dante Edition

Independent Pocket Option signal-only service. Automatic execution is hard-disabled.

## Fixed 100-point judgment system

Dante uses a fixed 100-point weighted budget. The maximum point allocations are:

| Component | Maximum |
|---|---:|
| ADX/DI direction and strength | 15 |
| DI separation / X width | 10 |
| DI velocity | 7 |
| DI acceleration | 3 |
| Confirmed Fractal (period 3) | 20 |
| **Primary Fractal + ADX/DI strategy** | **55** |
| Williams Alligator | 10 |
| Bollinger Bands | 12 |
| Vortex (period 9) | 9 |
| Aroon Up/Down | 5 |
| OsMA | 5 |
| EMA 9/21 | 2 |
| MACD histogram | 2 |
| **Total** | **100** |

The score for either direction is capped at 100. There are no bonus points outside the table. Bollinger expansion and trend alignment are scored inside its 12-point allocation; a failed breakout cannot earn points for the failed direction.

### Primary Fractal + ADX/DI strategy

- +DI above -DI favors CALL/BUY; -DI above +DI favors PUT/SELL.
- ADX measures trend strength; the ADX main line is not plotted as a directional signal line.
- DI separation, velocity, and acceleration measure the size and development of the X.
- A wide, expanding X receives more DI points than a narrow or weakening X.
- Period-3 confirmed fractals: lower/down arrow = bullish CALL/BUY; upper/up arrow = bearish PUT/SELL.
- The Fractal + ADX/DI components together have exactly 55 points.

### Supporting indicators

- Williams Alligator scores trend order and expanding mouth.
- Bollinger Bands use period 10, SMA, close price, and 1.9 standard deviations. Expansion and middle-band alignment fit within its 12-point cap; a squeeze is a watch state, not a direction.
- Vortex uses period 9. The +VI/−VI spread controls the strength of its 9-point vote.
- Aroon and OsMA are a confirmation pair. They earn their 5 points each only when they agree; mixed readings earn no pair points and do not veto the primary Fractal/DI setup.
- EMA 9/21 and MACD histogram provide small supporting votes.

### Candle quality and fakeout protection

Candle quality and rejection-wick checks are safeguards, not extra points. A very small candle body or an extreme opposing wick blocks the signal while leaving the indicator score visible for diagnosis. A candle that points against the leading setup raises the fakeout caution.

## Signal grades

- 0–69: NOT STRONG
- 70–74: GOOD
- 75–79: GREAT
- 80–89: EXCELLENT
- 90–100: DEVIL TRIGGER

A score is a weighted indicator-confluence score, not a measured win probability or a guarantee of profit.

## Settings and live data

- Aroon and OsMA retain the one-minute reference settings of Aroon 10 and OsMA 10 / 20 / 10; periods scale with selected candle timeframe, with a minimum period of 2.
- No synthetic candles are generated. Signals use available Pocket Option feed data.
- Set `PO_AUTH_JSON` in the Render environment; credentials are not committed.
- Signal-only mode; automatic execution is hard-disabled.
