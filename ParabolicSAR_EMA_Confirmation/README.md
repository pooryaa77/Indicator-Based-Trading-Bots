# Parabolic SAR with Exponential Moving Average Confirmation

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Hybrid trend system utilizing Parabolic SAR for exit trailing and Exponential Moving Average slope for trend direction filtering.

## 2. Mathematical & Technical Foundation
Trades are only permitted when Parabolic SAR signal aligns with the directional slope of the 50-period EMA.

## 3. Entry & Exit Rules
BUY: SAR flip to bullish AND price > EMA slope > 0.
SELL: SAR flip to bearish AND price < EMA slope < 0.
EXIT: Opposite SAR dot appearance.

## 4. Risk Management & Position Sizing
Dual confirmation minimizes whipsaw losses during range-bound chop.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
