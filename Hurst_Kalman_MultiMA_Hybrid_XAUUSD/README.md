# Hurst Exponent & Adaptive Kalman Filter Multi-MA Hybrid System

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD (Gold) / M1 Execution + H1 Macro Regime  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Sophisticated quantitative hybrid trading system combining macro regime filtering (H1 Hurst Exponent), high-frequency noise reduction (Kalman Filter), and multi-MA touch support/resistance levels.

## 2. Mathematical & Technical Foundation
1) Macro Regime: Computes Hurst Exponent on H1 bars. Only permits trades if H > 0.55 (persistent trending market).
2) Noise Filtering: Adaptive Kalman Filter filters M1 closes.
3) Multi-MA Touches: Evaluates dynamic touch interactions with 7 distinct moving averages (13, 18, 50, 500, 1600 periods on High/Low/Close).

## 3. Entry & Exit Rules
BUY: Hurst > 0.55 + Kalman trend bullish + Price touches key MA support level without breaching lower bounds.
SELL: Hurst > 0.55 + Kalman trend bearish + Price touches key MA resistance level without breaching upper bounds.
EXIT: ATR-based trailing stop or opposite MA envelope touch.

## 4. Risk Management & Position Sizing
Dynamic risk lot sizing, spread threshold check, and multi-regime gating eliminating range chop.

## 5. File Architecture
autotrade.py (hybrid execution orchestrator), justchart.py (Hurst, Kalman & Multi-MA mathematical signal generator), mt5_bootstrap.py (session manager).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
