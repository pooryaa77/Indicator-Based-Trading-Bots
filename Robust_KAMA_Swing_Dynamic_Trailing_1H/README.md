# Robust KAMA & Swing RSI Dynamic Trailing Engine (1-Hour)

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD (Gold) / 1-Hour (H1)  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
1-Hour timeframe implementation of the dynamic ATR ratchet trailing engine with freerisk break-even automation.

## 2. Mathematical & Technical Foundation
H1 timeframe calculation of KAMA bands with ATR volatility trailing stop updating directly on the MT5 server ticket.

## 3. Entry & Exit Rules
BUY/SELL on H1 regime flip; trailing stop ratchets behind favorable 1-hour candle closes.

## 4. Risk Management & Position Sizing
Fixed percentage risk with automated break-even protection once 1R target is reached.

## 5. File Architecture
autotrade.py (H1 trade execution & trailing manager), justchart.py (H1 signal generator), mt5_bootstrap.py (connection handler).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
