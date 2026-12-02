# Devil May Cry — Dante Edition Independent Signal Bot

Independent Pocket Option signal-only service. Automatic execution is hard-disabled.

## Individual indicator scoring: 100 points

| Indicator | Maximum |
|---|---:|
| DI direction (+DI / -DI leader) | 10 |
| DI separation / developing wide X | 15 |
| DI velocity | 5 |
| DI acceleration | 4 |
| Confirmed period-3 fractal matching DI | 20 |
| Aroon | 10 |
| OsMA | 10 |
| Williams Alligator | 10 |
| Supertrend | 5 |
| EMA alignment | 4 |
| MACD | 3 |
| RSI | 2 |
| Candle quality / fakeout protection | 2 |
| **Total** | **100** |

Wide-X separation is scored independently of fractal confirmation. It can earn points while separation is developing, even when a confirmed fractal has not appeared or does not yet match. A confirmed fractal earns its 20 points only when its direction matches the DI leader.

DI velocity and acceleration are separate score rows. Aroon and OsMA each have their own score. Alligator, Supertrend, EMA, MACD, RSI, and candle quality are also displayed individually with earned points and maximum points.

The ADX middle line is not used as a signal indicator or scoring input. Only +DI and -DI are used for direction and spread.

## Fractal mapping and timeframe adaptation

- A period-3 fractal is confirmed only after all three right-side candles close.
- Downward/lower fractal arrow = bullish/CALL; upward/upper fractal arrow = bearish/PUT.
- A missing or late fractal does not erase DI direction or wide-X points; it simply earns no confirmed-fractal points.
- Aroon and OsMA preserve the elapsed-time lookback from the one-minute reference settings (Aroon 10; OsMA 10/20/10), scaled to the selected chart timeframe.
- Supertrend uses ATR(10) and multiplier 3.0.

## Signal rules

- DI direction is the directional authority; secondary strategies cannot reverse it.
- DI must have a clear leader and a spread of at least 1.5.
- The score is technical confluence, not a calibrated win probability.
- The signal still requires at least two aligned directional families and either Aroon+OsMA agreement or Alligator confirmation.
- Strong opposing DI momentum, pronounced candle rejection, or a strongly expanding opposing Alligator stack can still produce WAIT.

## Safety and operation

- Signal-only mode; automatic execution is hard-disabled.
- No synthetic candles are created; Generate evaluates the latest available feed data.
- Broker asset updates are parsed dynamically; the seed catalog remains available while the broker catalog is pending.
- Set PO_AUTH_JSON in the Render environment; credentials are not committed.
- The displayed win-probability field is deliberately marked unvalidated and is not a measured historical win rate. Confirm authenticated live quotes before relying on a signal. Signals are not guarantees of profit.
