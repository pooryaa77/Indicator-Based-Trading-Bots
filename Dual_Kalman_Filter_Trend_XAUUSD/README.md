# Dual Adaptive Kalman Filter Trend Trading System

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD (Gold) / Multi-Timeframe  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Advanced dual-state Kalman Filter system employing fast and slow Kalman filter parameters to model short-term momentum and underlying price equilibrium.

## 2. Mathematical & Technical Foundation
Fast Kalman filter tracks real-time price updates while Slow Kalman filter smooths macro price drift. State crossovers combined with volatility bounds generate robust trend signals.

## 3. Entry & Exit Rules
BUY: Fast Kalman crosses above Slow Kalman with positive slope.
SELL: Fast Kalman crosses below Slow Kalman with negative slope.
EXIT: Reverse crossover or ATR-based stop loss.

## 4. Risk Management & Position Sizing
Configurable risk per trade, multi-timeframe confirmation, and dynamic ATR bracketed targets.

## 5. File Architecture
config.py (bot parameters), strategy.py (dual Kalman core logic), backtester.py (vectorized & event-driven backtester), mt5_connect.py (MT5 interface).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
