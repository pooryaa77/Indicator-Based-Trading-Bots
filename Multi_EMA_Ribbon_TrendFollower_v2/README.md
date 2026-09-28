# Multi-EMA Ribbon Trend Follower Iteration v2

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Second generation of the Multi-EMA Ribbon strategy with refined touch tolerance filters.

## 2. Mathematical & Technical Foundation
Includes between-band validation and touch margin filters to prevent premature entries on shallow pullbacks.

## 3. Entry & Exit Rules
EMA touch entries with confirmed wick rejection.

## 4. Risk Management & Position Sizing
Standard risk percentages and trailing stop management.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
