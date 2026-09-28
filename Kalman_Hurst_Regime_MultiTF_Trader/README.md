# Kalman Filter & Hurst Exponent Multi-Timeframe Portfolio Trader

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** EURUSD & XAUUSD / M5, M15, H1 Timeframes  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Multi-asset, multi-timeframe quantitative trading engine combining PyKalman state filtering, mathematical Hurst Exponent regime detection, and Excel journal logging.

## 2. Mathematical & Technical Foundation
Computes Hurst Exponent via variance-of-differences polynomial regression across 20 lags. Classifies market into Trending (H > 0.5) or Mean-Reverting (H < 0.5). PyKalman filter generates smooth state estimates.

## 3. Entry & Exit Rules
BUY: H > 0.5 (trending regime) + Price crosses above Kalman estimate + ATR filter check.
SELL: H > 0.5 (trending regime) + Price crosses below Kalman estimate + ATR filter check.
EXIT: Trailing stop or regime shift (H drops below 0.5).

## 4. Risk Management & Position Sizing
1.0% risk per trade dynamically calculated from ATR(14) stop distance; automated lifecycle tracking to Excel (trade_log.xlsx).

## 5. File Architecture
tfs.py (complete trading bot, PyKalman filter, Hurst exponent calculator, Excel logger).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
