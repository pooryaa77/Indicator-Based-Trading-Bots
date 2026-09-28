# Parabolic SAR & Stochastic Reversion Bot (5-Minute)

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
5-minute timeframe implementation of the Parabolic SAR and Stochastic oscillator pairing for swing momentum.

## 2. Mathematical & Technical Foundation
5-minute candle structure provides cleaner cycle oscillations and reduces false SAR flip signals.

## 3. Entry & Exit Rules
BUY/SELL on 5-minute SAR trend alignment with Stochastic pullback reversal.

## 4. Risk Management & Position Sizing
ATR-based stop distances, freerisk break-even logic, automated JSON signal persistence.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
