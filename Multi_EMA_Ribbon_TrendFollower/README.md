# Multi-EMA Ribbon Trend Following Bot

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Quantitative trend-following system based on a multi-period Exponential Moving Average ribbon (EMAs 13, 18, 50, 500, 1600).

## 2. Mathematical & Technical Foundation
Calculates a ribbon of short, medium, and long-term moving averages. Identifies trend alignment when EMAs expand in correct hierarchical order.

## 3. Entry & Exit Rules
BUY when price touches EMA ribbon during full bullish alignment; SELL during full bearish alignment.

## 4. Risk Management & Position Sizing
Trailing stop placed behind the next deeper EMA level in the ribbon.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
