# Heiken Ashi EMA Crossover Trading Bot v2

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Second generation Heiken Ashi EMA trading system featuring optimized EMA parameters and enhanced ATR trailing exit logic.

## 2. Mathematical & Technical Foundation
Refined moving average smoothing with strict candle body ratio filtering (ensuring strong trend candles without opposing wicks).

## 3. Entry & Exit Rules
BUY: Strong bullish HA candle + EMA crossover.
SELL: Strong bearish HA candle + EMA crossunder.
EXIT: Dynamic trailing stop based on ATR multiplier.

## 4. Risk Management & Position Sizing
Automated ticket tracking, freerisk break-even trigger, spread protection.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
