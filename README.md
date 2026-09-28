# Quantitative Indicator & Mathematical Trading Bots Suite

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg?logo=python&logoColor=white)](https://www.python.org/)
[![MetaTrader 5](https://img.shields.io/badge/MetaTrader-5-green.svg)](https://www.mql5.com/)
[![License](https://img.shields.io/badge/License-MIT-purple.svg)](LICENSE)
[![Signal Processing](https://img.shields.io/badge/Signal%20Processing-Kalman%20%7C%20Ehlers%20%7C%20Hurst-orange.svg)](https://scipy.org/)
[![Trading](https://img.shields.io/badge/Trading-Forex%20%7C%20Metals%20%7C%20Indices-yellow.svg)](https://www.metatrader5.com/)

An institutional-grade portfolio of **63 autonomous algorithmic trading systems, mathematical engines, and signal processing bots** deployed via the MetaTrader 5 (MT5) Python API. 

This repository bridges advanced mathematical engineering—including **State-Space Kalman Filtering**, **Hurst Exponent Fractal Regime Switching**, and **John Ehlers' SuperSmoother Digital Filters**—with sophisticated multi-tier technical architectures (Farid Helalat Robust KAMA Swing engines, Multi-MA Ribbon touch rules, Heiken Ashi momentum decoders, and Parabolic SAR dynamic ratchets).

---

## Table of Contents
- [Executive Overview](#executive-overview)
- [Mathematical & Algorithmic Foundations](#mathematical--algorithmic-foundations)
  - [1. Adaptive State-Space Kalman Filtering](#1-adaptive-state-space-kalman-filtering)
  - [2. Hurst Exponent & Fractal Regime Switching](#2-hurst-exponent--fractal-regime-switching)
  - [3. John Ehlers' 2-Pole SuperSmoother Filter](#3-john-ehlers-2-pole-supersmoother-filter)
  - [4. Kaufman's Adaptive MA (KAMA) & Farid Helalat S/R Engine](#4-kaufmans-adaptive-ma-kama--farid-helalat-sr-engine)
  - [5. Heiken Ashi Trend Synthesis & Multi-Timeframe Decomposition](#5-heiken-ashi-trend-synthesis--multi-timeframe-decomposition)
  - [6. Parabolic SAR & Non-Linear Trailing Mechanisms](#6-parabolic-sar--non-linear-trailing-mechanisms)
- [System Architecture & Lifecycle](#system-architecture--lifecycle)
- [Catalog of the 63 Algorithmic Systems](#catalog-of-the-63-algorithmic-systems)
  - [Cluster A: Kalman Filtering, State-Space & Fractal Bots](#cluster-a-kalman-filtering-state-space--fractal-bots)
  - [Cluster B: John Ehlers Digital Signal Processing](#cluster-b-john-ehlers-digital-signal-processing)
  - [Cluster C: Robust KAMA Multi-Zone Swing Framework](#cluster-c-robust-kama-multi-zone-swing-framework)
  - [Cluster D: Multi-EMA Ribbon & Structural Trend Following](#cluster-d-multi-ema-ribbon--structural-trend-following)
  - [Cluster E: Heiken Ashi Momentum & Stochastic Suites](#cluster-e-heiken-ashi-momentum--stochastic-suites)
  - [Cluster F: Parabolic SAR & Mean-Reversion Frameworks](#cluster-f-parabolic-sar--mean-reversion-frameworks)
  - [Cluster G: Production Engines, Backtesting & Research Harnesses](#cluster-g-production-engines-backtesting--research-harnesses)
- [Execution Guardrails & Risk Management](#execution-guardrails--risk-management)
- [Repository Structure](#repository-structure)
- [Getting Started & Configuration](#getting-started--configuration)
- [Disclaimer](#disclaimer)

---

## Executive Overview

Financial time series exhibit extreme non-stationarity, regime switching, and high noise-to-signal ratios. Standard lagging indicators (e.g., vanilla Moving Averages or static RSI oscillators) frequently suffer from whipsaw losses during transitions between trending and mean-reverting regimes.

This suite approaches automated execution through quantitative rigor:
1. **Dynamic Noise Adaptation:** Dynamic tuning of measurement variance based on current volatility ($\text{ATR}$ scaling).
2. **Phase-Space Regime Classification:** Identifying persistent trends ($H > 0.5$) versus mean-reverting ranges ($H < 0.5$) prior to signal evaluation.
3. **Multi-Scale Structural Hierarchy:** 7-moving-average dynamic envelopes (SMMA, EMA, LWMA from 13 to 1600 periods) determining institutional macro trend, intermediate pullback zones, and micro entry triggers.
4. **State-Machine Execution Engines:** Decoupled signal calculation (`justchart.py`) and execution orchestration (`autotrade.py`) with state persistence, freerisk partial closes, and daily loss guards.

---

## Mathematical & Algorithmic Foundations

### 1. Adaptive State-Space Kalman Filtering

The Kalman filter models the unobserved true market price and latent velocity in state space, filtering out high-frequency microstructure noise:

$$\mathbf{x}_k = \begin{bmatrix} p_k \\ v_k \end{bmatrix}, \quad \mathbf{x}_k = \mathbf{F}_k \mathbf{x}_{k-1} + \mathbf{w}_k, \quad \mathbf{w}_k \sim \mathcal{N}(0, \mathbf{Q})$$

$$\mathbf{F} = \begin{bmatrix} 1 & \Delta t \\ 0 & 1 \end{bmatrix}, \quad \mathbf{H} = \begin{bmatrix} 1 & 0 \end{bmatrix}$$

Measurement equation observing tick/bar close price $z_k$:
$$z_k = \mathbf{H} \mathbf{x}_k + v_k, \quad v_k \sim \mathcal{N}(0, R_k)$$

#### Volatility-Adaptive Noise Scaling ($R_k$):
Standard Kalman filters use static measurement noise $R$, causing either excessive lag during breakouts or false triggers during consolidation. In our adaptive bots:
$$R_k = R_{\text{base}} \cdot \left( \frac{\text{ATR}_k(14)}{\overline{\text{ATR}}} \right)^2$$
- In low-volatility compression, $R_k$ contracts, allowing rapid detection of price shifts.
- In high-volatility expansions, $R_k$ expands, preventing erratic over-trading against outliers.

```
Prior Update:
  x̂_k|k-1 = F * x̂_k-1|k-1
  P_k|k-1 = F * P_k-1|k-1 * F^T + Q

Kalman Gain:
  K_k = P_k|k-1 * H^T * (H * P_k|k-1 * H^T + R_k)^(-1)

Posterior Update:
  x̂_k|k = x̂_k|k-1 + K_k * (z_k - H * x̂_k|k-1)
  P_k|k = (I - K_k * H) * P_k|k-1
```

---

### 2. Hurst Exponent & Fractal Regime Switching

To eliminate whipsaws, the system evaluates the long-memory properties of the return series using Rescaled Range ($R/S$) analysis across rolling windows $N$:

$$(R/S)_N = \frac{1}{S_N} \left[ \max_{1 \le t \le N} \sum_{i=1}^t (r_i - \bar{r}) - \min_{1 \le t \le N} \sum_{i=1}^t (r_i - \bar{r}) \right] \approx c \cdot N^H$$

Taking logarithms: $\log(R/S)_N = H \log(N) + \log(c)$, where $H \in (0, 1)$ is the Hurst Exponent.

| Hurst Value ($H$) | Market Regime | Strategy Behavior |
| :--- | :--- | :--- |
| **$H > 0.55$** | **Persistent / Trending** | Activates Kalman trend-following, SuperSmoother structural breaks, and Multi-EMA expansions. |
| **$0.45 \le H \le 0.55$** | **Random Walk / Brownian** | System abstains from trade entries or tightens stop guards. |
| **$H < 0.45$** | **Anti-Persistent / Mean-Reverting** | Activates Bollinger envelope bounces, bounded range scalpers, and contrarian stochastic setups. |

---

### 3. John Ehlers' 2-Pole SuperSmoother Filter

Traditional moving averages introduce severe group delay (lag). John F. Ehlers' SuperSmoother filter applies a 2-pole Butterworth low-pass digital filter configured to preserve trend components while eliminating aliased market noise:

$$\omega_0 = \frac{\sqrt{2} \pi}{\text{Period}}, \quad \gamma = \exp(-\omega_0), \quad \beta = 2 \gamma \cos(\omega_0), \quad \alpha = -\gamma^2$$
$$c_1 = 1 - \beta - \alpha, \quad c_2 = \frac{c_1}{2}$$

Difference equation:
$$\text{SS}_t = c_2 \cdot (p_t + p_{t-1}) + \beta \cdot \text{SS}_{t-1} + \alpha \cdot \text{SS}_{t-2}$$

The resulting signal produces zero overshoot and negligible group delay, allowing clean detection of structural market peaks and valleys.

---

### 4. Kaufman's Adaptive MA (KAMA) & Farid Helalat S/R Engine

Implemented in over 25 bots in this suite, this architecture combines Kaufman's Adaptive Moving Average with a 7-MA structural support/resistance matrix:

#### Efficiency Ratio (ER):
$$\text{Change} = |p_t - p_{t-n}|, \quad \text{Volatility} = \sum_{i=0}^{n-1} |p_{t-i} - p_{t-i-1}|, \quad \text{ER}_t = \frac{\text{Change}}{\text{Volatility}}$$
$$\text{SC}_t = \left[ \text{ER}_t \cdot \left(\frac{2}{2 + 1} - \frac{2}{30 + 1}\right) + \frac{2}{30 + 1} \right]^2$$
$$\text{KAMA}_t = \text{KAMA}_{t-1} + \text{SC}_t \cdot (p_t - \text{KAMA}_{t-1})$$

#### The 7-Moving-Average Envelope Matrix:
- **$\text{MA}_1$:** Smoothed MA (SMMA) 13 on Close (Micro-momentum)
- **$\text{MA}_2$:** Exponential MA (EMA) 18 on Close (Short-term guide)
- **$\text{MA}_3$:** Exponential MA (EMA) 50 on Close (Intermediate trend axis)
- **$\text{MA}_4$:** Linear Weighted MA (LWMA) 500 on Low (Structural baseline)
- **$\text{MA}_5$:** Exponential MA (EMA) 1600 on Low (Macro floor boundary)
- **$\text{MA}_6$:** Exponential MA (EMA) 1600 on High (Macro ceiling boundary)
- **$\text{MA}_7$:** Exponential MA (EMA) 1600 on Close (Equilibrium baseline)

#### Multi-MA Touch & Continuation Rules:
```
Bullish Hierarchy:
  Bullish 1: MA3 > MA4
  Bullish 2: (MA1 > MA3) AND (MA2 > MA3)
  Bullish 3: MA3 > MA5

Bearish Hierarchy:
  Bearish 1: MA3 < MA4
  Bearish 2: (MA1 < MA3) AND (MA2 < MA3)
  Bearish 3: MA3 < MA6

Core Execution Rules:
  Rule 1 (Bullish Expansion):  NOT in_range AND NOT between AND Bullish 1 AND Bullish 2 AND Price touches MA3  --> BUY
  Rule 2 (Intermediate Pull):  NOT in_range AND NOT between AND Bullish 1 AND Price touches MA4                 --> BUY
  Rule 3 (Deep Macro Dip):     NOT in_range AND NOT between AND Bullish 3 AND Price touches MA6                 --> BUY
  Rule 4 (Bearish Expansion):  NOT in_range AND NOT between AND Bearish 1 AND Bearish 2 AND Price touches MA3  --> SELL
  Rule 5 (Intermediate Rally): NOT in_range AND NOT between AND Bearish 1 AND Price touches MA4                 --> SELL
  Rule 6 (Deep Macro Rally):   NOT in_range AND NOT between AND Bearish 3 AND Price touches MA5                 --> SELL
  Rule 7 (Channel Long):       NOT in_range AND (MA4 < Price < MA7) AND Bullish 2 AND Price touches MA3         --> BUY
  Rule 8 (Channel Short):      NOT in_range AND (MA4 < Price < MA7) AND Bearish 2 AND Price touches MA3         --> SELL
```

---

### 5. Heiken Ashi Trend Synthesis & Multi-Timeframe Decomposition

Eliminating intraday noise by synthetically smoothing candlestick open, high, low, and close values:

$$\text{HA\_Close}_t = \frac{\text{Open}_t + \text{High}_t + \text{Low}_t + \text{Close}_t}{4}$$
$$\text{HA\_Open}_t = \frac{\text{HA\_Open}_{t-1} + \text{HA\_Close}_{t-1}}{2}$$
$$\text{HA\_High}_t = \max(\text{High}_t, \text{HA\_Open}_t, \text{HA\_Close}_t)$$
$$\text{HA\_Low}_t = \min(\text{Low}_t, \text{HA\_Open}_t, \text{HA\_Close}_t)$$

In the Multi-Timeframe engines (`MultiTF_HeikenAshi_1H_EMA_15M`), the 1-Hour synthetic trend establishes the macro permission bias, while the 15-Minute or 5-Minute Heiken Ashi histogram inflection triggers micro-execution.

---

### 6. Parabolic SAR & Non-Linear Trailing Mechanisms

Dynamic acceleration curves adjusting trailing stops tick-by-tick:

$$\text{SAR}_{t+1} = \text{SAR}_t + \alpha \cdot (\text{EP} - \text{SAR}_t)$$

Where $\text{EP}$ is the Extreme Price reached in the trade, and $\alpha$ accelerates dynamically:
$$\alpha = \min(\alpha_{\max}, \alpha_{\text{prev}} + \Delta \alpha)$$

Coupled with Stochastic Oscillators ($%K$, $%D$) and EMA confirmation filters to prevent late entries during exhausted trends.

---

## System Architecture & Lifecycle

```mermaid
flowchart TB
    subgraph Data_Layer [Market Ingestion Layer]
        MT5[MetaTrader 5 Terminal] -->|Ticks & OHLCV Bars| BOOT[mt5_bootstrap.py]
        BOOT -->|Synced Datafeed| ORCH[autotrade.py Orchestrator]
    end

    subgraph Signal_Engine [Signal & Math Processing Layer]
        ORCH -->|Spawns Subprocess| CHART[justchart.py Analysis Engine]
        CHART --> KALMAN[Adaptive Kalman Filter Engine]
        CHART --> HURST[Hurst Regime Classifier]
        CHART --> EHLERS[Ehlers SuperSmoother Filter]
        CHART --> KAMA_SR[Farid Helalat 7-MA Matrix]
        CHART --> HA[Heiken Ashi Decomposition]
        
        KALMAN --> EVAL{Signal Evaluation}
        HURST --> EVAL
        EHLERS --> EVAL
        KAMA_SR --> EVAL
        HA --> EVAL
        EVAL -->|Writes State| SJSON[symbol_signal.json]
    end

    subgraph Risk_Guardrails [Risk & Execution Guardrails]
        ORCH -->|Reads| SJSON
        SJSON --> SPREAD{Spread <= MaxSpread?}
        SPREAD -- No --> SKIP[Abort Cycle]
        SPREAD -- Yes --> DAILY{Daily Loss Guard Ok?}
        DAILY -- No --> HALT[Halt Daily Trading]
        DAILY -- Yes --> RANGE{Is Market in Range?}
        RANGE -- Yes --> HOLD[Hold Position / No New Trades]
        RANGE -- No --> ROUTE[Send Order to MT5]
    end

    subgraph Execution_Management [Position & Freerisk Lifecycle]
        ROUTE --> POS[Active Position]
        POS --> TPHIT{TP Reached?}
        TPHIT -- Yes --> FREERISK[Freerisk Partial Close e.g. 0.05 Lots]
        FREERISK --> TRAIL[Dynamic ATR Ratchet Trailing SL]
        TPHIT -- No --> SLHIT{SL Hit / Opposite Signal?}
        SLHIT -- Yes --> EXIT[Market Exit / Reverse]
    end
```

---

## Catalog of the 63 Algorithmic Systems

### Cluster A: Kalman Filtering, State-Space & Fractal Bots
| Directory | Target Asset / Timeframe | Strategy Description |
| :--- | :--- | :--- |
| `Adaptive_Kalman_Filter_MA_ATR_XAUUSD` | XAUUSD / M1-M15 | State-space velocity estimator with dynamic ATR measurement noise scaling. |
| `Dual_Kalman_Filter_Trend_XAUUSD` | XAUUSD / M5-H1 | Dual fast/slow Kalman state estimates identifying trend divergence. |
| `Hurst_Kalman_MultiMA_Hybrid_XAUUSD` | XAUUSD / Multi-TF | Hurst exponent regime switch gating Kalman velocity signals. |
| `Kalman_Filter_Bounded_Range_Trader` | Multi-Asset | Kalman mean estimator executing boundary mean-reversion trades. |
| `Kalman_Hurst_Regime_MultiTF_Trader` | Multi-Asset / Multi-TF | Full multi-timeframe fractal regime decoder with Kalman trend filtering. |
| `MultiTF_Kalman_Filter_StateEngine` | Multi-Asset / H1-M15 | Decoupled background state-engine calculating multi-scale Kalman slopes. |

### Cluster B: John Ehlers Digital Signal Processing
| Directory | Target Asset / Timeframe | Strategy Description |
| :--- | :--- | :--- |
| `Ehlers_SuperSmoother_MarketStructure` | Multi-Asset / M15-H1 | 2-pole Butterworth low-pass digital filter isolating structural swing pivots. |

### Cluster C: Robust KAMA Multi-Zone Swing Framework
*Implements the 7-MA envelope matrix, KAMA dynamic efficiency ratios, and touch-trigger rules:*
| Directory | Asset Focus | Key Specialized Feature |
| :--- | :--- | :--- |
| `EURUSD_Robust_KAMA_Swing_Bot` | EURUSD | Standard KAMA + 7-MA S/R execution engine. |
| `EURUSD_Robust_KAMA_Swing_Engine` | EURUSD | Core modularized signal generation state machine. |
| `GBPUSD_Robust_KAMA_Swing_Bot` | GBPUSD | High-volatility FX cable calibration. |
| `GBPUSD_Robust_KAMA_Swing_Freerisk` | GBPUSD | Freerisk partial exit + ATR-trailing runner. |
| `EURJPY_Robust_KAMA_Swing_Bot` | EURJPY | Cross-currency momentum and bounce configuration. |
| `US30_Robust_KAMA_Swing_Bot` | US30 (DJIA) | Index futures point-spread and slippage tuning. |
| `XAUUSD_Robust_KAMA_Swing_Baseline` | XAUUSD | Standard Gold parameters with MA4-MA7 channel rules. |
| `XAUUSD_Robust_KAMA_Swing_Branch` | XAUUSD | Experimental branch with tightened range thresholds. |
| `MultiChart_Robust_KAMA_Swing_Engine` | Multi-Asset | Concurrent multi-symbol daemon processing parallel charts. |
| `Robust_KAMA_Swing_Bollinger_Filter` | Multi-Asset | Bollinger Band volatility squeeze filter integration. |
| `Robust_KAMA_Swing_Dynamic_Trailing_1H` | Multi-Asset / H1 | 1-Hour dynamic trailing stop ratcheted to ATR pivots. |
| `Robust_KAMA_Swing_Dynamic_Trailing_v2` | Multi-Asset | Enhanced trailing logic preventing premature profit giveback. |
| `Robust_KAMA_Swing_RSI_1M` | Scalping / M1 | 1-Minute micro-swing execution filtered by Wilder RSI. |
| `Robust_KAMA_Swing_RSI_15M` | Intraday / M15 | 15-Minute intermediate swing execution. |
| `Robust_KAMA_Swing_RSI_1H` | Swing / H1 | Hourly macro swing system with Wilder RSI momentum. |
| `Robust_KAMA_Swing_RSI_4H` | Position / H4 | 4-Hour institutional trend-following swing model. |
| `Robust_KAMA_Swing_Triple_Filter` | Multi-Asset | Triple confirmation: KAMA, 7-MA S/R, and RSI exhaustion. |
| `Robust_Swing_SR_Zones_v1` | Multi-Asset | Static support/resistance zone mapping. |
| `Robust_Swing_SR_Zones_v2` | Multi-Asset | Dynamic historical pivot density clustering. |
| `Robust_Swing_MultiZone_v3` | Multi-Asset | Multi-zone confluence engine with hierarchical weighting. |

### Cluster D: Multi-EMA Ribbon & Structural Trend Following
| Directory | Target Strategy | Description |
| :--- | :--- | :--- |
| `Multi_EMA_Ribbon_TrendFollower` | Trend Continuation | Multiple exponential moving average ribbon expansion trader. |
| `Multi_EMA_Ribbon_TrendFollower_v2` | Trend Expansion | Enhanced ribbon slope angle and spread expansion detection. |
| `Multi_EMA_Bounded_Range_Trader` | Mean-Reversion | Range-bound oscillations between ribbon boundaries. |
| `ADX_RSI_TrendStrength_Filter` | Trend Filter | Directional Movement Index (ADX) gating RSI momentum entries. |
| `Bollinger_Bands_MA_Breakout_System` | Volatility Breakout | Band squeeze expansion with moving average directional bias. |
| `Bollinger_Bands_MultiMA_Mean_Reversion` | Mean Reversion | Statistical envelope mean-reversion to central moving average. |

### Cluster E: Heiken Ashi Momentum & Stochastic Suites
| Directory | Horizon / Timeframe | Description |
| :--- | :--- | :--- |
| `Pure_HeikenAshi_Momentum_Backtester` | Offline Research | Pure synthetic candlestick momentum backtesting engine. |
| `HeikenAshi_DualEMA_Trend` | Intraday / M5-M15 | Heiken Ashi bar coloring confirmed by dual EMA crossovers. |
| `HeikenAshi_EMA_Crossover_v2` | Intraday / M15 | Refined crossover system with volatility-based stop placement. |
| `HeikenAshi_1M_EMA12_24_Trend` | Scalping / M1 | Ultra-fast 12/24 EMA ribbon with Heiken Ashi direction. |
| `HeikenAshi_Stochastic_Oscillator` | Intraday / M5 | Heiken Ashi trend filtered by Stochastic oversold/overbought crosses. |
| `HeikenAshi_MovingAverage_Oscillator` | Multi-Asset | MACD / Heiken Ashi hybrid oscillator momentum detector. |
| `HeikenAshi_ParabolicSAR_Reversal` | Swing Reversal | Parabolic SAR stop inflection on Heiken Ashi color changes. |
| `HeikenAshi_Histogram_Momentum_1M` | Scalping / M1 | 1-Minute single-bar momentum histogram breakout bot. |
| `HeikenAshi_Histogram_Momentum_5M` | Scalping / M5 | 5-Minute histogram momentum continuation bot. |
| `HeikenAshi_Histogram_Fixed_SLTP` | Intraday | Fixed risk-to-reward histogram execution model. |
| `EURUSD_HeikenAshi_EMA_Trend` | EURUSD / M15 | Dedicated Euro trend follower using smoothed HA bars. |
| `EURUSD_HeikenAshi_Histogram_SingleBar` | EURUSD / M5 | Single-bar impulse strategy on Euro dollar. |
| `EURUSD_HeikenAshi_Stochastic_Momentum` | EURUSD / M5 | Multi-oscillator momentum entry on EURUSD. |
| `MultiTF_HeikenAshi_1H_EMA_15M` | Multi-TF (H1 + M15) | 1-Hour macro bias gating 15-minute Heiken Ashi execution. |

### Cluster F: Parabolic SAR & Mean-Reversion Frameworks
| Directory | Horizon | Strategy Description |
| :--- | :--- | :--- |
| `Parabolic_SAR_Dynamic_Trailing` | Intraday / Swing | Acceleration-factor ratcheting trailing engine for active positions. |
| `ParabolicSAR_EMA_Confirmation` | Intraday / M15 | SAR reversals gated by EMA slope to avoid counter-trend chops. |
| `ParabolicSAR_Stochastic_1M` | Scalping / M1 | Micro-timeframe scalper combining SAR flips and Stochastic bounds. |
| `ParabolicSAR_Stochastic_5M` | Scalping / M5 | 5-Minute timeframe momentum and exhaustion model. |
| `EURUSD_ParabolicSAR_Stochastic_5M` | EURUSD / M5 | Asset-tailored SAR & Stochastic model for EURUSD. |
| `Inverse_ParabolicSAR_Stochastic_Contrarian` | Mean-Reversion | Contrarian mean-reversion fader trading against exhausted SAR trends. |

### Cluster G: Production Engines, Backtesting & Research Harnesses
| Directory | Type | Purpose |
| :--- | :--- | :--- |
| `Robust_Swing_Production_Live` | Live Production | Hardened live orchestrator with logging, safety checks, and auto-restart. |
| `Robust_Swing_Live_DailyGuard` | Live Production | Production bot integrated with hard daily loss limit circuit breakers. |
| `Robust_Swing_Execution_v2` | Live Execution | Second-generation execution routing with order slippage tracking. |
| `Robust_Swing_Aggressive_Variant` | Experimental | High-frequency variation with relaxed touch tolerance for signals. |
| `Robust_Swing_CustomThresholds` | Tuning Harness | Parametric threshold explorer for MA distance and RSI limits. |
| `Robust_Swing_Dynamic_TP_Trailing` | Trade Management | Dedicated position manager handling dynamic multi-stage take profits. |
| `Robust_Swing_Experimental_Harness` | Sandbox | Sandboxed testing environment for novel indicator combinations. |
| `Robust_Swing_Historical_Backtester` | Backtester | Historical tick/bar backtester calculating Sharpe, Drawdown, and Win Rate. |
| `Robust_Swing_Offline_Backtesting_Suite` | Backtester | Comprehensive offline backtesting engine without requiring active MT5 link. |
| `MQL5_Robust_Swing_Source_Indicators` | Native Code | Native MQL5 indicator scripts (`.mq5`, `.ex5`) compiled for terminal rendering. |

---

## Execution Guardrails & Risk Management

Every production bot in this portfolio implements rigorous institutional safety measures:

1. **Spread Protection (`MAX_SPREAD_POINTS`):**
   Prior to placing or modifying any order, the live spread is checked:
   $$\text{Spread} = \frac{\text{Ask} - \text{Bid}}{\text{Point}} \le \text{MAX\_SPREAD\_POINTS}$$
   If liquidity thins or spreads widen (e.g., during news events or rollover), execution is aborted.

2. **Deviation / Slippage Bounds (`DEVIATION_POINTS`):**
   Orders are dispatched with strict maximum price deviations, rejecting fills that suffer from broker slippage.

3. **Range Identification & Hold Logic:**
   When the market enters low-volatility chop or is pinned between close moving average bands (`is_range == True` or `between_mas == True`), no new orders are initiated, and open positions are held rather than whipsawed.

4. **Freerisk Mode with ATR Trailing:**
   - On reaching Take Profit target 1, the bot closes a predefined partial lot (e.g., $0.05$ lots).
   - The remaining position has its Stop Loss moved to breakeven or trailed at $1.0 \times \text{ATR}$ distance, securing profit while leaving runner exposure for extended trends.

5. **Daily Loss Guards:**
   Monitors accumulated closed PnL + open floating drawdown. If daily loss exceeds the defined threshold, all positions are flattened and trading is locked until the next daily session.

---

## Repository Structure

```
1- Indicators & Mathematical Bots/
│
├── .gitignore                                  # Git exclusion rules
├── .env.example                                # Master environment template
├── requirements.txt                            # Python dependencies
├── README.md                                   # Master repository documentation
├── MULTI_MA_TOUCH_RULES.txt                    # Formal Farid Helalat 7-MA touch rules
├── STRATEGY_DEVELOPMENT_NOTES.txt              # Engineering design notes & orchestrator code
│
├── Adaptive_Kalman_Filter_MA_ATR_XAUUSD/       # Kalman filter + ATR volatility adaptation
├── Ehlers_SuperSmoother_MarketStructure/       # Ehlers 2-pole Butterworth low-pass filter
├── Hurst_Kalman_MultiMA_Hybrid_XAUUSD/         # Hurst exponent fractal regime switcher
├── MultiChart_Robust_KAMA_Swing_Engine/        # Concurrent multi-symbol KAMA swing daemon
├── Robust_Swing_Production_Live/               # Hardened production trading orchestrator
├── Robust_Swing_Live_DailyGuard/               # Circuit breaker daily loss protection engine
├── Robust_Swing_Historical_Backtester/         # Quantitative backtesting engine
├── MQL5_Robust_Swing_Source_Indicators/        # Native MQL5 indicators and chart scripts
└── ... (63 specialized strategy directories)
```

Each strategy directory contains:
- `autotrade.py` / `main.py` — The execution orchestrator managing MT5 order routing and position state.
- `justchart.py` / `strategy.py` — The mathematical signal calculation engine.
- `mt5_bootstrap.py` — Terminal connection handler and automated credential loader.
- `strategy_explanation.txt` — Plaintext technical breakdown of the strategy rules and math.
- `README.md` — Strategy-specific documentation and parameter guides.

---

## Getting Started & Configuration

### Prerequisites
- Python 3.10+ (64-bit)
- MetaTrader 5 Desktop Terminal installed
- Live or Demo Trading Account from a regulated broker

### 1. Installation
Clone the repository and install the dependencies:
```bash
git clone https://github.com/pooryaa77/Indicator-Based-Trading-Bots.git
cd Indicator-Based-Trading-Bots

python -m venv venv
# On Windows:
venv\Scripts\activate

pip install -r requirements.txt
```

### 2. Environment Configuration
Copy `.env.example` to `.env` in the root (or into the specific strategy folder you wish to run):
```bash
copy .env.example .env
```

Configure your credentials:
```ini
MT5_PATH=C:\Program Files\MetaTrader 5\terminal64.exe
MT5_LOGIN=12345678
MT5_PASSWORD=your_secure_password
MT5_SERVER=YourBroker-Demo
SYMBOL=XAUUSD
MAGIC_NUMBER=100101
LOT_SIZE=0.01
RISK_PERCENT=1.0
```

### 3. Running a Strategy
To launch any bot (for example, the Adaptive Kalman Filter on Gold):
```bash
cd Adaptive_Kalman_Filter_MA_ATR_XAUUSD
python autotrade.py
```

To run an offline backtest:
```bash
cd Robust_Swing_Historical_Backtester
python backtest.py
```

---

## Disclaimer

This repository is for educational, research, and quantitative engineering purposes only. Algorithmic trading and leveraged financial markets (CFDs, Forex, Commodities, Indices) carry substantial risk of loss. Past performance, backtest simulations, and mathematical models do not guarantee future returns. Always validate strategies extensively on demo accounts before considering deployment with capital.
