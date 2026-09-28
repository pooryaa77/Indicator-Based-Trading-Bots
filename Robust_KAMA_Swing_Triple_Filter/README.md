# Robust KAMA & Swing RSI Triple Confirmation Bot

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD (Gold) / Multi-Timeframe  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Triple-barrier confirmation architecture requiring simultaneous alignment of KAMA regime flip, Swing RSI boundary momentum, and distance clearance gates before execution.

## 2. Mathematical & Technical Foundation
Implements 3 strict validation gates: 1) Structural trend flip from ratcheting state engine, 2) Swing oscillator crossing boundary zone (40/60 levels), 3) Minimum candle momentum distance exceeding noise threshold.

## 3. Entry & Exit Rules
BUY: All 3 bullish rules satisfied simultaneously.
SELL: All 3 bearish rules satisfied simultaneously.
EXIT: Ratcheting trailing support/resistance or ATR trailing stop.

## 4. Risk Management & Position Sizing
Strict multi-gate filtering eliminates low-probability whipsaw trades during market consolidations.

## 5. File Architecture
autotrade.py (multi-rule execution coordinator), justchart.py (triple-rule signal evaluation engine), mt5_bootstrap.py (terminal bridge).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
