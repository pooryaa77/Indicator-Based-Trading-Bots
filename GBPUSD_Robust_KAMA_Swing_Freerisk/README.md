# GBPUSD Robust KAMA & Swing RSI with Freerisk Engine

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** GBPUSD / Multi-Timeframe  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Advanced edition of the GBPUSD bot featuring an automated freerisk state engine with partial profit-taking and break-even stop adjustments.

## 2. Mathematical & Technical Foundation
Integrates GBPUSD_freerisk_state.json to monitor open positions. Once profit target milestone is achieved, partially closes position and moves SL to cost.

## 3. Entry & Exit Rules
BUY/SELL on confirmed state flip; partial close at 1R; remainder trails via ratcheting support/resistance.

## 4. Risk Management & Position Sizing
Automated capital protection via freerisk state tracking.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
