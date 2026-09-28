# ADX & RSI Trend Strength Filter Trading Bot

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Algorithmic bot coupling the Average Directional Index (ADX) trend strength metric with RSI oscillator momentum.

## 2. Mathematical & Technical Foundation
ADX (14-period) measures trend strength regardless of direction. Trades are only permitted when ADX > 25 (strong trend). Direction is determined by RSI crossing key thresholds.

## 3. Entry & Exit Rules
BUY: ADX > 25 and RSI crosses above 50.
SELL: ADX > 25 and RSI crosses below 50.
EXIT: ADX rolls over or trailing stop.

## 4. Risk Management & Position Sizing
Prevents whipsaw losses during trendless consolidation regimes.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
