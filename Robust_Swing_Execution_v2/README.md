# Robust KAMA & Swing RSI System Iteration v2

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Second architectural revision of the Robust Swing autotrader featuring refined KAMA period parameters.

## 2. Mathematical & Technical Foundation
Optimized KAMA filter coefficients for improved responsiveness during rapid volatility expansions.

## 3. Entry & Exit Rules
State flip + Swing boundary confirmation.

## 4. Risk Management & Position Sizing
Integrated freerisk partial profit-taking.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
