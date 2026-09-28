# Multi-EMA Bounded Range Trader

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Multi-EMA system augmented with upper and lower range boundary caps to reject trades near long-term structural barriers.

## 2. Mathematical & Technical Foundation
Restricts trade entry if price is within a defined margin of macro 1600-period EMA boundaries.

## 3. Entry & Exit Rules
Trades executed only in open space between macro support and resistance.

## 4. Risk Management & Position Sizing
Higher win-rate by eliminating trades directly into institutional resistance.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
