# Dante Strategy Intelligence Library

## Purpose and limits

This repository contains an auditable strategy playbook, not copied books or a claim that any trader's method guarantees profit. The agent operationalizes testable rule families and evaluates them against completed, real broker candles. It does not ingest or reproduce entire copyrighted books, paywalled articles, private forums, or proprietary trading systems. It records public source metadata and concise, original summaries instead.

A strategy is eligible for live confirmation only after causal walk-forward testing on the same asset, timeframe, expiry, broker feed, and payout conditions. A published strategy's reputation is not evidence of short-expiry profitability.

## Strategy families represented

| Family | Historical concepts | Dante mapping | Key caution |
|---|---|---|---|
| Trend / tape following | Dow Theory; Livermore-style tape and trend confirmation; moving-average trend systems | +DI/-DI leadership, EMA stack, Alligator, Supertrend | Trend systems lag and whipsaw in ranges |
| Price structure | Wyckoff accumulation/distribution, supply/demand, swing highs/lows | Confirmed period-2 fractals, ZigZag, Future Sight swing structure | Pivot confirmation is delayed; never use unconfirmed pivots |
| Breakout / volatility expansion | Donchian channels, Turtle Trading, volatility breakout | Prior-range Donchian breakout, Super X, Bollinger bandwidth, ATR runway | Breakouts fail in low-liquidity/choppy conditions |
| Mean reversion | Bollinger bands, oscillator extremes, statistical reversion | Williams %R, RSI, Bollinger position, range regime | Must be regime-gated; do not fade strong trends |
| Momentum / rate of change | MACD, ROC, momentum persistence, oscillator slope | Bulls Power, Williams %R slope, DI velocity, Vortex | Correlated oscillators must not count as independent votes |
| Market pressure | Candle body/close location, wick rejection, buyer-vs-seller pressure | Future Sight, candle pressure, buyer/seller dominance | OHLC pressure is a proxy, not centralized order flow |
| Risk / market quality | ATR, volatility scaling, expectancy, drawdown controls | ATR runway, spread quality, candle quality, payout-aware EV | Volatility is not directional evidence |

## Six-decade research timeline (selected public foundations)

- 1960s–1970s: Dow Theory and classical trend/market-structure analysis; Richard Wyckoff's tape-reading, accumulation/distribution and supply-demand framework; J. Welles Wilder's directional movement and volatility tools (published in *New Concepts in Technical Trading Systems*, 1978).
- 1980s: systematic trend-following and breakout rules became more formalized; Richard Dennis and William Eckhardt's Turtle experiment (1983–1984) popularized rule-based Donchian breakouts, volatility-based position sizing and disciplined exits.
- 1990s: quantitative momentum, time-series trend and volatility-managed portfolio research expanded; Kaufman's adaptive moving-average / efficiency-ratio work provided a way to distinguish directional movement from noisy path movement.
- 2000s: regime-aware allocation, statistical validation and robust backtesting became increasingly important; Chan's *Quantitative Trading* and related practitioner work emphasize data quality, transaction costs and out-of-sample testing.
- 2010s: machine learning and systematic research increasingly emphasized purged / walk-forward validation, multiple-testing awareness, probability calibration and monitoring model decay.
- 2020s: market microstructure, regime classification, ensemble learning and robust ML validation remain active research areas; short-expiry OTC broker products require separate validation because their feed, payout and settlement mechanics differ from exchange-traded markets.

## Core source register

These are starting points for primary or reputable references. Access and licensing vary; the project stores metadata and original summaries, not full copyrighted texts.

1. Charles H. Dow / Dow Theory: *The Wall Street Journal* editorials (1900s); later synthesis by Robert Rhea, *The Dow Theory* (1932).
2. Richard D. Wyckoff: *Studies in Tape Reading* (1910); *The Richard D. Wyckoff Method of Trading and Investing in Stocks* (1931).
3. Jesse Livermore: *How to Trade in Stocks* (1940).
4. J. Welles Wilder Jr.: *New Concepts in Technical Trading Systems* (1978), including Directional Movement, ATR, RSI and Parabolic SAR.
5. Richard Dennis / William Eckhardt: Turtle Trading rules (1983–84); original rules and later public reproductions should be checked for provenance.
6. John Bollinger: *Bollinger on Bollinger Bands* (2001); original band methodology and regime caveats.
7. Perry Kaufman: *Trading Systems and Methods* (first edition 1987; later editions), including efficiency ratio and adaptive systems.
8. Ernest P. Chan: *Quantitative Trading* (2008) and *Algorithmic Trading* (2013), practical research, backtesting and execution.
9. Moskowitz, Ooi & Pedersen (2012), “Time Series Momentum,” *Journal of Financial Economics*.
10. Hurst, Ooi & Pedersen (2017), “A Century of Evidence on Trend-Following Investing,” *The Journal of Portfolio Management*.
11. Bailey et al. (2014), “The Probability of Backtest Overfitting,” *The Journal of Computational Finance*.
12. López de Prado (2018), *Advances in Financial Machine Learning*, including purged cross-validation and backtest selection risk.

## Agent rules

1. Use completed real candles for historical features; never synthetic/demo candles.
2. Use a single immutable snapshot for every indicator in one Generate request.
3. DI direction remains authoritative: +DI above -DI means CALL; -DI above +DI means PUT. ADX main line is excluded.
4. Correlated indicators are grouped into independent families; no vote multiplication from multiple transforms of the same OHLC series.
5. Mean reversion is only eligible in a mean-reverting regime; breakout/trend rules are not assumed to work in every regime.
6. The agent may abstain with WAIT. It never changes direction to oppose the DI leader.
7. Strength is an evidence index, not a win probability. A probability may be shown only after calibration and out-of-sample validation for the exact asset/timeframe/expiry.
8. Store each signal, snapshot metadata, and matured outcome. Keep training and test windows chronological; use walk-forward / purged validation and include payout break-even, expectancy, drawdown and confidence intervals.
9. Track performance separately by asset, timeframe, expiry, session and market regime. Do not pool OTC and exchange-market results.
10. Signal-only operation is mandatory; automatic execution remains disabled.

## Data acquisition roadmap

- Pocket Option: authenticated live tick/candle feed and broker asset catalog; source of truth for the signal's execution market.
- Exchange feeds: use public OHLC/trade data only for cross-market research; never substitute them for Pocket Option candles.
- Academic sources: journal articles and public working papers; record DOI, title, authors, year, URL and a concise original summary.
- Public forums: Reddit, TradingView public ideas, futures.io and public trader communities may reveal hypotheses and failure modes. Treat anecdotes as unverified leads, not training labels or ground truth.
- Books / printed material: record bibliographic metadata and abstracted rules. Do not scrape or store full copyrighted books/articles without a license.
- News / macro: optional regime context only; it must not be treated as a candle-derived entry trigger.

## Validation checklist before production promotion

- [ ] Real, timestamped broker candles with duplicates/gaps/outlier checks.
- [ ] No look-ahead leakage; confirmed fractals only after right-side confirmation.
- [ ] Chronological train/validation/test split and walk-forward results.
- [ ] Results per asset, timeframe and expiry; OTC separated.
- [ ] Payout-aware expected value and confidence intervals.
- [ ] At least 100 out-of-sample signals per exact configuration before considering calibration; more is preferable.
- [ ] Paper/signal-only shadow run and drift monitoring.
- [ ] Review and approval before any production decision gate changes.
