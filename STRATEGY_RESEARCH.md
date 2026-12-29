# Dante strategy research and benchmark plan

## Scope and safety

This work is deliberately isolated on \`research/dante-strategy-benchmark-v1\`. It does not change the production Generate path, dashboard response contract, Claude-authored work on \`main\`, or signal-only / automatic-execution-off settings.

There is no verifiable public ranking of the single most profitable New York or worldwide trader across all markets. This project therefore benchmarks documented strategy families and published research rather than copying unverifiable claims about private trader performance.

## What the current production path actually does

The current Generate path in \`main.py\`:

1. Captures one real broker candle snapshot and current broker tick.
2. Uses +DI versus -DI to select CALL or PUT; ADX main is excluded from the primary direction.
3. Requires the absolute DI spread to meet \`DANTE_MIN_PRIMARY_DI_GAP\` (default 3.0).
4. Treats confirmed fractals as support/scoring, not a mandatory entry gate.
5. Uses \`duration_engine.py\` and \`continuation_engine.py\` to score whether the DI direction has follow-through and to estimate duration.
6. Uses a continuation gate to return WAIT when readings are insufficient, weak, or strongly opposed.
7. Reports a strength score composed of 50% primary DI/fractal setup, 30% grouped indicator confluence, and 20% continuation/duration quality. This is not a win probability.
8. Keeps \`engine.py\`'s large weighted vote stack as a legacy diagnostic payload; the 2,360-point budget is not the final Generate decision formula.

Current confluence groups are STRUCTURE (20%), MOMENTUM/PRESSURE (25%), VOLATILITY/MARKET QUALITY (15%), and CONTINUATION/DURATION (40%). The largest concern is correlated evidence within and across these groups.

## Existing Dante assets to preserve and benchmark

- DI leader, gap size, gap expansion, velocity and acceleration.
- Supreme DI Vote, DI Dominator, DI Spread Strength, AI Super X and Direction Dominator.
- Confirmed fractals, ZigZag, Williams Alligator and LOGOS structure.
- Future Sight candle dominance, momentum acceleration, swing structure, wick rejection, breakout pressure and reversal/continuation.
- Buyer vs Seller Dominance AI, Bulls Power and Williams %R.
- Vortex, OsMA, MACD, Aroon, EMA, ATR, Bollinger/Bollinger Bandwidth, efficiency ratio and choppiness.
- Momentum Persistence, DI Fractal Continuation AI, feature_lab pattern memory/fakeout/regime diagnostics.
- APEX volatility-normalized trend, mean-reversion, pressure, regime and walk-forward model subsystem.

ADX main-line values must not be reintroduced as direction authority or custom-model features. Existing DI arrow mapping remains: confirmed lower-fractal/down arrow = CALL; confirmed upper-fractal/up arrow = PUT.

## External strategy families to compare

1. **Systematic trend following / time-series momentum** — use direction persistence, multi-horizon trend, volatility normalization and risk/runway measures. Academic evidence exists across diversified futures markets, but the original studies use much longer holding horizons than Dante's seconds-level expiry. Do not transfer their reported returns or parameters to Pocket Option.
2. **Breakout and retest** — Donchian/range boundaries, close confirmation, retest hold, failed-breakout rejection and room to the next structure.
3. **Mean reversion** — range-regime gating, normalized distance from mean, fast RSI/bounce confirmation, and explicit avoidance during trend expansion.
4. **Price-action / order-pressure proxies** — candle close location, body versus wick, rejection, swing progression and (only where a genuine volume feed exists) volume/order-flow confirmation.
5. **Regime selection** — trend, range/mean-reversion, transition, low-volatility and volatility-shock states. Do not force one strategy to trade every regime.

Published references:
- Moskowitz, Ooi and Pedersen, *Time Series Momentum*, Journal of Financial Economics (2012): https://doi.org/10.1016/j.jfineco.2011.11.003
- Hurst, Ooi and Pedersen, *A Century of Evidence on Trend-Following Investing* (2017): https://www.aqr.com/Insights/Research/Journal-Article/A-Century-of-Evidence-on-Trend-Following-Investing
- Kim, Tse and Wald, *Time series momentum and volatility scaling* (2016): https://ideas.repec.org/a/eee/finmar/v30y2016icp103-124.html
- Bailey et al., *The Probability of Backtest Overfitting* (2015): https://www.risk.net/journal-of-computational-finance/2471206/the-probability-of-backtest-overfitting
- Freqtrade lookahead-analysis methodology: https://www.freqtrade.io/en/stable/lookahead-analysis/

## Benchmark harness

\`strategy_benchmark.py\` compares these fixed, transparent candidates on completed OHLC candles:

- Dante DI leader (current baseline proxy).
- Dante DI plus a recent confirmed, correctly mapped fractal.
- EMA 8/21/55 trend stack.
- ATR Supertrend.
- Donchian 20-bar breakout.
- Range-gated mean reversion using z-score, RSI(3) and bounce.
- Candle close-location/pressure.
- Regime router.
- Equal-weight independent-family ensemble.
- Dante Supreme DI (gap expansion + leading DI slope), Super X (continuation confirmation), Buyer/Seller dominance (separate Bulls/Bears pressure), six-reading Future Sight, confirmed ZigZag structure, and a custom family-level ensemble of independent Dante experts.

The harness does not optimize thresholds on the test segment. It uses a chronological out-of-sample tail, next-bar-open entry, close after the chosen expiry-bar horizon, and treats ties as losses. It reports trade count, coverage, win rate, Wilson interval, break-even rate for the configured payout, expected value per unit, drawdown and regime breakdown.

This is an OHLC proxy only. Pocket Option binary expiry settlement must ultimately be evaluated against the actual broker tick at the exact expiry timestamp. Candle-close approximations are not enough to claim a live edge.

## Proposed next architecture (not yet integrated)

A regime-aware, family-level ensemble:

- **Regime router:** identify trend / range / transition / shock before selecting which expert families are eligible.
- **Trend expert:** DI dynamics + EMA/KAMA slope + Supertrend + persistence; DI is evidence, not duplicated five times.
- **Breakout expert:** Donchian/range break + retest + candle pressure + runway.
- **Mean-reversion expert:** z-score + RSI/bounce + rejection; disabled in a strong trend regime.
- **Structure expert:** confirmed fractals + ZigZag swing quality/age + LOGOS market structure.
- **Custom Dante expert:** Supreme DI / DI Dominator / DI Spread Strength / Super X / Buyer-Seller / Future Sight / Momentum Persistence, with shared underlying features deduplicated so correlated readings do not multiply-vote.
- **Meta decision layer:** combine expert-family outputs, not every raw indicator. Calibrate probabilities only on chronological, purged, out-of-sample events for the exact asset, timeframe and expiry. If sample size or confidence interval is inadequate, return WAIT/uncalibrated rather than displaying a fake 90/100 as a win probability.

No family receives a production weight because it sounds prestigious or has a strong backtest elsewhere. A family earns influence only if it improves Dante's held-out, exact-expiry results versus the existing DI-led baseline.

## Required real-market validation

Before merging the new architecture:
- Obtain real Pocket Option OHLC and, ideally, tick-level entry/expiry outcomes for each asset/timeframe.
- Compare 5s, 10s, 15s and other selected expiries separately; do not pool incompatible horizons.
- Keep OTC and non-OTC assets separate unless data demonstrates they behave similarly.
- Include the actual payout and tie/settlement rules.
- Use chronological walk-forward tests with a purge at least as long as the outcome horizon.
- Report trade count, coverage, win rate, Wilson 95% interval, EV per trade, drawdown, losing streaks, regime split, and calibration.
- Check for lookahead, repeated-trial overfitting and survivorship/selection bias.
- Require a meaningful out-of-sample sample and positive lower confidence bound versus payout break-even before any strategy family can control live direction.

## Current status

The isolated benchmark harness and unit tests are added on the research branch only. It has not yet been run against the user's real broker candle archive. Nothing in this branch is deployed or allowed to alter live signal decisions.
