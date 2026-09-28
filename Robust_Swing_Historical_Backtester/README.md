# Robust KAMA & Swing RSI Full Historical Backtesting Engine

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Comprehensive historical backtesting suite for the Robust Swing strategy with equity curve generation and CSV export.

## 2. Mathematical & Technical Foundation
Simulates historical execution over long-term candle data, logging every trade to backtest_trades.csv and calculating equity drawdowns.

## 3. Entry & Exit Rules
Simulated signal execution engine.

## 4. Risk Management & Position Sizing
Outputs equity_curve.png, backtest_equity.csv, and performance statistics.

## 5. File Architecture
autotrade.py, backtest.py, backtest_equity.csv, backtest_trades.csv, equity_curve.png, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
