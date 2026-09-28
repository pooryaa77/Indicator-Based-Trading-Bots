# MQL5 Native Indicator Source Code (Robust & Swing)

> **Category:** MQL5 Source Indicator Library  
> **Target Asset / Timeframe:** MetaTrader 5 MQL5 / Universal  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Original MetaTrader 5 MQL5 source code implementing the Farid Helalat Robust indicator and Swing indicator that power the Python autotrading bots.

## 2. Mathematical & Technical Foundation
Robust.mq5: Adaptive KAMA channels, True Range SMA multipliers, and ratcheting trailing support/resistance state machine in native MQL5.
Swing.mq5: Wilder's RSI with 3-period KAMA adaptive smoothing in native MQL5.

## 3. Entry & Exit Rules
Reference indicator scripts used for charting, visual validation, and algorithmic verification against Python implementations.

## 4. Risk Management & Position Sizing
Compiled .ex5 indicators provide visual levels on MT5 charts.

## 5. File Architecture
Robust.mq5 (Robust KAMA channel indicator source), Swing.mq5 (Swing RSI smoothed indicator source).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
