# Devil May Cry — Dante Edition Independent Signal Bot

Independent Pocket Option signal-only service. Automatic execution is hard-disabled.

## Strategy-group scoring: 100 points

| Strategy group | Maximum |
|---|---:|
| DI direction + crossover + wide X | 45 |
| Confirmed fractal | 17 |
| Aroon + OsMA | 20 |
| Williams Alligator | 8 |
| EMA + MACD + RSI + candle quality | 10 |
| **Total** | **100** |

### ADX DI + Fractal — 62 points
| Component | Maximum |
|---|---:|
| DI direction (+DI / -DI leader) | 15 |
| DI crossover | 10 |
| DI wide X / separation strength | 20 |
| Confirmed period-3 fractal matching DI | 17 |
| **Total** | **62** |

DI direction scores independently. A confirmed DI crossover earns its own points. Wide-X separation and its development earn points independently of fractal confirmation, so a developing wide X can contribute even when the fractal is missing or not yet aligned. Velocity and acceleration inform the wide-X development score; they are not separate scoring groups. SuperTrend remains removed.

### Secondary strategies and support — 38 points
| Component | Maximum |
|---|---:|
| Aroon | 10 |
| OsMA | 10 |
| Williams Alligator | 8 |
| EMA alignment | 2 |
| MACD | 2 |
| RSI | 1 |
| Candle quality / fakeout protection | 5 |
| **Total** | **38** |

The ADX middle line is not used as a signal indicator or scoring input. Only +DI and -DI are used for direction, crossover, and spread.

## Fractal mapping and timeframe adaptation

- A period-3 fractal is confirmed only after all three right-side candles close.
- Downward/lower fractal arrow = bullish/CALL; upward/upper fractal arrow = bearish/PUT.
- A missing or late fractal does not erase DI direction or wide-X points; a provisional one-right-candle candidate may earn up to 5.7 points, while a fully confirmed DI-matching fractal earns 17.
- Aroon and OsMA preserve the elapsed-time lookback from the one-minute reference settings (Aroon 10; OsMA 10/20/10), scaled to the selected chart timeframe.
- SuperTrend remains removed from Dante Edition.

## Independent judgment engine

The weighted 100-point score measures technical confluence. A separate judgment layer evaluates whether the setup makes directional sense and can approve or hold the candidate signal.

Judgment evidence:
- DI directional authority: +2 when a clear DI leader exists.
- Wide-X development: +2 when the DI spread is widening with aligned velocity; +1 for an established spread.
- Fractal: +2 for a confirmed DI-matching period-3 fractal; +1 for a provisional one-right-candle candidate; -2 for a confirmed opposing fractal.
- Aroon, OsMA, and Alligator: +1 each when aligned; -1 each when opposed.
- Candle quality: +1 for a clean directional candle.

Judgment requires at least 4 points and a coherent evidence path. It holds when DI direction is unclear, both DI velocity and acceleration oppose the leader, two or more primary families oppose the leader, or a strongly rejecting opposing candle appears. A developing wide X can support an earlier judgment before full fractal confirmation, but it still needs an independent aligned family. The weighted score threshold remains 60/100. Judgment never changes the DI-authoritative direction.

The dashboard displays the judgment decision, points, and factor-by-factor evidence separately from the weighted score. This is an experimental rule-based filter, not a trained AI model or a guarantee of profitable trades.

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
