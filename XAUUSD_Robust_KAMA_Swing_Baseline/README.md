# XAUUSD Robust KAMA & Swing RSI Baseline Engine

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD (Gold) / Multi-Timeframe  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Baseline reference implementation of the Robust KAMA channel and Swing RSI strategy on Gold.

## 2. Mathematical & Technical Foundation
Full state machine implementation with ratcheting trailing levels, KAMA fast/slow lines, and smoothed Wilder's RSI.

## 3. Entry & Exit Rules
BUY/SELL on state transitions; trails support/resistance.

## 4. Risk Management & Position Sizing
Freerisk state persistence and trade report generation.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
