# Robust KAMA Channels & Swing RSI Algorithmic Trader (15-Minute)

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD (Gold) / 15-Minute (M15)  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Medium-term intraday momentum strategy running Robust KAMA adaptive channels and Swing RSI on 15-minute Gold candles for reduced noise and higher signal quality.

## 2. Mathematical & Technical Foundation
15-minute KAMA channels filter out lower-timeframe market noise. The ratcheting state machine trails key support/resistance levels calculated over 600 bars of historical data.

## 3. Entry & Exit Rules
BUY Entry: Bullish KAMA regime flip confirmed by Swing RSI > 50 threshold.
SELL Entry: Bearish KAMA regime flip confirmed by Swing RSI < 50 threshold.
EXIT: Trailing stop loss ratchets with each new favorable swing level.

## 4. Risk Management & Position Sizing
Dynamic risk percentage sizing with ATR-scaled stop loss distances, freerisk partial profit-taking, and spread validation.

## 5. File Architecture
autotrade.py (order lifecycle management), justchart.py (15-minute indicator state calculator), mt5_bootstrap.py (connection initialization).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
