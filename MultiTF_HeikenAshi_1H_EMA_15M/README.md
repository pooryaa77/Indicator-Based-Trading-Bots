# Multi-Timeframe 1H Heiken Ashi & 15M EMA Pullback Bot

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Multi-timeframe strategy establishing trend bias on 1-Hour Heiken Ashi charts and executing pullback entries on 15-Minute EMA crossovers.

## 2. Mathematical & Technical Foundation
Higher-timeframe (1H) Heiken Ashi determines macro market regime; lower-timeframe (15M) EMA alignment times optimal entry points in the direction of the macro trend.

## 3. Entry & Exit Rules
BUY: 1H HA green + 15M EMA bullish crossover.
SELL: 1H HA red + 15M EMA bearish crossover.
EXIT: 15M EMA reverse cross or 1H HA trend termination.

## 4. Risk Management & Position Sizing
Higher win-rate multi-timeframe confirmation reducing false signals.

## 5. File Architecture
autotrade.py, justchart.py, justchart2.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
