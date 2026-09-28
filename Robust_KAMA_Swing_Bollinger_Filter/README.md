# Robust KAMA & Swing RSI with Bollinger Volatility Filter

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD (Gold) / 1-Minute  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Augmented Robust-Swing trading system incorporating Bollinger Band volatility width expansion/contraction gates to prevent entering during consolidation squeezes.

## 2. Mathematical & Technical Foundation
Applies a 20-period 2.0-stddev Bollinger Band volatility filter. Trades are suppressed if the Bollinger bandwidth is below the minimum threshold (ranging market protection).

## 3. Entry & Exit Rules
BUY: Robust Bullish flip + Swing >= 50 + Bollinger Bands expanding outward.
SELL: Robust Bearish flip + Swing <= 50 + Bollinger Bands expanding outward.
EXIT: Trailing stop or opposite band boundary.

## 4. Risk Management & Position Sizing
Range filter prevents false breakout entries in tight market consolidations.

## 5. File Architecture
autotrade.py (order manager with range filter), justchart.py (Bollinger + KAMA + Swing signal engine), mt5_bootstrap.py (MT5 connector).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
