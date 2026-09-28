# Robust KAMA & Swing RSI Dynamic Take-Profit Trailing Bot

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Specialized edition replacing fixed take-profit targets with a dynamic ATR-based trailing take-profit engine.

## 2. Mathematical & Technical Foundation
Rather than closing at a static price target, the bot lets winning trades run while ratcheting a trailing TP stop behind expanding price.

## 3. Entry & Exit Rules
BUY/SELL on state flips; exit solely via trailing profit ratchets.

## 4. Risk Management & Position Sizing
Maximizes profit on parabolic trend extensions.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
