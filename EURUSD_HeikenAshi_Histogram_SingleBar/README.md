# EURUSD Heiken Ashi Histogram Single-Bar Confirmation Bot

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Specialized EURUSD bot requiring single-bar confirmation on the Heiken Ashi histogram before committing capital.

## 2. Mathematical & Technical Foundation
Waits for a single confirmed bar closure after a histogram flip, ensuring signals are not repainting or transient.

## 3. Entry & Exit Rules
BUY: Confirmed bar 1 close above histogram zero line.
SELL: Confirmed bar 1 close below histogram zero line.
EXIT: Reverse single-bar close or fixed TP/SL.

## 4. Risk Management & Position Sizing
Spread filter and conservative lot allocation.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
