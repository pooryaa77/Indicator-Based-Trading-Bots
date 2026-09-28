# Heiken Ashi Dual EMA Trend Following Strategy

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Pure trend-following bot combining Heiken Ashi body momentum with dual Exponential Moving Average directional filters on XAUUSD.

## 2. Mathematical & Technical Foundation
Filters false breakouts by requiring both Heiken Ashi candle color alignment and EMA trend confirmation before taking positions.

## 3. Entry & Exit Rules
BUY: Bullish HA candle close with price above both EMAs.
SELL: Bearish HA candle close with price below both EMAs.
EXIT: HA color flip or EMA trailing stop.

## 4. Risk Management & Position Sizing
Risk-based lot calculation, deviation control, automated error logging.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
