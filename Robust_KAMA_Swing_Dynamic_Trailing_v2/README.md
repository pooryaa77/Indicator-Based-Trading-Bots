# Robust KAMA & Swing RSI with Dynamic Trailing Ratchet v2

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD (Gold) / 1-Minute  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Refined iteration of the Robust-Swing architecture featuring advanced dynamic trailing stops, multi-stage partial take-profit, and freerisk state machine.

## 2. Mathematical & Technical Foundation
Combines KAMA channel state flips with an active ATR multiplier trailing stop (`TRAIL_ATR_MULTIPLIER = 1.2`) that dynamically tightens behind price advances.

## 3. Entry & Exit Rules
BUY/SELL: State transition + Swing momentum.
EXIT: Active ATR trailing stop continuously adjusted in MetaTrader 5 order modifications.

## 4. Risk Management & Position Sizing
Automated freerisk engine: partially closes 50% volume at initial profit threshold and moves Stop Loss to break-even + spread cost.

## 5. File Architecture
autotrade.py (dynamic trailing & freerisk manager), justchart.py (indicator calculations), mt5_bootstrap.py (session setup).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
