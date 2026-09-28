# EURUSD Robust KAMA & Swing RSI Execution Engine

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
High-fidelity EURUSD execution engine utilizing Robust KAMA adaptive channels and Swing RSI momentum.

## 2. Mathematical & Technical Foundation
Tuned specifically for EURUSD intraday volatility profiles with custom pip thresholds.

## 3. Entry & Exit Rules
BUY/SELL on state flips confirmed by smoothed RSI.

## 4. Risk Management & Position Sizing
Dynamic risk lot sizing, spread guardrails.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
