# Kalman Filter Range-Bounded Algorithmic Trader

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD (Gold) / Multi-Timeframe  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Specialized edition of the Kalman Filter bot featuring mathematical range boundary filters to prevent trading during tight consolidation bands.

## 2. Mathematical & Technical Foundation
Calculates rolling volatility boundaries around the Kalman estimate. Trades are strictly conditioned upon the price breaking out of the bounded equilibrium channel with confirmed momentum.

## 3. Entry & Exit Rules
BUY: Breakout above upper range boundary with bullish Kalman gradient.
SELL: Breakdown below lower range boundary with bearish Kalman gradient.
EXIT: Trailing stop or mean reversion back into range.

## 4. Risk Management & Position Sizing
Limits drawdown during sideways chop; strict stop loss placement at channel midpoints.

## 5. File Architecture
kalman_bot.py (range-bounded execution bot), backtester.py (historical simulation engine), mt5_setup.py (connection initialization).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
