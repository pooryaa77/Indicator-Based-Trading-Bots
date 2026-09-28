# Heiken Ashi Histogram Bot with Fixed SL & TP

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Mechanical execution bot pairing Heiken Ashi Histogram momentum with predetermined fixed pip Stop Loss and Take Profit targets.

## 2. Mathematical & Technical Foundation
Eliminates trailing stop ambiguity by enforcing fixed risk-reward ratios (e.g. 1:1.5 or 1:2) on every histogram momentum breakout.

## 3. Entry & Exit Rules
BUY/SELL on histogram momentum trigger with immediate hard SL and hard TP submitted with the initial order.

## 4. Risk Management & Position Sizing
Deterministic risk management with fixed pip limits per trade.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
