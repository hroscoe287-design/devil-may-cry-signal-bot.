# Devil May Cry — Dante Edition

Independent Pocket Option signal-only service. Automatic execution is hard-disabled.

## Original eight-indicator agreement judge

Dante evaluates eight directional indicator families, one vote per family:

1. ADX / DI — primary directional leader; +DI over -DI = CALL/BUY, -DI over +DI = PUT/SELL. ADX main line is used only as an activity check and is not plotted as a signal line.
2. Fractal — downward/lower arrow = bullish CALL/BUY; upward/upper arrow = bearish PUT/SELL. Period 3 confirmed fractals; early candidates are labelled provisional.
3. Williams Alligator — Lips/Teeth/Jaw alignment.
4. Aroon — paired with OsMA; they vote only when both agree.
5. OsMA — paired with Aroon; they vote only when both agree.
6. EMA 9/21 alignment.
7. MACD histogram direction.
8. RSI(5) directional band.

Each agreeing indicator contributes one of eight votes (12.5 percentage points). The score is agreement count / 8, expressed as a percentage. Aroon and OsMA remain two visible indicator votes, but both abstain unless the pair agrees; they are not allowed to contradict one another or independently veto the primary DI direction.

### Agreement levels

- 8/8 = UNANIMOUS — 100%
- 7/8 = EXTREME CONFLUENCE — 87.5%
- 6/8 = STRONG CONFLUENCE — 75%
- 5/8 = CONFIRMED — 62.5% (minimum qualifying agreement)
- 4/8 or fewer = WAIT

The selected signal direction follows the primary DI leader. A valid direction requires at least 5/8 votes; 7/8 and 8/8 are the strongest agreement levels. The displayed score is indicator agreement, not a measured win probability.

## DI crossover strength and duration guidance

- Wide DI separation (15+) that is expanding with aligned momentum produces **BIG X INCOMING** and a higher-quality setup.
- A small developing X remains eligible to pass the agreement judge, but receives a shorter recommended duration and a reversal caution.
- Weakening or reversing DI momentum raises the caution level.
- Duration guidance is informational only. It does not execute trades or guarantee a trade outcome.

## Aroon and OsMA settings

The original one-minute reference settings are Aroon 10 and OsMA 10 / 20 / 10. Periods scale proportionally with selected candle timeframe (with a minimum period of 2).

## Live data and safety

- Signal-only mode; automatic execution is hard-disabled.
- No synthetic candles are generated. Signals use available Pocket Option feed data.
- The broker asset catalog is loaded dynamically with a seed fallback.
- Set `PO_AUTH_JSON` in the Render environment; credentials are not committed.
- The displayed win-probability field is explicitly uncalibrated and is not a measured historical win rate. Signals are not guarantees of profit.


## Bollinger Bands judgment integration

- Settings: period 10, SMA, close price, standard-deviation multiplier 1.9.
- Bollinger Bands add a directional vote worth up to 10 points when price position and middle-band slope establish a direction.
- A confirmed close outside the upper/lower band can vote with the breakout direction; otherwise the middle-band position and slope must agree.
- Dynamic market-regime adjustment is bounded to +/-3 points: expanding bands can add up to 2 points to a confirmed breakout direction, middle-band trend alignment adds 1 point, and a failed outside-band breakout subtracts 3 points from the failed breakout direction.
- A narrow band squeeze is a breakout watch only; it does not invent a BUY/SELL direction.
- Band values and state are calculated from the latest closed candle. This is a confirmation aid, not a guarantee or a standalone trade instruction.
