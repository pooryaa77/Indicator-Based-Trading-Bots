# US30 (Dow Jones) Robust KAMA & Swing RSI Trading Bot

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** US30 (Dow Jones Index) / Multi-Timeframe  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Index trading engine applying the Farid Helalat Robust KAMA channel state machine and Swing RSI momentum to US30 (Dow Jones Industrial Average).

## 2. Mathematical & Technical Foundation
Configured for US30 equity index volatility dynamics with customized pip/point tolerances and index trading hours. Evaluates KAMA channels and ratcheting support/resistance lines.

## 3. Entry & Exit Rules
BUY: US30 KAMA state flips bullish + Swing >= 50.
SELL: US30 KAMA state flips bearish + Swing <= 50.
EXIT: Trailing support/resistance ratchet or opposite flip.

## 4. Risk Management & Position Sizing
US30 specific point sizing, index spread verification, error logging to US30_order_errors.txt.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
