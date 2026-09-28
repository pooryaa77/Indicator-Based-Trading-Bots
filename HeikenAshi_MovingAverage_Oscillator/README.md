# Heiken Ashi & Moving Average Oscillator Strategy

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Foundational trend strategy pairing Heiken Ashi smoothed price series with a Moving Average Oscillator (Price - MA).

## 2. Mathematical & Technical Foundation
Moving Average Oscillator gauges trend strength and distance from mean, triggering entries when Heiken Ashi confirms oscillator expansion.

## 3. Entry & Exit Rules
BUY when oscillator turns positive and HA is green; SELL when oscillator turns negative and HA is red.

## 4. Risk Management & Position Sizing
Standard risk percentages and trailing stop logic.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
