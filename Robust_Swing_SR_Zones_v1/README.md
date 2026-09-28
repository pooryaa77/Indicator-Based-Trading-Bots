# Robust KAMA & Swing RSI with Support/Resistance Zones v1

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Augmented system incorporating horizontal support and resistance zone detection into Robust Swing signals.

## 2. Mathematical & Technical Foundation
Identifies key price pivot zones and conditions Robust Swing entries on clear breakouts above resistance or below support.

## 3. Entry & Exit Rules
Regime flip + zone breakout confirmation.

## 4. Risk Management & Position Sizing
Stop loss anchored just outside the broken support/resistance zone.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
