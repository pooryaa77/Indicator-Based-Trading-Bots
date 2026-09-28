# EURUSD Heiken Ashi & EMA Trend Strategy

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
EURUSD-optimized implementation of the Heiken Ashi EMA trend following system tailored for foreign exchange pip dynamics.

## 2. Mathematical & Technical Foundation
Tuned specifically for EURUSD volatility cycles with calibrated EMA lengths and spread tolerance.

## 3. Entry & Exit Rules
BUY/SELL on HA candle color confirmation with EMA directional slope.

## 4. Risk Management & Position Sizing
Fixed percentage risk sizing adjusted for EURUSD tick values.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
