# Bollinger Bands & Multi-MA Mean Reversion Iteration Suite

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** Forex & Commodities / Multi-Timeframe  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Three progressive iterations (BB.py, BB2.py, BB3.py) exploring parameter optimization of Bollinger Bands mean-reversion and multi-timeframe moving average filters.

## 2. Mathematical & Technical Foundation
BB.py: Baseline Bollinger Band envelope bounce strategy.
BB2.py: Adds Moving Average trend filter to trade only in direction of macro trend.
BB3.py: Adds dynamic ATR trailing stop and multi-stage profit targets.

## 3. Entry & Exit Rules
Mean reversion entry upon band touches during ranging regimes; trend breakout entry when bandwidth expands.

## 4. Risk Management & Position Sizing
Progressively refined risk parameters from fixed lot sizing to dynamic ATR-based position sizing.

## 5. File Architecture
BB.py (v1 baseline), BB2.py (v2 with MA filter), BB3.py (v3 with dynamic ATR trailing stops).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
