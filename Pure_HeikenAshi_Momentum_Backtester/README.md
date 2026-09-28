# Pure Heiken Ashi Momentum Strategy & HTML Backtester

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Pure Heiken Ashi candlestick momentum trading system bundled with a custom Python backtester generating interactive HTML performance reports.

## 2. Mathematical & Technical Foundation
Evaluates pure Heiken Ashi candle dynamics (no lower shadow for strong uptrends, no upper shadow for strong downtrends) for directional entries.

## 3. Entry & Exit Rules
BUY on consecutive flat-bottom green candles; SELL on consecutive flat-top red candles.

## 4. Risk Management & Position Sizing
Includes full backtesting suite (backtest.py) outputting equity curve visualization and trade statistics to HTML (HAStrategy.html).

## 5. File Architecture
autotrade.py (live bot), backtest.py (backtest engine), HAStrategy.html (report), justchart.py, mt5_bootstrap.py.

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
