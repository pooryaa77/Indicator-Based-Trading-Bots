#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
justchart.py — Strategy Signal Generator (NEW STRATEGY, NO ADX)

Outputs (BASE_DIR):
  - {SYMBOL}_signal.json
  - (Charts are disabled by default in this version)

Architecture:
  Logic 1 (Strategy, on TF_STRATEGY):
    - Combines "SuperSmoother MA Oscillator" and "Market Structure Oscillator [LuxAlgo]".
    - BUY: SuperSmoother gives BUY signal AND Market Structure 'cycle_fast' > 50.
    - SELL: SuperSmoother gives SELL signal AND Market Structure 'cycle_fast' < 50.

  Logic 2 (Range Filter, on TF_RANGE_FILTER):
    - *** ADX FILTER IS DISABLED IN THIS VERSION ***

Stop/Exit methods (KEPT from old setup, passed to orchestrator):
  - ATR_STATIC         : fixed SL at entry = last_close ± ATR*MULT
  - ATR_TRAILING       : same initial SL, orchestrator trails via ATR each loop
  - RSI_EXIT           : orchestrator closes on RSI threshold hit (no trailing)
  - HYBRID_ATR_RSI     : orchestrator trails ATR AND also closes on RSI thresholds
"""

import os, json, warnings, numpy as np, pandas as pd
from datetime import datetime, timezone
import MetaTrader5 as mt5
import sys

# --- NEW: Imports from your new setup ---
from dataclasses import dataclass, field
from typing import Optional, List

# ---- plotting (headless) ----
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

# =========================
# User Config (HEAD)
# =========================
SYMBOL = "XAUUSD"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_SIGNAL_JSON = os.path.join(BASE_DIR, f"{SYMBOL}_signal.json")

# ---- Timeframes ----
TF_STRATEGY = "1m" # Main TF for the new combined strategy
# --- ADX Filter Disabled ---
# TF_RANGE_FILTER = "5m"

# ---- NEW: Logic 1 (SuperSmoother MA Oscillator) params ----
SSMO_SMOOTHING_LEN = 5
SSMO_FAST_LEN = 20
SSMO_SLOW_LEN = 37
SSMO_ATR_LEN = 20
SSMO_SENSITIVITY = 0.03
SSMO_USE_STRONG = True # Use strong_bullish/bearish_signal?

# ---- NEW: Logic 1 (Market Structure Oscillator) params ----
MSO_WEIGHT_K1 = 1.0
MSO_WEIGHT_K2 = 3.0
MSO_WEIGHT_K3 = 2.0
MSO_NORM_SMOOTH = 4
MSO_CYC_SMOOTH = 7

# ---- KEPT: SL/Exit method ----
#   "ATR_STATIC" | "ATR_TRAILING" | "RSI_EXIT" | "HYBRID_ATR_RSI"
SL_METHOD = "ATR_STATIC"

# KEPT: ATR base (for initial SL and/or trailing)
# This ATR is calculated on TF_STRATEGY
ATR_PERIOD = 14
ATR_MULTIPLIER = 1.2

# --- KEPT: Manual RR TP config for ATR_STATIC ---
MANUAL_RR = True # <— set this to True to enable manual RR TP
RR = 1 # <— changeable: e.g., 1.4 means TP distance = 1.4 * SL distance

# KEPT: RSI exit config (used by RSI_EXIT and HYBRID_ATR_RSI; read by orchestrator)
RSI_EXIT_TF = "1m"
RSI_PERIOD = 14
RSI_OVERBOUGHT = 75.0
RSI_OVERSOLD = 25.0

# KEPT: Trailing hints to orchestrator (only used when ATR trailing is active)
TRAIL_TF = TF_STRATEGY # Trails on the strategy's TF
TRAIL_ATR_PERIOD = ATR_PERIOD
TRAIL_ATR_MULTIPLIER = ATR_MULTIPLIER
TRAIL_ONLY_TIGHTEN = True

# ---- Charts ----
SAVE_CHARTS = False # Disabled by default
CHART_BARS = 200
IMAGE_DPI = 170
LINEWIDTH_PRC = 1.2

# =====================================================================
# NEW: Generic Helpers (from new setup)
# =====================================================================

def ema(series: pd.Series, length: int) -> pd.Series:
    """TradingView-style EMA."""
    return series.ewm(span=length, adjust=False).mean()


def atr(df: pd.DataFrame, length: int) -> pd.Series:
    """
    Welles Wilder ATR (similar to Pine's ta.atr).
    Requires columns: high, low, close.
    """
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    close = df["close"].astype(float)

    prev_close = close.shift(1)
    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

    # Wilder's RMA: alpha = 1.0 / length
    atr_series = tr.ewm(alpha=1.0 / length, adjust=False).mean()
    return atr_series.rename(f"atr_{length}")


def crossover(a: pd.Series, b: pd.Series) -> pd.Series:
    """True where a crosses over b."""
    return (a > b) & (a.shift(1) <= b.shift(1))


def crossunder(a: pd.Series, b: pd.Series) -> pd.Series:
    """True where a crosses under b."""
    return (a < b) & (a.shift(1) >= b.shift(1))


# =====================================================================
# NEW: 1) SuperSmoother MA Oscillator (from new setup)
# =====================================================================

def supersmoother(series: pd.Series, length: int) -> pd.Series:
    """
    SuperSmoother filter, port of your Pine supersmoother().
    """
    if length <= 0:
        raise ValueError("length must be > 0")

    a1 = np.exp(-1.414 * np.pi / length)
    b1 = 2.0 * a1 * np.cos(1.414 * np.pi / length)
    c2 = b1
    c3 = -a1 * a1
    c1 = 1 - c2 - c3

    values = series.to_numpy(dtype=float)
    out = np.zeros_like(values, dtype=float)

    if len(values) > 0:
        out[0] = values[0]
    if len(values) > 1:
        out[1] = values[1]

    for i in range(2, len(values)):
        src = values[i]
        src_prev = values[i - 1]
        out_prev = out[i - 1]
        out_prev2 = out[i - 2]
        out[i] = c1 * (src + src_prev) / 2.0 + c2 * out_prev + c3 * out_prev2

    return pd.Series(out, index=series.index, name=f"supersmoother_{length}")


def supersmoother_ma_oscillator(
    df: pd.DataFrame,
    smoothing_length: int = 5,
    fast_length: int = 20,
    slow_length: int = 50,
    atr_length: int = 20,
    signal_sensitivity: float = 0.03,
    src_col: str = "close",
) -> pd.DataFrame:
    """
    Port of "SuperSmoother MA Oscillator" Pine indicator.

    Returns df with:
        smoothed_price, fast_ma, slow_ma,
        oscillator, oscillator_normalized,
        signal_line,
        bullish_signal, bearish_signal,
        strong_bullish_signal, strong_bearish_signal
    """
    if src_col not in df.columns:
        raise KeyError(f"Source column '{src_col}' not found in DataFrame")

    out = df.copy()
    src = out[src_col].astype(float)

    # SuperSmoother on price
    smoothed_price = supersmoother(src, smoothing_length)
    out["smoothed_price"] = smoothed_price

    # EMAs of smoothed price
    fast_ma = ema(smoothed_price, fast_length)
    slow_ma = ema(smoothed_price, slow_length)
    out["fast_ma"] = fast_ma
    out["slow_ma"] = slow_ma

    # Oscillator
    oscillator = fast_ma - slow_ma
    out["oscillator"] = oscillator

    # Normalized oscillator (not used in signals, but useful)
    atr_val = atr(out, atr_length)
    oscillator_normalized = oscillator / atr_val * 100.0
    out["oscillator_normalized"] = oscillator_normalized

    # Signal line (EMA of oscillator)
    signal_line = ema(oscillator, 25)
    out["signal_line"] = signal_line

    # ATR-based threshold for meaningful cross
    min_signal_threshold = atr_val * signal_sensitivity

    # Basic crossover signals
    bullish_signal = crossover(oscillator, signal_line) & (
        (oscillator - signal_line).abs() > min_signal_threshold
    )
    bearish_signal = crossunder(oscillator, signal_line) & (
        (oscillator - signal_line).abs() > min_signal_threshold
    )

    out["bullish_signal"] = bullish_signal
    out["bearish_signal"] = bearish_signal

    # Momentum confirmation
    oscillator_momentum = oscillator - oscillator.shift(1)
    out["oscillator_momentum"] = oscillator_momentum

    strong_bullish_signal = bullish_signal & (oscillator_momentum > 0)
    strong_bearish_signal = bearish_signal & (oscillator_momentum < 0)

    out["strong_bullish_signal"] = strong_bullish_signal
    out["strong_bearish_signal"] = strong_bearish_signal

    return out


# =====================================================================
# NEW: 2) Market Structure Oscillator [LuxAlgo] (from new setup)
# =====================================================================

@dataclass
class Swings:
    last_price: float = np.nan
    mid_price: float = np.nan
    prev_price: float = np.nan

    last_index: Optional[int] = None
    mid_index: Optional[int] = None
    prev_index: Optional[int] = None

    is_crossed: bool = False

    def update_pattern(self, price: float, index: int) -> None:
        self.is_crossed = False
        self.prev_price, self.mid_price, self.last_price = (
            self.mid_price,
            self.last_price,
            price,
        )
        self.prev_index, self.mid_index, self.last_index = (
            self.mid_index,
            self.last_index,
            index,
        )

    def query_patterns(self, is_swing_high: bool) -> bool:
        if np.isnan(self.prev_price) or np.isnan(self.mid_price) or np.isnan(self.last_price):
            return False
        if is_swing_high:
            # prevPrice < midPrice and midPrice >= lastPrice
            return self.prev_price < self.mid_price and self.mid_price >= self.last_price
        else:
            # prevPrice > midPrice and midPrice <= lastPrice
            return self.prev_price > self.mid_price and self.mid_price <= self.last_price


@dataclass
class NormalizeState:
    os: int = 0 # -1, 0, 1
    max_val: Optional[float] = None
    min_val: Optional[float] = None
    buffer: List[float] = field(default_factory=list)


@dataclass
class MarketStructLevelState:
    prev_c_swing_high: bool = False
    prev_c_swing_low: bool = False


def normalize_step(close_val: float,
                   buy: bool,
                   sell: bool,
                   smooth: int,
                   state: NormalizeState) -> float:
    """
    Port of normalize(buy, sell, smooth) for a single step.
    Returns oscillator value between 0..100.
    """
    os_prev = state.os
    if buy:
        state.os = 1
    elif sell:
        state.os = -1
    else:
        state.os = os_prev

    os_new = state.os

    if state.max_val is None:
        state.max_val = close_val
    if state.min_val is None:
        state.min_val = close_val

    # max
    if os_new > os_prev:
        state.max_val = close_val
    elif os_new < os_prev:
        pass
    else:
        state.max_val = max(state.max_val, close_val)

    # min
    if os_new < os_prev:
        state.min_val = close_val
    elif os_new > os_prev:
        pass
    else:
        state.min_val = min(state.min_val, close_val)

    if state.max_val == state.min_val:
        r = 0.5
    else:
        r = (close_val - state.min_val) / (state.max_val - state.min_val)

    state.buffer.append(r)
    if len(state.buffer) > smooth:
        state.buffer.pop(0)

    sma = sum(state.buffer) / len(state.buffer)
    return sma * 100.0


def short_market_structure_step(
    i: int,
    highs: pd.Series,
    lows: pd.Series,
    closes: pd.Series,
    st_high: Swings,
    st_low: Swings,
    norm_state: NormalizeState,
    norm_smooth: int,
) -> float:
    """
    Port of shortMarketStructure() for bar index i.
    """
    bull = False
    bear = False

    if i >= 2:
        h = float(highs.iloc[i])
        h1 = float(highs.iloc[i - 1])
        h2 = float(highs.iloc[i - 2])

        # queryPatterns(high, high[1], high[2], true)
        if h2 < h1 and h1 >= h:
            st_high.update_pattern(h1, i - 1)
            st_high.is_crossed = False

        c = float(closes.iloc[i])

        if not np.isnan(st_high.last_price) and c > st_high.last_price and not st_high.is_crossed:
            st_high.is_crossed = True
            bull = True

        l = float(lows.iloc[i])
        l1 = float(lows.iloc[i - 1])
        l2 = float(lows.iloc[i - 2])

        # queryPatterns(low, low[1], low[2], false)
        if l2 > l1 and l1 <= l:
            st_low.is_crossed = False
            st_low.update_pattern(l1, i - 1)

        if not np.isnan(st_low.last_price) and c < st_low.last_price and not st_low.is_crossed:
            st_low.is_crossed = True
            bear = True

    c_now = float(closes.iloc[i])
    return normalize_step(c_now, bull, bear, norm_smooth, norm_state)


def market_structure_step(
    i: int,
    closes: pd.Series,
    high_swing_high: Swings,
    high_swing_low: Swings,
    low_swing_high: Swings,
    low_swing_low: Swings,
    level_state: MarketStructLevelState,
    norm_state: NormalizeState,
    norm_smooth: int,
) -> float:
    """
    Port of marketStructure(hSwingHigh, hSwingLow, lSwingHigh, lSwingLow).
    """
    bull = False
    bear = False

    c_swing_high = low_swing_high.query_patterns(is_swing_high=True)
    if c_swing_high and not level_state.prev_c_swing_high:
        if not np.isnan(low_swing_high.mid_price):
            high_swing_high.update_pattern(low_swing_high.mid_price, low_swing_high.mid_index)
            high_swing_high.is_crossed = False

    c_now = float(closes.iloc[i])

    if (not np.isnan(high_swing_high.last_price) and
            c_now > high_swing_high.last_price and
            not high_swing_high.is_crossed):
        high_swing_high.is_crossed = True
        bull = True

    c_swing_low = low_swing_low.query_patterns(is_swing_high=False)
    if c_swing_low and not level_state.prev_c_swing_low:
        if not np.isnan(low_swing_low.mid_price):
            high_swing_low.update_pattern(low_swing_low.mid_price, low_swing_low.mid_index)
            high_swing_low.is_crossed = False

    if (not np.isnan(high_swing_low.last_price) and
            c_now < high_swing_low.last_price and
            not high_swing_low.is_crossed):
        high_swing_low.is_crossed = True
        bear = True

    level_state.prev_c_swing_high = c_swing_high
    level_state.prev_c_swing_low = c_swing_low

    return normalize_step(c_now, bull, bear, norm_smooth, norm_state)


def market_structure_oscillator_lux(
    df: pd.DataFrame,
    ms_weight_k1: float = 1.0,
    ms_weight_k2: float = 3.0,
    ms_weight_k3: float = 2.0,
    norm_smooth: int = 4,
    cyc_smooth: int = 7,
) -> pd.DataFrame:
    """
    Python port of "Market Structure Oscillator [LuxAlgo]" core logic.

    Returns df with:
        st_osc, it_osc, lt_osc,
        ms_osc, ms_cross_up, ms_cross_dn,
        cycle_fast, cyc_cross_up, cyc_cross_dn
    """
    required_cols = {"open", "high", "low", "close"}
    if not required_cols.issubset(df.columns):
        raise ValueError(f"DataFrame must contain columns: {required_cols}")

    highs = df["high"].astype(float)
    lows = df["low"].astype(float)
    closes = df["close"].astype(float)
    n = len(df)

    # States
    st_high = Swings()
    st_low = Swings()
    it_high = Swings()
    it_low = Swings()
    lt_high = Swings()
    lt_low = Swings()

    norm_st = NormalizeState()
    norm_it = NormalizeState()
    norm_lt = NormalizeState()

    it_state = MarketStructLevelState()
    lt_state = MarketStructLevelState()

    st_vals = np.full(n, np.nan, dtype=float)
    it_vals = np.full(n, np.nan, dtype=float)
    lt_vals = np.full(n, np.nan, dtype=float)

    for i in range(n):
        st_val = short_market_structure_step(
            i, highs, lows, closes, st_high, st_low, norm_st, norm_smooth
        )
        st_vals[i] = st_val

        it_val = market_structure_step(
            i, closes, it_high, it_low, st_high, st_low,
            it_state, norm_it, norm_smooth
        )
        it_vals[i] = it_val

        lt_val = market_structure_step(
            i, closes, lt_high, lt_low, it_high, it_low,
            lt_state, norm_lt, norm_smooth
        )
        lt_vals[i] = lt_val

    st_series = pd.Series(st_vals, index=df.index)
    it_series = pd.Series(it_vals, index=df.index)
    lt_series = pd.Series(lt_vals, index=df.index)

    w1, w2, w3 = ms_weight_k1, ms_weight_k2, ms_weight_k3

    denom = (
        w1 * (~st_series.isna()).astype(int) +
        w2 * (~it_series.isna()).astype(int) +
        w3 * (~lt_series.isna()).astype(int)
    ).replace(0, np.nan)

    num = (
        w1 * st_series.fillna(0.0) +
        w2 * it_series.fillna(0.0) +
        w3 * lt_series.fillna(0.0)
    )

    ms_osc = num / denom # 0..100

    s = np.sign(ms_osc - 50.0)
    s_prev = s.shift(1)
    ms_cross_up = (s - s_prev) > 0
    ms_cross_dn = (s - s_prev) < 0

    cycle_signal = ms_osc.ewm(span=cyc_smooth, adjust=False).mean()
    cycle_fast = ms_osc - cycle_signal + 50.0

    s_cyc = np.sign(cycle_fast - 50.0)
    s_cyc_prev = s_cyc.shift(1)
    cyc_cross_up = (s_cyc - s_cyc_prev) > 0
    cyc_cross_dn = (s_cyc - s_cyc_prev) < 0

    out = df.copy()
    out["st_osc"] = st_series
    out["it_osc"] = it_series
    out["lt_osc"] = lt_series
    out["ms_osc"] = ms_osc
    out["ms_cross_up"] = ms_cross_up.fillna(False)
    out["ms_cross_dn"] = ms_cross_dn.fillna(False)
    out["cycle_fast"] = cycle_fast
    out["cyc_cross_up"] = cyc_cross_up.fillna(False)
    out["cyc_cross_dn"] = cyc_cross_dn.fillna(False)

    return out


# =====================================================================
# NEW: 3) Combined Trading Setup (from new setup)
# =====================================================================

def build_combined_signals(
    df: pd.DataFrame,
    # SuperSmoother MA Oscillator params
    smoothing_length: int = 5,
    fast_length: int = 20,
    slow_length: int = 50,
    atr_length: int = 20,
    signal_sensitivity: float = 0.03,
    src_col: str = "close",
    use_strong_signals: bool = True,
    # Market Structure Oscillator params
    ms_weight_k1: float = 1.0,
    ms_weight_k2: float = 3.0,
    ms_weight_k3: float = 2.0,
    norm_smooth: int = 4,
    cyc_smooth: int = 7,
) -> pd.DataFrame:
    """
    Your setup:

    1) First indicator (SuperSmoother MA Oscillator):
       - Has its own buy/sell signals (bullish_signal / bearish_signal or strong_* versions)

    2) Second indicator (Market Structure Oscillator):
       - Use its cycle histogram: cycle_fast
       - cycle_fast > 50  -> bullish histogram
       - cycle_fast < 50  -> bearish histogram

    Final rule:
       - If first indicator SELL  AND second histogram BEARISH -> final SELL
       - If first indicator BUY   AND second histogram BULLISH -> final BUY
    """
    # --- First indicator ---
    ind1 = supersmoother_ma_oscillator(
        df,
        smoothing_length=smoothing_length,
        fast_length=fast_length,
        slow_length=slow_length,
        atr_length=atr_length,
        signal_sensitivity=signal_sensitivity,
        src_col=src_col,
    )

    # --- Second indicator ---
    ind2 = market_structure_oscillator_lux(
        df,
        ms_weight_k1=ms_weight_k1,
        ms_weight_k2=ms_weight_k2,
        ms_weight_k3=ms_weight_k3,
        norm_smooth=norm_smooth,
        cyc_smooth=cyc_smooth,
    )

    out = df.copy()

    # attach some key columns
    out["oscillator"] = ind1["oscillator"]
    out["signal_line"] = ind1["signal_line"]
    out["cycle_fast"] = ind2["cycle_fast"]

    if use_strong_signals:
        first_buy = ind1["strong_bullish_signal"]
        first_sell = ind1["strong_bearish_signal"]
    else:
        first_buy = ind1["bullish_signal"]
        first_sell = ind1["bearish_signal"]

    second_bullish = ind2["cycle_fast"] > 50.0
    second_bearish = ind2["cycle_fast"] < 50.0

    final_buy = first_buy & second_bullish
    final_sell = first_sell & second_bearish
    final_sell = final_sell & ~final_buy # just in case

    out["first_buy"] = first_buy
    out["first_sell"] = first_sell
    out["second_bullish"] = second_bullish
    out["second_bearish"] = second_bearish
    out["final_buy"] = final_buy
    out["final_sell"] = final_sell

    # Position suggestion: +1 long, -1 short, 0 flat
    out["position"] = np.where(final_buy, 1,
                             np.where(final_sell, -1, 0))

    return out


# =================
# KEPT: MT5 Data
# =================
def fetch_mt5_data(symbol: str, interval: str, bars_needed: int) -> pd.DataFrame:
    tf_map = {
        "1m": mt5.TIMEFRAME_M1, "m1": mt5.TIMEFRAME_M1,
        "5m": mt5.TIMEFRAME_M5, "m5": mt5.TIMEFRAME_M5,
        "15m": mt5.TIMEFRAME_M15, "m15": mt5.TIMEFRAME_M15,
        "1h": mt5.TIMEFRAME_H1, "h1": mt5.TIMEFRAME_H1,
        "2h": mt5.TIMEFRAME_H2, "h2": mt5.TIMEFRAME_H2,
        "4h": mt5.TIMEFRAME_H4, "h4": mt5.TIMEFRAME_H4,
        "1d": mt5.TIMEFRAME_D1, "d1": mt5.TIMEFRAME_D1,
    }
    tf_const = tf_map.get(interval)
    if not tf_const:
        raise ValueError(f"Invalid interval: {interval}")
    rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, bars_needed)
    if rates is None or len(rates) == 0:
        raise RuntimeError(f"No data retrieved from MT5 for {symbol} {interval}.")
    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df = df.set_index("time").sort_index()
    df = df.iloc[:-1] # drop forming bar
    df = df.rename(columns=str.lower)
    return df[['open','high','low','close']]

# =================
# KEPT: Helpers
# =================
def calculate_atr(df: pd.DataFrame, period: int = 14) -> float:
    """ This is the simple ATR calculation for SL/TP, kept from your old script """
    if df.empty: return 0.0
    high_low = df['high'] - df['low']
    high_close = (df['high'] - df['close'].shift(1)).abs()
    low_close = (df['low'] - df['close'].shift(1)).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    # Use EWM for ATR, matching your old script
    atr_series = tr.ewm(span=period, adjust=False).mean()
    return float(atr_series.iloc[-1])

# =================
# KEPT: Charts (but unused)
# =================
def _format_time_axis(ax, title: str):
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m-%d\n%H:%M', tz=timezone.utc))
    ax.grid(True, linewidth=0.6, alpha=0.25)
    ax.set_title(title, fontsize=11, pad=8)

# (Other chart functions like save_heiken_line_chart, save_ema_chart exist but are not called)

# =================
# Main (MODIFIED)
# =================
def main():
    warnings.filterwarnings("ignore")
    if not mt5.initialize():
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: MT5 initialize() failed: {mt5.last_error()}"); sys.exit(1)

    # Resolve symbol (handle broker suffix)
    sym_info = mt5.symbol_info(SYMBOL)
    if sym_info is None:
        all_symbols = mt5.symbols_get()
        broker_symbol = next((s.name for s in (all_symbols or []) if s.name.upper().startswith(SYMBOL.upper())), None)
        if not broker_symbol:
            print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Cannot find symbol {SYMBOL}")
            mt5.shutdown(); sys.exit(1)
        TRADE_SYMBOL = broker_symbol
    else:
        TRADE_SYMBOL = SYMBOL

    if not mt5.symbol_select(TRADE_SYMBOL, True):
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: symbol_select failed for {TRADE_SYMBOL}")
        mt5.shutdown(); sys.exit(1)

    # Fetch data
    try:
        # Data for the new strategy
        df_strategy = fetch_mt5_data(TRADE_SYMBOL, TF_STRATEGY, bars_needed=max(CHART_BARS+10, 500))
        # Data for the range filter (REMOVED)
        # df_range = fetch_mt5_data(TRADE_SYMBOL, TF_RANGE_FILTER, bars_needed=max(300, 2*ADX_PERIOD+10))
    except Exception as e:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Failed to fetch data. {e}")
        mt5.shutdown(); sys.exit(1)

    if df_strategy.empty or len(df_strategy) < max(SSMO_FAST_LEN, SSMO_SLOW_LEN, 50):
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: DataFrame empty or too short.")
        mt5.shutdown(); sys.exit(1)

    # -------- NEW: Logic 1: Combined Strategy --------
    df_signals = build_combined_signals(
        df_strategy,
        smoothing_length=SSMO_SMOOTHING_LEN,
        fast_length=SSMO_FAST_LEN,
        slow_length=SSMO_SLOW_LEN,
        atr_length=SSMO_ATR_LEN,
        signal_sensitivity=SSMO_SENSITIVITY,
        src_col="close",
        use_strong_signals=SSMO_USE_STRONG,
        ms_weight_k1=MSO_WEIGHT_K1,
        ms_weight_k2=MSO_WEIGHT_K2,
        ms_weight_k3=MSO_WEIGHT_K3,
        norm_smooth=MSO_NORM_SMOOTH,
        cyc_smooth=MSO_CYC_SMOOTH
    )
    
    last_bar = df_signals.iloc[-1]
    signal_side = "neutral"
    trigger_reason = "No signal"

    if last_bar['final_buy']:
        signal_side = "long"
        trigger_reason = f"SSMO_Buy AND MSO_Bullish(cycle={last_bar['cycle_fast']:.2f})"
    elif last_bar['final_sell']:
        signal_side = "short"
        trigger_reason = f"SSMO_Sell AND MSO_Bearish(cycle={last_bar['cycle_fast']:.2f})"


    # -------- KEPT: Logic 2: Range Filter (DISABLED) --------
    is_range_zone = False
    range_reason = "ADX filter disabled"

    # -------- KEPT: Initial SL from ATR on TF_STRATEGY --------
    # We use the simple calculate_atr from your old script for consistency
    l1_atr = calculate_atr(df_strategy, period=ATR_PERIOD)
    l1_last_close = float(df_strategy['close'].iloc[-1])
    atr_offset = l1_atr * ATR_MULTIPLIER
    signal_sl = 0.0
    if signal_side == "long":
        signal_sl = l1_last_close - atr_offset
    elif signal_side == "short":
        signal_sl = l1_last_close + atr_offset

    # -------- KEPT: Optional manual RR TP for ATR_STATIC --------
    signal_tp = 0.0
    tp_reason = "none"
    if signal_side in {"long","short"} and SL_METHOD.upper() == "ATR_STATIC" and MANUAL_RR:
        # Use last close as entry approximation
        entry = l1_last_close
        if signal_side == "long":
            dist = entry - signal_sl # positive
            if dist > 0:
                signal_tp = entry + RR * dist
                tp_reason = f"manual_RR long: TP = entry + RR*(entry-SL), RR={RR}"
        else: # short
            dist = signal_sl - entry # positive
            if dist > 0:
                signal_tp = entry - RR * dist
                tp_reason = f"manual_RR short: TP = entry - RR*(SL-entry), RR={RR}"

    # -------- Save charts (Disabled) --------
    if SAVE_CHARTS:
        print(f"[{datetime.now(timezone.utc).isoformat()}] Chart saving is disabled in this version.")

    # -------- Payload --------
    payload = {
        "symbol": SYMBOL,
        "interval": TF_STRATEGY, # orchestrator waits on this TF
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "side": signal_side,

        # KEPT: SL/TP
        "sl": round(signal_sl, 3),
        "sl_initial": round(signal_sl, 3),
        "tp": round(signal_tp, 3) if signal_tp else 0.0,
        "tp_method": ("manual_rr" if (SL_METHOD.upper()=="ATR_STATIC" and MANUAL_RR and signal_tp) else "none"),

        "sl_method": SL_METHOD.lower(), # "atr_static" | "atr_trailing" | "rsi_exit" | "hybrid_atr_rsi"
        "atr_period": ATR_PERIOD,
        "atr_multiplier": ATR_MULTIPLIER,

        # KEPT: expose manual RR settings
        "manual_rr": bool(MANUAL_RR),
        "rr_value": float(RR),

        "config": {
            "strategy": {
                "tf": TF_STRATEGY,
                "ssmo_smooth": SSMO_SMOOTHING_LEN,
                "ssmo_fast": SSMO_FAST_LEN,
                "ssmo_slow": SSMO_SLOW_LEN,
                "ssmo_strong": SSMO_USE_STRONG,
                "mso_k1": MSO_WEIGHT_K1,
                "mso_k2": MSO_WEIGHT_K2,
                "mso_k3": MSO_WEIGHT_K3,
                "mso_cyc_smooth": MSO_CYC_SMOOTH
            },
            "range": {
                "method": "DISABLED",
                "tf": "N/A",
            }
        },

        # KEPT: Trail config
        "trail": {
            "enabled": (SL_METHOD.upper() in {"ATR_TRAILING", "HYBRID_ATR_RSI"}),
            "tf": TRAIL_TF,
            "atr_period": TRAIL_ATR_PERIOD,
            "atr_multiplier": TRAIL_ATR_MULTIPLIER,
            "only_tighten": TRAIL_ONLY_TIGHTEN
        },

        # KEPT: RSI Exit config
        "exit": {
            "rsi": {
                "enabled": (SL_METHOD.upper() in {"RSI_EXIT", "HYBRID_ATR_RSI"}),
                "tf": RSI_EXIT_TF,
                "period": RSI_PERIOD,
                "overbought": RSI_OVERBOUGHT,
                "oversold": RSI_OVERSOLD
            }
        },

        "reason": f"Strategy={trigger_reason}; Range={range_reason}; TP={tp_reason}",
        "is_range_zone": is_range_zone, # Hardcoded to False
        "debug": f"ATR_offset({TF_STRATEGY})={atr_offset:.2f}",
        "artifacts": {} # Charts disabled
    }

    try:
        with open(OUT_SIGNAL_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Signal generated (New Strategy, No ADX).")
        print(json.dumps({"side": signal_side, "is_range": is_range_zone, "sl": signal_sl, "tp": signal_tp, "reason": trigger_reason}, indent=2))
    except Exception as e:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Failed to write JSON. {e}")
        mt5.shutdown(); sys.exit(1)

    mt5.shutdown(); sys.exit(0)

if __name__ == "__main__":
    main()