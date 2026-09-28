# Robust KAMA & Swing RSI Live Production Deployment

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Production-configured deployment package for live account execution on MetaTrader 5.

## 2. Mathematical & Technical Foundation
Fully integrated Robust KAMA and Swing RSI logic with active freerisk state engine and transaction logging.

## 3. Entry & Exit Rules
Automated order submission, trailing stop maintenance, and position recovery.

## 4. Risk Management & Position Sizing
Strict broker execution guardrails (slippage, spread, deviation limits).

## 5. File Architecture
autotrade.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
