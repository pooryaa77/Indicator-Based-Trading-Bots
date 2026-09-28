# EURUSD Robust KAMA & Swing RSI Forex Bot

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** EURUSD / Multi-Timeframe  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Major forex pair implementation of the Robust KAMA channels and Swing RSI strategy with full position tracking and trade reporting.

## 2. Mathematical & Technical Foundation
Operates on EURUSD prices with calibrated ATR channels, trailing support/resistance lines, and smoothed RSI boundaries.

## 3. Entry & Exit Rules
BUY/SELL on EURUSD state transitions with confirmation.

## 4. Risk Management & Position Sizing
State persistence via EURUSD_open_trades_state.json and trade reporting to EURUSD_trade_report.csv.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
