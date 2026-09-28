# Robust KAMA & Swing RSI Aggressive Scalping Variant

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
High-frequency aggressive variant of Robust Swing designed with relaxed entry barriers for active market environments.

## 2. Mathematical & Technical Foundation
Permits earlier trigger entries on partial zone touches (Trigger 4 mode) to maximize trade frequency during strong momentum runs.

## 3. Entry & Exit Rules
Aggressive early entry on leading edge touches; tighter trailing stops.

## 4. Risk Management & Position Sizing
Higher frequency with scaled risk per position.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
