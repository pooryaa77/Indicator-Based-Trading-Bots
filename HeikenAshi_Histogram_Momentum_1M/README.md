# Heiken Ashi Histogram Momentum Scalper (1-Minute)

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
High-frequency scalping bot utilizing a custom Heiken Ashi Histogram oscillator to capture rapid micro-momentum bursts on 1-minute Gold.

## 2. Mathematical & Technical Foundation
Measures the rate of change and delta between Heiken Ashi Close and Open prices, formatting it as a momentum histogram with zero-line crossovers.

## 3. Entry & Exit Rules
BUY: Histogram flips from negative to positive with increasing momentum bars.
SELL: Histogram flips from positive to negative with increasing momentum bars.
EXIT: Histogram momentum deceleration or trailing SL.

## 4. Risk Management & Position Sizing
Fast execution with tight ATR trailing stop suited for scalping.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
