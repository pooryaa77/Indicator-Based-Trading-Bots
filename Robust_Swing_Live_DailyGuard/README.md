# Robust KAMA & Swing RSI Live Bot with Daily Loss Guard

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Production-hardened live trading bot featuring a Daily Loss Guardrail state machine to enforce risk discipline.

## 2. Mathematical & Technical Foundation
Monitors cumulative daily profit and loss via XAUUSD_daily_guard_state.json. Automatically terminates trading for the day if maximum daily drawdown limit is reached.

## 3. Entry & Exit Rules
Standard Robust Swing signals conditioned on daily loss limit not breached.

## 4. Risk Management & Position Sizing
Daily capital preservation circuit breaker protecting trading accounts.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
