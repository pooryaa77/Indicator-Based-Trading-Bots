# Parabolic SAR Dynamic Trailing Stop System

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Autonomous trading bot driven by Wilder's Parabolic SAR (Stop and Reverse) for mechanical trend following and dynamic stop ratcheting.

## 2. Mathematical & Technical Foundation
Calculates Parabolic SAR acceleration factors. Moves Stop Loss with each advancing SAR dot directly on the MetaTrader 5 trade ticket.

## 3. Entry & Exit Rules
BUY when price breaks above SAR; SELL when price breaks below SAR.
EXIT: Continual trailing at SAR price.

## 4. Risk Management & Position Sizing
Mechanical trailing stop eliminates emotional exit decisions.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
