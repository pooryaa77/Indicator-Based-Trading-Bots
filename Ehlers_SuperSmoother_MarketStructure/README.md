# John Ehlers' SuperSmoother Filter & Market Structure Bot

> **Category:** Indicator & Mathematical Trading Bot  
> **Target Asset / Timeframe:** XAUUSD / Forex  
> **Execution Engine:** MetaTrader 5 (MT5) / Python API  

---

## 1. Strategy Overview
Advanced digital signal processing (DSP) trading bot combining John Ehlers' 2-Pole SuperSmoother low-pass filter with automated Market Structure analysis.

## 2. Mathematical & Technical Foundation
Implements Ehlers' SuperSmoother Filter (2-pole Butterworth IIR filter removing market noise with minimal lag). Analyzes Market Structure (Higher Highs, Higher Lows, Lower Lows, Lower Highs) to identify structural breaks (BOS) and changes of character (CHoCH).

## 3. Entry & Exit Rules
BUY: Bullish Market Structure break confirmed by positive SuperSmoother filter slope.
SELL: Bearish Market Structure break confirmed by negative SuperSmoother filter slope.
EXIT: Structural invalidation level or trailing SuperSmoother band.

## 4. Risk Management & Position Sizing
Stop loss anchored to key market structure swing pivots; dynamic position sizing.

## 5. File Architecture
autotrade.py (DSP execution engine), justchart.py (Ehlers filter & market structure calculator), mt5_bootstrap.py (session manager).

---
*Security Note: All API keys, passwords, and sensitive credentials have been fully sanitized and externalized to environment variables (`MT5_LOGIN`, `MT5_PASSWORD`, `OPENROUTER_API_KEY`).*
