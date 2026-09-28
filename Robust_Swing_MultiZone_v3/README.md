# Robust KAMA & Swing RSI Multi-Zone Trading System v3

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Third major iteration incorporating multi-zone support and resistance clearance gates.

## 2. Mathematical & Technical Foundation
Defines multiple price zones based on historical high/low ATR envelopes to confirm breakouts beyond major liquidity pools.

## 3. Entry & Exit Rules
BUY/SELL on state transition + zone breakout confirmation.

## 4. Risk Management & Position Sizing
Dynamic zone-anchored Stop Loss placement.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
