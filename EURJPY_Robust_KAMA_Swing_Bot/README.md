# EURJPY Robust KAMA & Swing RSI Forex Bot

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** EURJPY / Multi-Timeframe  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Cross-currency forex autotrader tailored for EURJPY trend dynamics using Robust KAMA channels and Wilder's RSI smoothing.

## 2. Mathematical & Technical Foundation
Calculates KAMA channels and ratcheting state engine on EURJPY prices, filtering out cross-currency market noise.

## 3. Entry & Exit Rules
BUY/SELL on EURJPY regime flip with Swing oscillator confirmation.

## 4. Risk Management & Position Sizing
Forex pip risk management, spread guardrails.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
