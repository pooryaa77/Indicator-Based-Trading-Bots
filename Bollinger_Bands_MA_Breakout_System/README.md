# Bollinger Bands & Moving Average Breakout / Reversal System

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** Forex & Commodities / Multi-Timeframe  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Classic quantitative volatility breakout and mean-reversion strategy pairing 20-period Bollinger Bands with directional Moving Average crossovers and automated trade logging.

## 2. Mathematical & Technical Foundation
Calculates standard 20-period Bollinger Bands (2.0 standard deviations) and 50/200 period Moving Averages. Identifies volatility squeezes followed by directional expansions.

## 3. Entry & Exit Rules
BUY: Candle close piercing lower band followed by reversal above MA or upper band expansion.
SELL: Candle close piercing upper band followed by reversal below MA or lower band expansion.
EXIT: Middle band (SMA 20) target or trailing stop.

## 4. Risk Management & Position Sizing
Integrated journal_manager.py records every entry, exit, slippage, and PnL metrics.

## 5. File Architecture
main.py (live trading engine), backtest.py (backtesting simulator), journal_manager.py (trade journal & performance tracking), mt5_setup.py (MT5 connection setup).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
