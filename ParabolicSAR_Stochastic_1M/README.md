# Parabolic SAR & Stochastic Reversion Bot (1-Minute)

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
1-minute high-frequency trading bot pairing Parabolic SAR directional tracking with Stochastic Oscillator overbought/oversold cycle timing.

## 2. Mathematical & Technical Foundation
Combines trend-following SAR with oscillating Stochastic to buy dips in uptrends and sell rallies in downtrends on 1-minute Gold.

## 3. Entry & Exit Rules
BUY: SAR below price + Stochastic %K crosses %D below 30.
SELL: SAR above price + Stochastic %K crosses %D above 70.
EXIT: SAR flip or Stochastic cycle completion.

## 4. Risk Management & Position Sizing
Fast scalping parameters with tight risk limits and spread guardrails.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
