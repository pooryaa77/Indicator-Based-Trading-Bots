# Robust KAMA & Swing RSI Offline Backtesting Suite

> **Category:** Backtesting & Simulation Suite  
> **Target Asset / Timeframe:** XAUUSD (Gold) / Historical Data  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Dedicated offline historical backtesting suite for the Robust-Swing strategy with simulated MetaTrader 5 API mock environment and CSV performance reporting.

## 2. Mathematical & Technical Foundation
Emulates MT5 tick-by-tick and bar-by-bar execution locally without needing an active broker connection. Computes exact fill prices, slippage, and state transitions.

## 3. Entry & Exit Rules
Simulates historical buy/sell executions according to Robust KAMA flips and Swing RSI confirmations.

## 4. Risk Management & Position Sizing
Generates detailed trade metrics in XAUUSD_backtest_report.csv including win rate, profit factor, max drawdown, and equity curves.

## 5. File Architecture
autotrade_backtest.py (backtest runner), justchart.py (signal generation), MetaTrader5.py (offline mock MT5 class), mt5_bootstrap.py (bootstrap handler).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
