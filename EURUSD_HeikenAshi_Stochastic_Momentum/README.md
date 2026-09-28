# EURUSD Heiken Ashi & Stochastic Momentum Scalper

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Intraday trading system on EURUSD combining Heiken Ashi trend continuity with Stochastic Oscillator overbought/oversold momentum triggers.

## 2. Mathematical & Technical Foundation
Uses Heiken Ashi candles to establish trend bias, while the Stochastic Oscillator (%K=14, %D=3) pinpoints entry timing out of oversold (<20) or overbought (>80) zones.

## 3. Entry & Exit Rules
BUY: Green Heiken Ashi candle + Stochastic crossing above 20 from oversold.
SELL: Red Heiken Ashi candle + Stochastic crossing below 80 from overbought.
EXIT: Dynamic trailing stop or reverse Stochastic cross.

## 4. Risk Management & Position Sizing
EURUSD spread monitoring, percentage balance risk sizing, JSON signal synchronization.

## 5. File Architecture
autotrade.py (order lifecycle), justchart.py (HA & Stochastic signals), mt5_bootstrap.py (MT5 interface).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
