# Devil May Cry — Dante Edition

Independent Pocket Option signal-only service. Automatic execution is hard-disabled.

## AI SUPER X — 300-point selected-timeframe continuation indicator

AI SUPER X is a dedicated 300-point scored vote. It evaluates the current +DI / −DI leader and the strength of the separation on the selected chart timeframe. It reports:

- CALL or PUT direction inherited strictly from the DI leader.
- Continuation force from 0–100 and a STRONG / MODERATE / WEAK label.
- 300-point contribution scaled by continuation force.
- Selected timeframe in seconds.
- Estimated useful continuation window in seconds, using the DI persistence estimate when available; otherwise it uses a conservative one-candle fallback only when force is sufficiently strong.
- Supporting diagnostics: DI gap, gap velocity, acceleration, Williams %R confirmation, and Bulls Power confirmation.

A weak, fading, or directionless DI move receives WAIT / 0 points. AI SUPER X does not reverse the DI leader. The continuation window is an estimate, not a guarantee or calibrated probability.

## Scoring budget

The active indicator weights total **1,520 raw points**:

| Indicator group | Maximum points |
|---|---:|
| Supreme DI Vote | 110 |
| DI Spread Strength | 85 |
| Fractal | 40 |
| Vortex | 50 |
| Williams %R | 40 |
| Bulls Power | 40 |
| ATR | 20 |
| Bollinger Bandwidth | 15 |
| LOGOS: Market Structure, Momentum, Volatility, Price Action | 120 |
| DI Dominator | 50 |
| Direction Dominator | 200 |
| Future Sight: six candle-analysis votes | 180 |
| Momentum Persistence (MPI) | 60 |
| DI Fractal Continuation AI | 60 |
| Buyer vs Seller Dominance AI | 150 |
| **AI SUPER X** | **300** |
| **Total** | **1,520** |

The displayed weighted strength is normalized to 0–100. The indicator agreement score is shown separately. Neither score is a calibrated win probability.

## Direction authority and safeguards

- +DI above −DI = CALL; −DI above +DI = PUT. ADX main-line values do not choose direction.
- Supporting indicators add confluence but do not silently reverse the DI leader.
- Future Sight conflict, DI carry-through, candle-quality, and fakeout checks can leave the final action at WAIT even when component scores are visible.
- MPI's optional gate is off by default.
- The bot is signal-only; automatic execution is hard-disabled.

## Live data and deployment

- Uses available Pocket Option broker feed data; no synthetic candles are generated.
- Set `PO_AUTH_JSON` in the Render environment; credentials are not committed.
- Render service: `devil-may-cry-signal-bot`.
- Health endpoint: `/api/health`.
