# Robust KAMA Channels & Swing RSI Algorithmic Trader (1-Minute)

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD (Gold) / 1-Minute (M1)  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
High-frequency trend-following system based on Kaufman's Adaptive Moving Average (KAMA) channels with volatility bands (Robust Indicator) and adaptive Wilder's RSI (Swing Indicator) for gold scalping.

## 2. Mathematical & Technical Foundation
Calculates Fast/Slow KAMA on Close with 14-period and 200-period ATR channel width. Implements a finite state machine: Bullish state (q0=61) ratchets trailing support upwards; Bearish state (q0=173) ratchets trailing resistance downwards. Swing oscillator applies 3-period KAMA smoothing to 14-period RSI.

## 3. Entry & Exit Rules
BUY Entry: State flips to Bullish AND Swing >= 50.0. SL set to support line.
SELL Entry: State flips to Bearish AND Swing <= 50.0. SL set to resistance line.
EXIT: Dynamic ratcheting stop loss or trend reversal.

## 4. Risk Management & Position Sizing
Risk-based lot sizing (0.5% balance risk per signal), maximum spread filter (300 points), deviation check (80 points), and state persistence via JSON files.

## 5. File Architecture
autotrade.py (MT5 order execution & position tracking), justchart.py (signal generation & indicator engine), mt5_bootstrap.py (broker connector).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
