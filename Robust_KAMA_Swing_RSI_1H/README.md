# Robust KAMA Channels & Swing RSI Swing Trader (1-Hour)

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD (Gold) / 1-Hour (H1)  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Macro swing trading bot capturing multi-day gold trends using 1-Hour Robust KAMA envelope bands and KAMA-smoothed RSI momentum.

## 2. Mathematical & Technical Foundation
Operates on 1-hour bars utilizing 200-period ATR macro volatility bounds. Ratcheting support/resistance provides wide structural stops adapted to institutional liquidity cycles.

## 3. Entry & Exit Rules
BUY Entry: Close breaks above resistance + 0.1*ATR with Swing >= 50.
SELL Entry: Close breaks below support - 0.1*ATR with Swing <= 50.
EXIT: Trend flip or trailing support/resistance touch.

## 4. Risk Management & Position Sizing
Conservative 0.5% risk per trade, wider pip thresholds (SL min 120 pips, extra buffers), freerisk break-even adjustment.

## 5. File Architecture
autotrade.py (macro order executor), justchart.py (1-hour technical signal generator), mt5_bootstrap.py (MT5 connection bootstrap).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
