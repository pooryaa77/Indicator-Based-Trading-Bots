# XAUUSD Robust KAMA & Swing RSI Experimental Branch

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD (Gold) / Multi-Timeframe  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Experimental branch exploring alternative symbol suffixes (.x) and modified state recovery routines on MetaTrader 5.

## 2. Mathematical & Technical Foundation
Tests broker symbol variants (e.g. XAUUSD.x) with multi-state tracking JSON engines.

## 3. Entry & Exit Rules
BUY/SELL on state flips; multi-ticket handling.

## 4. Risk Management & Position Sizing
Full state persistence files for multi-account safety.

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
