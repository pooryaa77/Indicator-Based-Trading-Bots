# EURUSD Parabolic SAR & Stochastic 5-Minute Trader

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
5-minute trend-following system on EURUSD utilizing Parabolic SAR for dynamic trailing trend direction and Stochastic Oscillator for pullback entries.

## 2. Mathematical & Technical Foundation
Parabolic SAR (step 0.02, max 0.2) defines the primary trend and serves as dynamic support/resistance. Stochastic Oscillator captures pullbacks within the established SAR trend.

## 3. Entry & Exit Rules
BUY: SAR below price (bullish) + Stochastic turning up from oversold.
SELL: SAR above price (bearish) + Stochastic turning down from overbought.
EXIT: Parabolic SAR flip (Stop and Reverse) or take-profit target.

## 4. Risk Management & Position Sizing
ATR-based Stop Loss, spread verification, and position state persistence.

## 5. File Architecture
autotrade.py (execution), justchart.py (SAR & Stoch calculations), mt5_bootstrap.py (MT5 bootstrap).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
