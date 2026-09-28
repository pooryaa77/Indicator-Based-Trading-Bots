# Heiken Ashi & Stochastic Oscillator Multi-Asset Trader

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Comprehensive trading framework combining Heiken Ashi trend filtering with Stochastic Oscillator cycle turning points.

## 2. Mathematical & Technical Foundation
Stochastic %K/%D crossover in extreme zones confirms entry into continuing Heiken Ashi trends.

## 3. Entry & Exit Rules
BUY on bullish HA with Stochastic crossing above 20; SELL on bearish HA with Stochastic crossing below 80.

## 4. Risk Management & Position Sizing
Dynamic risk lot sizing, spread threshold check.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
