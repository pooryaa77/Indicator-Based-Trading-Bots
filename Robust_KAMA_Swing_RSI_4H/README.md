# Robust KAMA Channels & Swing RSI Position Trader (4-Hour)

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD (Gold) / 4-Hour (H4)  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Position trading system designed for 4-Hour timeframe capture of major commodity macroeconomic trends with minimal transaction turnover.

## 2. Mathematical & Technical Foundation
H4 bar synthesis with KAMA adaptive smoothing and 200-period ATR bands. Minimizes broker spread impact while capturing hundreds of pips per major gold trend cycle.

## 3. Entry & Exit Rules
BUY: 4-hour bar closes above ratcheting resistance band with Swing confirmation.
SELL: 4-hour bar closes below ratcheting support band with Swing confirmation.
EXIT: Trailing stop following H4 structural pivots.

## 4. Risk Management & Position Sizing
Position sizing dynamically accounts for wide H4 ATR distances, ensuring account risk remains fixed regardless of volatility.

## 5. File Architecture
autotrade.py (H4 execution loop), justchart.py (H4 signal engine), mt5_bootstrap.py (MT5 session manager).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
