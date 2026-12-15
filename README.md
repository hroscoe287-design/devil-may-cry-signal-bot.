# Devil May Cry — Dante Edition

Independent Pocket Option signal-only service. Automatic execution is hard-disabled.

## Core scoring system (350 points)

Dante uses a fixed **350-point** core budget plus **120 LOGOS points** and the additive **50-point DI DOMINATOR**. Displayed strength is normalized to **100**.

| Indicator | Maximum points |
|---|---:|
| **SUPREME DI VOTE** (which DI line is on top only) | **110** |
| **DI Spread Strength** (gap size + widening) | **85** |
| **Vortex** (period 10) | **50** |
| **Fractal** (period 3; latest confirmed arrow persists) | **40** |
| **Williams %R** (period 9) | **40** |
| **Bulls Power** (EMA 11) | **40** |
| **ATR** (period 14) | **20** |
| **Bollinger Bandwidth** (period 20) | **15** |
| **Core total** | **400** |

**Additional DI DOMINATOR vote: 50 points** (15 leader direction, 15 gap separation, 10 gap widening, 10 fresh crossover). This is additive and does not reduce existing weights.

The Supreme DI Vote gives its 110-point vote to whichever of +DI or −DI is on top: +DI = BUY/CALL and −DI = SELL/PUT. It does not use velocity, acceleration, or the ADX main line. DI Spread Strength is a separate vote: 40 points measure the size of the current gap (up to a 25-point DI gap), and 10 points reward the gap widening (up to 5 DI points of growth). A shrinking gap receives no expansion points. This avoids counting DI separation inside Supreme DI Vote twice.

Fractal remains an independent directional vote: lower/down arrow = bullish CALL/BUY; upper/up arrow = bearish PUT/SELL. The latest confirmed arrow remains visible as the current fractal state until a newer confirmed arrow appears.

Vortex confirms directional movement when its VI+ / VI− spread agrees with the DI leader. Williams %R (9) contributes up to 40 supporting momentum points: 40 for a strong slope / extreme-zone exit and 20 for aligned momentum. Bulls Power (EMA 11) contributes up to 40 supporting pressure points: 40 when aligned pressure is strengthening and 20 when aligned pressure is present but not strengthening. Both remain supporting votes and cannot override DI direction. The full engine budget is now 1,220 raw points after this +50-point increase. These supporting indicators do not override the DI direction.

## LOGOS second-pass analysis (120 points)

LOGOS adds four stages without changing DI direction authority: **Market Structure (35 points)** (DI gap, aligned spread velocity and acceleration), **Momentum (35 points)** (Vortex spread, velocity and acceleration), **Volatility (25 points)** (ATR quality plus Bollinger Bandwidth expansion), and **Price Action (25 points)** (Fractal alignment plus candle body/rejection-wick quality). The two directional stages receive the larger weights.

The existing core + LOGOS system remains **470 raw points**. DI DOMINATOR adds 50 points, for **520** before the separate Direction Dominator vote. LOGOS is a confluence heuristic, not a calibrated prediction model; compare results against a recorded sample before relying on it.\n\n## DIRECTION DOMINATOR — one averaged 200-point vote\n\nDIRECTION DOMINATOR is added **on top of** the existing 470-point system; none of the original indicator weights are reduced or redistributed. Its six sub-indicators—**Structure (45)**, **Pressure (40)**, **Expansion (35)**, **Momentum (30)**, **Pullback (25)**, and **Persistence (25)**—are normalized, signed, and averaged into one CALL/PUT vote worth up to 200 points. Opposing readings offset each other; WAIT readings count as neutral. The six sub-indicators are shown as diagnostics but are not six separate votes. The combined system is **720 raw points**, normalized to 0–100. The engine reports its own CALL/PUT comparison separately so disagreements are visible. The original DI leader remains the final signal-direction authority; the added engine does not silently rewrite that rule. These are confluence scores, not calibrated win probabilities or guarantees.

## Score grades

The raw 720-point total is normalized to a 0–100 displayed score:

- 0–69: NOT STRONG
- 70–74: GOOD
- 75–79: GREAT
- 80–89: EXCELLENT
- 90–100: DEVIL TRIGGER

The original core and LOGOS votes plus DI DOMINATOR and Direction Dominator are normalized from 720 raw points to 100. The score measures indicator confluence, not a calibrated win probability or guarantee of profit.

## Candle quality and fakeout protection

Candle quality and rejection-wick checks are safeguards, not extra points. A very small candle body or an extreme opposing wick can block a signal while leaving the indicator score visible for diagnosis.

## Live data and safety

- Uses available Pocket Option feed data; no synthetic candles are generated.
- Set `PO_AUTH_JSON` in the Render environment; credentials are not committed.
- Signal-only mode; automatic execution is hard-disabled.


## DANTE 12-CANDLE FUTURE SIGHT — six added votes

Future Sight examines the last **12 completed real broker candles** (excluding the currently forming candle when identified by its timestamp). It contributes six independent directional votes, each worth up to 30 points (**180 additional raw points**): candle dominance, momentum acceleration, swing structure, wick rejection, breakout pressure, and reversal/continuation. Each vote can be CALL, PUT, or neutral WAIT. The full judgment is now **20 votes / 900 raw points** (the existing 720-point system plus Future Sight's 180 points), normalized to 0–100. It is a price-action hypothesis to be validated on historical and forward samples, not a guarantee or calibrated probability.
