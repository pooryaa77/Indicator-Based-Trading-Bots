# Adaptive Kalman Filter with WMA/SMA & ATR Volatility Bot

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD (Gold) / Multi-Timeframe  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
State-space estimation trading bot utilizing an Adaptive Kalman Filter whose process and measurement noise covariances (Q and R) dynamically scale with ATR volatility.

## 2. Mathematical & Technical Foundation
Kalman estimation formula: adapts measurement noise R = (k_R * ATR)^2 and process noise Q = (k_Q * ATR)^2. Compares Kalman state estimate against Weighted Moving Average (WMA) and Simple Moving Average (SMA) to identify high-probability trend momentum.

## 3. Entry & Exit Rules
BUY: Price and Kalman estimate cross above MA with ATR volatility expansion.
SELL: Price and Kalman estimate cross below MA with ATR volatility expansion.
EXIT: Trailing stop loss based on ATR multiples.

## 4. Risk Management & Position Sizing
Dual-ticket position management: opens two tickets simultaneously with different profit targets; automated journal logging to trading_journal.csv.

## 5. File Architecture
config.py (trading & connection parameters), indicators.py (Kalman filter, WMA, SMA, Wilder ATR), kalman_backtester.py (historical simulation engine), main_strategy.py (live strategy loop), mt5_connector.py (terminal API).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
