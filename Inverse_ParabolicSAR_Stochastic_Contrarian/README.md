# Inverse Parabolic SAR & Stochastic Contrarian Bot

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Contrarian mean-reversion bot that capitalizes on false Parabolic SAR breakouts by fading momentum when Stochastic indicates exhaustion.

## 2. Mathematical & Technical Foundation
Reverses standard trend-following signals: when Parabolic SAR flips but Stochastic is severely overextended, the bot takes a mean-reverting fade trade.

## 3. Entry & Exit Rules
BUY when SAR is bearish but Stochastic is deeply oversold; SELL when SAR is bullish but Stochastic is deeply overbought.

## 4. Risk Management & Position Sizing
Includes backtest_inverted.py simulator and equity CSV logs for contrarian performance analysis.

## 5. File Architecture
autotrade.py, backtest_inverted.py, justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
