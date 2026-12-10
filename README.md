# Devil May Cry — Dante Edition

Independent Pocket Option signal-only service. Automatic execution is hard-disabled.

## Core scoring system (315 points)

Dante uses a fixed **315-point** core budget plus **100 LOGOS points**. Displayed strength is normalized to **100**.

| Indicator | Maximum points |
|---|---:|
| **SUPREME DI VOTE** (which DI line is on top only) | **110** |
| **DI Spread Strength** (gap size + widening) | **50** |
| **Vortex** (period 10) | **50** |
| **Fractal** (period 3; latest confirmed arrow persists) | **40** |
| **Williams %R** (period 9) | **15** |
| **Bulls Power** (EMA 11) | **15** |
| **ATR** (period 14) | **20** |
| **Bollinger Bandwidth** (period 20) | **15** |
| **Total** | **315** |

The Supreme DI Vote gives its 110-point vote to whichever of +DI or −DI is on top: +DI = BUY/CALL and −DI = SELL/PUT. It does not use velocity, acceleration, or the ADX main line. DI Spread Strength is a separate vote: 40 points measure the size of the current gap (up to a 25-point DI gap), and 10 points reward the gap widening (up to 5 DI points of growth). A shrinking gap receives no expansion points. This avoids counting DI separation inside Supreme DI Vote twice.

Fractal remains an independent directional vote: lower/down arrow = bullish CALL/BUY; upper/up arrow = bearish PUT/SELL. The latest confirmed arrow remains visible as the current fractal state until a newer confirmed arrow appears.

Vortex confirms directional movement when its VI+ / VI− spread agrees with the DI leader. Williams %R (9) contributes supporting momentum points, with stronger credit for an extreme-zone exit or a clear momentum move. Bulls Power (EMA 11) contributes supporting pressure points, with stronger credit when pressure is strengthening. These supporting indicators do not override the DI direction.

## LOGOS second-pass analysis (100 points)

LOGOS adds four 25-point stages without changing DI direction authority: **Market Structure** (DI gap, aligned spread velocity and acceleration), **Momentum** (Vortex spread, velocity and acceleration), **Volatility** (ATR quality plus Bollinger Bandwidth expansion), and **Price Action** (Fractal alignment plus candle body/rejection-wick quality). Each stage is shown as a separate vote.

The total is **415 raw points**, normalized to 0–100. LOGOS is a confluence heuristic, not a calibrated prediction model; compare results against a recorded sample before relying on it.

## Score grades

The raw 415-point total is normalized to a 0–100 displayed score:

- 0–69: NOT STRONG
- 70–74: GOOD
- 75–79: GREAT
- 80–89: EXCELLENT
- 90–100: DEVIL TRIGGER

The core and LOGOS votes are normalized from 415 raw points to 100. The score measures indicator confluence, not a calibrated win probability or guarantee of profit.

## Candle quality and fakeout protection

Candle quality and rejection-wick checks are safeguards, not extra points. A very small candle body or an extreme opposing wick can block a signal while leaving the indicator score visible for diagnosis.

## Live data and safety

- Uses available Pocket Option feed data; no synthetic candles are generated.
- Set `PO_AUTH_JSON` in the Render environment; credentials are not committed.
- Signal-only mode; automatic execution is hard-disabled.
