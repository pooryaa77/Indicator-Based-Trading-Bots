# Heiken Ashi & Parabolic SAR Trend Reversal Bot

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Trend reversal identification system using Heiken Ashi candle transitions confirmed by Parabolic SAR dynamic dot flips.

## 2. Mathematical & Technical Foundation
Identifies early trend reversals when Heiken Ashi candlesticks shift color concurrently with a Parabolic SAR flip, providing precise early entries.

## 3. Entry & Exit Rules
BUY: First green HA candle following red sequence + SAR flips below price.
SELL: First red HA candle following green sequence + SAR flips above price.
EXIT: SAR flip or trailing stop.

## 4. Risk Management & Position Sizing
Tight stop loss placed at the Parabolic SAR level; dynamic lot sizing.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
