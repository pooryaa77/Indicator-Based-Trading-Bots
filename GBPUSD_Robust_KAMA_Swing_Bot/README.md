# GBPUSD Robust KAMA & Swing RSI Forex Bot

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** GBPUSD / Multi-Timeframe  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Dedicated GBPUSD trading bot calibrated for British Pound volatility cycles using Robust KAMA channels and Swing RSI.

## 2. Mathematical & Technical Foundation
KAMA channels adapt dynamically to GBPUSD high-volatility moves. Ratcheting state machine provides mechanical trailing support/resistance.

## 3. Entry & Exit Rules
BUY/SELL on GBPUSD state flips confirmed by Swing momentum.

## 4. Risk Management & Position Sizing
Risk-based lot sizing, spread control, trade reporting to GBPUSD_trade_report.csv.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
