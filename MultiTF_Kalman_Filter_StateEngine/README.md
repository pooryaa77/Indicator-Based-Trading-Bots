# Multi-Timeframe Kalman Filter State Engine with Persistence

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD (Gold) / 1D, 4H, 1H, 15M, 5M Timeframes  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Enterprise-grade multi-timeframe Kalman Filter trading bot capable of monitoring and trading across 5 timeframes simultaneously with persistent JSON state tracking.

## 2. Mathematical & Technical Foundation
Evaluates independent Kalman state vectors across 1D, 4H, 1H, 15M, and 5M candles. Manages active trades per timeframe via XAUUSD_active_trades.json, preventing state desynchronization.

## 3. Entry & Exit Rules
Timeframe-specific entries triggered when price confirms local Kalman trend in alignment with higher-timeframe state vector.
EXIT: Dynamic trailing stops and automated trade journaling to CSV.

## 4. Risk Management & Position Sizing
Individual risk limits per timeframe, multi-ticket trailing stop maintenance, and automatic ticket recovery upon restart.

## 5. File Architecture
kalman_bot.py (multi-timeframe execution engine), kalman_limitedrange.py (bounded range filter module), backtester.py (multi-TF backtest harness), mt5_setup.py (MT5 connection setup).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
