# Multi-Chart Concurrent Robust KAMA & Swing RSI Engine

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** Multi-Asset & Multi-Timeframe  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Concurrent multi-chart execution engine running simultaneous Robust KAMA and Swing RSI evaluations across multiple asset streams.

## 2. Mathematical & Technical Foundation
Asynchronously evaluates indicator state engines across multiple chart contexts simultaneously, coordinating unified order execution.

## 3. Entry & Exit Rules
Multi-symbol parallel entry evaluation with unified portfolio risk caps.

## 4. Risk Management & Position Sizing
Global exposure limits preventing portfolio over-allocation across correlated assets.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
