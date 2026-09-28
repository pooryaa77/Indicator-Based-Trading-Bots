# Heiken Ashi Histogram Momentum Trader (5-Minute)

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
5-minute timeframe edition of the Heiken Ashi Histogram momentum bot designed for smoother swing entries and reduced transaction costs.

## 2. Mathematical & Technical Foundation
5-minute aggregation provides more reliable momentum histogram expansions and filters out random 1-minute order flow spikes.

## 3. Entry & Exit Rules
BUY/SELL on zero-line crossover of the 5-minute HA histogram.

## 4. Risk Management & Position Sizing
ATR-scaled stop loss and dynamic trailing profit targets.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
