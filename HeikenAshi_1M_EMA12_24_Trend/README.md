# Heiken Ashi 1-Minute Trend Follower with EMA 12 & 24

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
High-speed scalping bot combining smoothed Heiken Ashi candlesticks with fast Exponential Moving Average crossovers (EMA 12 & 24) on Gold.

## 2. Mathematical & Technical Foundation
Calculates Heiken Ashi OHLC bars to filter market noise and computes 12-period and 24-period EMAs. Validates directional momentum through candlestick color sequence and EMA slope.

## 3. Entry & Exit Rules
BUY: Heiken Ashi turns green + EMA 12 crosses above EMA 24.
SELL: Heiken Ashi turns red + EMA 12 crosses below EMA 24.
EXIT: Trailing stop or opposite candle reversal.

## 4. Risk Management & Position Sizing
Spread and deviation filters, fixed percentage risk sizing, and state JSON tracking.

## 5. File Architecture
autotrade.py (execution), justchart.py (indicator calculations), mt5_bootstrap.py (session connector).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
