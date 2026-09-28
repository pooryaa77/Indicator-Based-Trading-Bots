#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
backtest.py — Backtester for your MA/Bollinger/ATR strategy (M1)

Supports:
- MT5 data fetch (copy_rates_range) OR CSV input
- Full trigger logic: trig1/2/3 + BETWEEN + MARGIN + HIGHRISK
- Optional Range filter
- MA distance gates (current "code" mode matches your justchart.py)
- Position management: static SL rules + dynamic Bollinger TP updates
- FREERISK: partial TP close then ATR trailing SL, allow add-on entries while trailing

OHLC limitation:
- When SL and TP are both hit in the same bar, tick order is unknown.
  Use INTRABAR_PRIORITY to pick a rule ("SL_FIRST" is conservative).
"""

from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Optional, Literal
from datetime import datetime, timezone
import math
import os

import numpy as np
import pandas as pd

# =========================
# Backtest Config (HEAD)
# =========================

SYMBOL = "XAUUSD"

# --- Data source ---
USE_MT5 = True                  # True: fetch from MT5, False: read CSV
CSV_PATH = "XAUUSD_M1.csv"      # used if USE_MT5=False

# Date range (UTC) for MT5 fetch
START_UTC = "2025-12-15 02:00:00"
END_UTC   = "2025-12-16 17:00:00"

# If MT5 is used, you can import your mt5_bootstrap, or use env creds.
MT5_PATH = os.getenv("MT5_PATH", r"C:\MT5_D\terminal64.exe")  # adjust if needed
USE_YOUR_MT5_BOOTSTRAP = True    # if you have mt5_bootstrap.py next to this file

# --- Trading / costs ---
INITIAL_BALANCE = 1000.0
VOLUME_LOTS = 0.1

# Spread model (points). If using MT5, we can read symbol point; this is just the spread width.
SPREAD_POINTS = 30
COMMISSION_PER_LOT_ROUNDTRIP = 0.0  # set if your broker charges commissions

# Contract size fallback (used only if MT5 order_calc_profit is unavailable)
CONTRACT_SIZE_FALLBACK = 100.0  # XAUUSD is often 100 oz per 1.0 lot (broker dependent)

# Intrabar ambiguity rule when BOTH SL and TP touched in same bar
INTRABAR_PRIORITY: Literal["SL_FIRST", "TP_FIRST"] = "SL_FIRST"

# Optional cooldown after SL to avoid immediate re-entry (0 disables)
COOLDOWN_AFTER_SL_BARS = 0

# --- Strategy toggles (match your justchart) ---
USE_RANGE_FILTER = False
RANGE_BB_PIPS = 500

BETWEEN_ENABLED = True

MARGIN_ENABLED = False
MARGIN_PIPS = 5

HIGHRISK_ENABLED = True

FREERISK_ENABLED = False
FREERISK_PARTIAL_CLOSE_LOT = 0.05
FREERISK_TRAIL_ATR_MULT = 1.0

# --- Indicator params (match your justchart.py) ---
MA1_PERIOD = 13       # SMMA close
MA2_PERIOD = 18       # EMA close
MA3_PERIOD = 50       # EMA close
MA4_PERIOD = 500      # WMA low
MA5_PERIOD = 1600     # EMA low
MA6_PERIOD = 1600     # EMA high
MA7_PERIOD = 1600     # EMA close

BOLL_PERIOD = 20
BOLL_STDDEV = 2.0

ATR_PERIOD = 14

# --- Rules ---
SL_ATR_MULTIPLIER = 1.2
SL_MIN_DIST_PIPS = 120
TRIG3_EXTRA_SL_PIPS = 120

BOLLINGER_DIST = 0.0        # in ATR units, 0 means exact band, 0.5 means 0.5*ATR inside band
MAX_TP_DISTANCE_PIPS = 250
TP_ATR_MULTIPLIER = 1.8

# --- MA distance gates (as in your current code) ---
# NOTE: your code currently uses:
#   gate_ma7_ma4 = (dist_ma7_ma4 < GATE_MA7_MA4_PIPS) AND (dist_ma3_ma4 < GATE_MA3_MA4_PIPS)
#   gate_ma7_ma3 = (dist_ma7_ma3 < GATE_MA7_MA3_PIPS)
#   entry_blocked = gate_ma7_ma4 OR gate_ma7_ma3 OR is_range_zone
GATE_MA7_MA4_PIPS = 300
GATE_MA7_MA3_PIPS = 200
GATE_MA3_MA4_PIPS = 200

# =========================
# Helpers: Indicators
# =========================

def smma(series: pd.Series, length: int) -> pd.Series:
    s = pd.Series(series, dtype=float)
    return s.ewm(alpha=1.0/length, adjust=False).mean()

def ema(series: pd.Series, length: int) -> pd.Series:
    return pd.Series(series, dtype=float).ewm(span=length, adjust=False).mean()

def wma_fast(series: pd.Series, length: int) -> pd.Series:
    """Fast WMA using numpy convolution (length up to ~500 is fine)."""
    arr = series.to_numpy(dtype=float)
    n = len(arr)
    if length <= 1 or n < length:
        return pd.Series(np.full(n, np.nan), index=series.index)

    weights_desc = np.arange(length, 0, -1, dtype=float)  # so convolution reversal yields ascending weights
    denom = weights_desc.sum()
    conv = np.convolve(arr, weights_desc, mode="valid") / denom
    out = np.full(n, np.nan, dtype=float)
    out[length-1:] = conv
    return pd.Series(out, index=series.index)

def bollinger_bands(series: pd.Series, length: int, stddev: float):
    mid = series.rolling(length).mean()
    std = series.rolling(length).std(ddof=0)
    upper = mid + stddev * std
    lower = mid - stddev * std
    return mid, upper, lower

def calculate_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high_low   = df["high"] - df["low"]
    high_close = (df["high"] - df["close"].shift(1)).abs()
    low_close  = (df["low"]  - df["close"].shift(1)).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    return tr.ewm(span=period, adjust=False).mean()

# =========================
# MT5 Data (optional)
# =========================
def load_data() -> tuple[pd.DataFrame, float, bool]:
    """
    Returns (df, point, mt5_available_for_profit_calc).
    df index is UTC timestamp, columns: open, high, low, close
    """
    if not USE_MT5:
        df = pd.read_csv(CSV_PATH)
        if "time" not in df.columns:
            raise RuntimeError("CSV must have a 'time' column.")
        df["time"] = pd.to_datetime(df["time"], utc=True)
        df = df.set_index("time").sort_index()
        df = df[["open", "high", "low", "close"]].astype(float)
        point = 0.01
        return df, point, False

    import MetaTrader5 as mt5

    # ---------- init ----------
    if USE_YOUR_MT5_BOOTSTRAP:
        from mt5_bootstrap import mt5_bootstrap
        mt5_bootstrap(SYMBOL, force_path=MT5_PATH)
    else:
        kwargs = {"path": MT5_PATH}
        if not mt5.initialize(**kwargs):
            raise RuntimeError(f"mt5.initialize failed: {mt5.last_error()}")

    # ---------- resolve symbol (handles suffix like XAUUSDm) ----------
    def resolve_symbol(base: str) -> str:
        s = mt5.symbol_info(base)
        if s and (s.visible or mt5.symbol_select(base, True)):
            return base
        cands = mt5.symbols_get()
        if not cands:
            raise RuntimeError("No symbols available from terminal.")
        for sym in cands:
            name = sym.name
            if name.upper().startswith(base.upper()):
                if sym.visible or mt5.symbol_select(name, True):
                    return name
        raise RuntimeError(f"No visible symbol matching '{base}' (check broker suffix).")

    TRADE_SYMBOL = resolve_symbol(SYMBOL)

    info = mt5.symbol_info(TRADE_SYMBOL)
    if info is None or info.point <= 0:
        raise RuntimeError("Could not read symbol point from MT5.")
    point = float(info.point)

    # ---------- parse dates (UTC naive is safest for copy_rates_range) ----------
    start_dt_utc = pd.to_datetime(START_UTC, utc=True).to_pydatetime().replace(tzinfo=None)
    end_dt_utc   = pd.to_datetime(END_UTC,   utc=True).to_pydatetime().replace(tzinfo=None)

    if end_dt_utc <= start_dt_utc:
        raise RuntimeError(f"END_UTC must be after START_UTC. Got: {START_UTC} .. {END_UTC}")

    # ---------- try the direct range fetch ----------
    rates = mt5.copy_rates_range(TRADE_SYMBOL, mt5.TIMEFRAME_M1, start_dt_utc, end_dt_utc)

    # Warm-up/history download attempt + retry if empty
    if rates is None or len(rates) == 0:
        _ = mt5.copy_rates_from_pos(TRADE_SYMBOL, mt5.TIMEFRAME_M1, 0, 2000)
        rates = mt5.copy_rates_range(TRADE_SYMBOL, mt5.TIMEFRAME_M1, start_dt_utc, end_dt_utc)

    # ---------- fallback: pull last N bars, filter, and show available span ----------
    if rates is None or len(rates) == 0:
        N = 200_000  # ~139 days of M1
        rates2 = mt5.copy_rates_from_pos(TRADE_SYMBOL, mt5.TIMEFRAME_M1, 0, N)
        if rates2 is None or len(rates2) == 0:
            raise RuntimeError(f"No M1 history at all for {TRADE_SYMBOL}. MT5 error: {mt5.last_error()}")

        df2 = pd.DataFrame(rates2)
        df2["time"] = pd.to_datetime(df2["time"], unit="s", utc=True)
        df2 = df2.set_index("time").sort_index()
        df2 = df2.rename(columns=str.lower)[["open", "high", "low", "close"]].astype(float)

        have_start = df2.index.min()
        have_end   = df2.index.max()

        # filter to requested range (might still be empty)
        df_f = df2.loc[pd.to_datetime(START_UTC, utc=True):pd.to_datetime(END_UTC, utc=True)]

        if df_f.empty:
            raise RuntimeError(
                f"No rates for requested range.\n"
                f"Requested (UTC): {START_UTC} .. {END_UTC}\n"
                f"Available in terminal (approx, last {N} bars): {have_start} .. {have_end}\n"
                f"Try a newer date range, or download more history in MT5 (History Center / open chart and scroll back)."
            )

        return df_f, point, True

    # ---------- build df from range result ----------
    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df = df.set_index("time").sort_index()
    df = df.rename(columns=str.lower)[["open", "high", "low", "close"]].astype(float)

    return df, point, True

# =========================
# Strategy Logic (signal)
# =========================

@dataclass
class Signal:
    side: Literal["neutral", "long", "short"]
    entry_trigger: str
    sl: float
    tp: float
    is_range_zone: bool
    atr: float
    bb_upper: float
    bb_lower: float
    ma5: float
    ma6: float
    ma7: float
    ma3: float
    ma4: float

def compute_signal(row: pd.Series, point: float) -> Signal:
    """
    Reproduces your justchart.py decision (based on last closed candle).
    row must include: open/high/low/close, ma1..ma7, bb_upper/bb_lower, atr, bb_mid(optional)
    """
    o = float(row["open"])
    h = float(row["high"])
    l = float(row["low"])
    c = float(row["close"])

    m1 = float(row["ma1"]); m2 = float(row["ma2"]); m3 = float(row["ma3"]); m4 = float(row["ma4"])
    m5 = float(row["ma5"]); m6 = float(row["ma6"]); m7 = float(row["ma7"])

    bb_u = float(row["bb_upper"])
    bb_l = float(row["bb_lower"])
    atr = float(row["atr"])

    nan_check = any(np.isnan(x) for x in [m1,m2,m3,m4,m5,m6,m7,bb_u,bb_l,atr])
    if nan_check or atr <= 0 or bb_u <= 0 or bb_l <= 0:
        return Signal("neutral","none",0.0,0.0,False,atr,bb_u,bb_l,m5,m6,m7,m3,m4)

    bullish1 = m3 > m4
    bullish2 = (m1 > m3) and (m2 > m3)
    bullish3 = m3 > m5

    bearish1 = m3 < m4
    bearish2 = (m1 < m3) and (m2 < m3)
    bearish3 = m3 < m6

    width_pips = abs(bb_u - bb_l) / point
    is_range_zone = bool(USE_RANGE_FILTER and (width_pips < RANGE_BB_PIPS))

    dist_ma7_ma4_pips = abs(m7 - m4) / point
    dist_ma7_ma3_pips = abs(m7 - m3) / point
    dist_ma3_ma4_pips = abs(m3 - m4) / point

    gate_ma7_ma4 = (dist_ma7_ma4_pips < GATE_MA7_MA4_PIPS) and (dist_ma3_ma4_pips < GATE_MA3_MA4_PIPS)
    gate_ma7_ma3 = (dist_ma7_ma3_pips < GATE_MA7_MA3_PIPS)

    entry_blocked = bool(gate_ma7_ma4 or gate_ma7_ma3 or is_range_zone)

    margin_price = (MARGIN_PIPS * point) if (MARGIN_ENABLED and MARGIN_PIPS > 0) else 0.0

    def buy_reach(level: float) -> bool:
        return (o > level) and (l <= level + margin_price) and (h > level)

    def sell_reach(level: float) -> bool:
        return (o < level) and (h >= level - margin_price) and (l < level)

    side: Literal["neutral","long","short"] = "neutral"
    trig = "none"

    between_zone = (min(m4, m7) <= c <= max(m4, m7))

    if not entry_blocked:
        # BETWEEN
        if BETWEEN_ENABLED and between_zone:
            if bullish2 and buy_reach(m3):
                side = "long"
                trig = "buy_trig_between"
            elif bearish2 and sell_reach(m3):
                side = "short"
                trig = "sell_trig_between"

        # Default triggers
        if side == "neutral":
            if bullish1 and bullish2 and buy_reach(m3):
                side = "long"; trig = "buy_trig1"
            elif bullish1 and buy_reach(m4):
                side = "long"; trig = "buy_trig2"
            elif bullish3 and buy_reach(m6):
                side = "long"; trig = "buy_trig3"

            # HIGHRISK trig4 (disabled inside between_zone)
            if HIGHRISK_ENABLED and (not between_zone) and side == "neutral":
                if bullish1 and bullish2 and buy_reach(m1):
                    side = "long"; trig = "buy_trig4"

        if side == "neutral":
            if bearish1 and bearish2 and sell_reach(m3):
                side = "short"; trig = "sell_trig1"
            elif bearish1 and sell_reach(m4):
                side = "short"; trig = "sell_trig2"
            elif bearish3 and sell_reach(m5):
                side = "short"; trig = "sell_trig3"

            if HIGHRISK_ENABLED and (not between_zone) and side == "neutral":
                if bearish1 and bearish2 and sell_reach(m1):
                    side = "short"; trig = "sell_trig4"

    # SL/TP as in justchart.py (uses candle close as entry basis)
    sl = 0.0
    tp = 0.0
    if side in {"long","short"} and atr > 0:
        entry_basis = c

        # SL
        if side == "long":
            base_sl = entry_basis - SL_ATR_MULTIPLIER * atr
            dist_pips = (entry_basis - base_sl) / point
            if dist_pips < SL_MIN_DIST_PIPS:
                base_sl = entry_basis - SL_MIN_DIST_PIPS * point
            if trig == "buy_trig3":
                trig3_sl = m5 - TRIG3_EXTRA_SL_PIPS * point
                if base_sl > trig3_sl:
                    base_sl = trig3_sl
            sl = float(base_sl)
        else:
            base_sl = entry_basis + SL_ATR_MULTIPLIER * atr
            dist_pips = (base_sl - entry_basis) / point
            if dist_pips < SL_MIN_DIST_PIPS:
                base_sl = entry_basis + SL_MIN_DIST_PIPS * point
            if trig == "sell_trig3":
                trig3_sl = m6 + TRIG3_EXTRA_SL_PIPS * point
                if base_sl < trig3_sl:
                    base_sl = trig3_sl
            sl = float(base_sl)

        # TP
        if side == "long":
            base_tp = bb_u - BOLLINGER_DIST * atr
            if base_tp <= entry_basis:
                base_tp = entry_basis + TP_ATR_MULTIPLIER * atr
            dist_pips = (base_tp - entry_basis) / point
            tp = float(entry_basis + TP_ATR_MULTIPLIER * atr) if dist_pips > MAX_TP_DISTANCE_PIPS else float(base_tp)
        else:
            base_tp = bb_l + BOLLINGER_DIST * atr
            if base_tp >= entry_basis:
                base_tp = entry_basis - TP_ATR_MULTIPLIER * atr
            dist_pips = (entry_basis - base_tp) / point
            tp = float(entry_basis - TP_ATR_MULTIPLIER * atr) if dist_pips > MAX_TP_DISTANCE_PIPS else float(base_tp)

    return Signal(side, trig, sl, tp, is_range_zone, atr, bb_u, bb_l, m5, m6, m7, m3, m4)

# =========================
# Position management (like your autotrade.py)
# =========================

@dataclass
class Position:
    id: int
    side: Literal["long","short"]
    entry_time: pd.Timestamp
    entry_price: float
    volume: float
    sl: float
    tp: float
    comment: str
    entry_trigger: str
    freerisk_active: bool = False

@dataclass
class Trade:
    pos_id: int
    side: str
    entry_time: str
    exit_time: str
    entry_price: float
    exit_price: float
    volume: float
    reason: str
    entry_trigger: str
    pnl: float
    pnl_pips: float

def spread_price(point: float) -> float:
    return SPREAD_POINTS * point

def bid_from_mid(mid: float, point: float) -> float:
    return mid - spread_price(point)/2.0

def ask_from_mid(mid: float, point: float) -> float:
    return mid + spread_price(point)/2.0

def mt5_profit_calc_available() -> bool:
    if not USE_MT5:
        return False
    try:
        import MetaTrader5 as mt5
        return mt5.terminal_info() is not None
    except Exception:
        return False

def calc_profit(side: str, entry: float, exit_: float, volume: float) -> float:
    """
    Prefer MT5 order_calc_profit if MT5 is alive, else fallback formula.
    """
    if mt5_profit_calc_available():
        import MetaTrader5 as mt5
        order_type = mt5.ORDER_TYPE_BUY if side == "long" else mt5.ORDER_TYPE_SELL
        p = mt5.order_calc_profit(order_type, SYMBOL, volume, entry, exit_)
        if p is not None:
            return float(p)

    # fallback approximation
    direction = 1.0 if side == "long" else -1.0
    return (exit_ - entry) * direction * CONTRACT_SIZE_FALLBACK * volume

def calc_pips(side: str, entry: float, exit_: float, point: float) -> float:
    direction = 1.0 if side == "long" else -1.0
    return ((exit_ - entry) * direction) / point

def update_bollinger_sltp_like_autotrade(pos: Position, sig: Signal, point: float) -> None:
    """
    Mirrors maybe_update_bollinger_tp() behavior for non-freerisk positions.
    """
    if FREERISK_ENABLED and pos.freerisk_active:
        return

    entry_price = pos.entry_price
    atr = sig.atr
    upper = sig.bb_upper
    lower = sig.bb_lower

    if atr <= 0 or upper <= 0 or lower <= 0 or entry_price <= 0:
        return

    # SL rules
    min_dist_price = SL_MIN_DIST_PIPS * point
    new_sl = pos.sl

    if pos.side == "long":
        if (new_sl <= 0) or ((entry_price - new_sl) < min_dist_price):
            new_sl = entry_price - min_dist_price
        if "buy_trig3" in pos.comment.lower():
            ma5 = sig.ma5
            if ma5 > 0:
                trig3_sl = ma5 - TRIG3_EXTRA_SL_PIPS * point
                if new_sl > trig3_sl:
                    new_sl = trig3_sl
    else:
        if (new_sl <= 0) or ((new_sl - entry_price) < min_dist_price):
            new_sl = entry_price + min_dist_price
        if "sell_trig3" in pos.comment.lower():
            ma6 = sig.ma6
            if ma6 > 0:
                trig3_sl = ma6 + TRIG3_EXTRA_SL_PIPS * point
                if new_sl < trig3_sl:
                    new_sl = trig3_sl

    # TP rules (dynamic band with cap)
    if pos.side == "long":
        base_tp = upper - BOLLINGER_DIST * atr
        if base_tp <= entry_price:
            base_tp = entry_price + TP_ATR_MULTIPLIER * atr
        dist_pips = (base_tp - entry_price) / point
        new_tp = (entry_price + TP_ATR_MULTIPLIER * atr) if dist_pips > MAX_TP_DISTANCE_PIPS else base_tp
    else:
        base_tp = lower + BOLLINGER_DIST * atr
        if base_tp >= entry_price:
            base_tp = entry_price - TP_ATR_MULTIPLIER * atr
        dist_pips = (entry_price - base_tp) / point
        new_tp = (entry_price - TP_ATR_MULTIPLIER * atr) if dist_pips > MAX_TP_DISTANCE_PIPS else base_tp

    pos.sl = float(new_sl)
    pos.tp = float(new_tp)

def freerisk_update_trailing(pos: Position, close_mid: float, atr: float, point: float) -> None:
    """
    Mirrors freerisk trailing: SL trails at 1*ATR using current price, only tightens, TP=0.
    """
    if not (FREERISK_ENABLED and pos.freerisk_active):
        return
    if atr <= 0:
        return

    # Use bid/ask as "price_now" similar to live
    if pos.side == "long":
        price_now = bid_from_mid(close_mid, point)
        target_sl = price_now - FREERISK_TRAIL_ATR_MULT * atr
        if pos.sl <= 0 or target_sl > pos.sl:
            pos.sl = float(target_sl)
        pos.tp = 0.0
    else:
        price_now = ask_from_mid(close_mid, point)
        target_sl = price_now + FREERISK_TRAIL_ATR_MULT * atr
        if pos.sl <= 0 or target_sl < pos.sl:
            pos.sl = float(target_sl)
        pos.tp = 0.0

# =========================
# Backtest Engine
# =========================

def run_backtest():
    df, point, mt5_alive = load_data()

    # Build indicators
    df = df.copy()
    close = df["close"]
    high = df["high"]
    low  = df["low"]

    df["ma1"] = smma(close, MA1_PERIOD)
    df["ma2"] = ema(close, MA2_PERIOD)
    df["ma3"] = ema(close, MA3_PERIOD)
    df["ma4"] = wma_fast(low, MA4_PERIOD)
    df["ma5"] = ema(low, MA5_PERIOD)
    df["ma6"] = ema(high, MA6_PERIOD)
    df["ma7"] = ema(close, MA7_PERIOD)

    bb_mid, bb_u, bb_l = bollinger_bands(close, BOLL_PERIOD, BOLL_STDDEV)
    df["bb_mid"] = bb_mid
    df["bb_upper"] = bb_u
    df["bb_lower"] = bb_l

    df["atr"] = calculate_atr(df, ATR_PERIOD)

    # Warmup
    warmup = max(MA7_PERIOD, MA6_PERIOD, MA5_PERIOD, MA4_PERIOD, MA3_PERIOD, BOLL_PERIOD, ATR_PERIOD) + 5
    if len(df) <= warmup + 10:
        raise RuntimeError(f"Not enough bars for warmup. Need > {warmup+10}, got {len(df)}.")

    positions: list[Position] = []
    trades: list[Trade] = []
    balance = float(INITIAL_BALANCE)
    equity_curve = []

    pos_id_seq = 1
    cooldown = 0

    def close_pos(pos: Position, exit_time: pd.Timestamp, exit_price: float, reason: str, vol_close: Optional[float] = None):
        nonlocal balance
        vol = pos.volume if vol_close is None else float(vol_close)
        pnl = calc_profit(pos.side, pos.entry_price, exit_price, vol)
        pnl_pips = calc_pips(pos.side, pos.entry_price, exit_price, point)

        fee = COMMISSION_PER_LOT_ROUNDTRIP * vol
        pnl_after = pnl - fee
        balance += pnl_after

        trades.append(Trade(
            pos_id=pos.id,
            side=pos.side,
            entry_time=str(pos.entry_time),
            exit_time=str(exit_time),
            entry_price=float(pos.entry_price),
            exit_price=float(exit_price),
            volume=float(vol),
            reason=reason,
            entry_trigger=pos.entry_trigger,
            pnl=float(pnl_after),
            pnl_pips=float(pnl_pips),
        ))

        pos.volume -= vol
        if pos.volume <= 1e-9:
            return True  # fully closed
        return False

    for i in range(warmup, len(df)):
        t = df.index[i]
        row = df.iloc[i]
        close_mid = float(row["close"])
        high_mid = float(row["high"])
        low_mid  = float(row["low"])

        # decrement cooldown
        if cooldown > 0:
            cooldown -= 1

        # -------------------------
        # 0) Intrabar exits (SL/TP)
        # -------------------------
        if positions:
            # Use bid/ask adjusted highs/lows for trigger checks
            high_bid = bid_from_mid(high_mid, point)
            low_bid  = bid_from_mid(low_mid, point)
            high_ask = ask_from_mid(high_mid, point)
            low_ask  = ask_from_mid(low_mid, point)

            # Iterate over a copy since we may remove items
            new_positions = []
            for pos in positions:
                sl_hit = False
                tp_hit = False

                if pos.side == "long":
                    if pos.sl > 0 and low_bid <= pos.sl:
                        sl_hit = True
                    if pos.tp > 0 and high_bid >= pos.tp:
                        tp_hit = True
                else:
                    if pos.sl > 0 and high_ask >= pos.sl:
                        sl_hit = True
                    if pos.tp > 0 and low_ask <= pos.tp:
                        tp_hit = True

                if sl_hit and tp_hit:
                    if INTRABAR_PRIORITY == "SL_FIRST":
                        tp_hit = False
                    else:
                        sl_hit = False

                # SL close
                if sl_hit:
                    exit_price = pos.sl
                    fully = close_pos(pos, t, exit_price, reason="SL")
                    if COOLDOWN_AFTER_SL_BARS > 0:
                        cooldown = COOLDOWN_AFTER_SL_BARS
                    if not fully:
                        new_positions.append(pos)
                    continue

                # TP close (or freerisk partial)
                if tp_hit:
                    exit_price = pos.tp

                    if FREERISK_ENABLED and (not pos.freerisk_active):
                        partial = min(FREERISK_PARTIAL_CLOSE_LOT, pos.volume)
                        fully_partial = close_pos(pos, t, exit_price, reason="TP_PARTIAL", vol_close=partial)

                        # if still open after partial, switch to freerisk mode
                        if pos.volume > 1e-9:
                            pos.freerisk_active = True
                            pos.tp = 0.0
                            # Start trailing SL from TP level (approx)
                            if pos.side == "long":
                                pos.sl = float(exit_price - FREERISK_TRAIL_ATR_MULT * float(row["atr"]))
                            else:
                                pos.sl = float(exit_price + FREERISK_TRAIL_ATR_MULT * float(row["atr"]))
                            new_positions.append(pos)
                        # else fully closed by partial (rare if volume <= partial)
                        continue
                    else:
                        fully = close_pos(pos, t, exit_price, reason="TP")
                        if not fully:
                            new_positions.append(pos)
                        continue

                # no exit
                new_positions.append(pos)

            positions = new_positions

        # -------------------------
        # 1) Signal (bar close)
        # -------------------------
        sig = compute_signal(row, point)

        # Determine current_side like your orchestrator (assume single-direction unless freerisk adds same-side)
        current_side = positions[0].side if positions else "none"

        desired_side = sig.side
        is_range_zone = sig.is_range_zone
        entry_trigger = sig.entry_trigger

        # -------------------------
        # 2) Reconcile (like autotrade.py)
        # -------------------------
        opposite = (current_side in {"long","short"} and desired_side in {"long","short"} and desired_side != current_side)

        # Neutral: do nothing
        if desired_side == "neutral":
            pass

        # Opposite signal -> reverse if NOT range
        elif opposite and positions:
            if is_range_zone:
                pass
            else:
                # close all at market (use bid/ask on close)
                for pos in list(positions):
                    if pos.side == "long":
                        exit_px = bid_from_mid(close_mid, point)
                    else:
                        exit_px = ask_from_mid(close_mid, point)
                    close_pos(pos, t, exit_px, reason="REVERSE_CLOSE")

                positions = []

                # open new
                if sig.sl != 0.0 and cooldown == 0:
                    if desired_side == "long":
                        entry_px = ask_from_mid(close_mid, point)
                    else:
                        entry_px = bid_from_mid(close_mid, point)

                    comment = f"auto:{SYMBOL}:{entry_trigger}"
                    pos = Position(
                        id=pos_id_seq,
                        side=desired_side,
                        entry_time=t,
                        entry_price=entry_px,
                        volume=float(VOLUME_LOTS),
                        sl=float(sig.sl),
                        tp=float(sig.tp),
                        comment=comment,
                        entry_trigger=entry_trigger,
                        freerisk_active=False
                    )
                    pos_id_seq += 1
                    positions.append(pos)

        # Open new if flat and not range
        elif desired_side in {"long","short"} and not positions:
            if (not is_range_zone) and sig.sl != 0.0 and cooldown == 0:
                entry_px = ask_from_mid(close_mid, point) if desired_side == "long" else bid_from_mid(close_mid, point)
                comment = f"auto:{SYMBOL}:{entry_trigger}"
                pos = Position(
                    id=pos_id_seq,
                    side=desired_side,
                    entry_time=t,
                    entry_price=entry_px,
                    volume=float(VOLUME_LOTS),
                    sl=float(sig.sl),
                    tp=float(sig.tp),
                    comment=comment,
                    entry_trigger=entry_trigger,
                    freerisk_active=False
                )
                pos_id_seq += 1
                positions.append(pos)

        # Same-side hold; FREERISK add-on rule
        else:
            if FREERISK_ENABLED and desired_side in {"long","short"} and (not is_range_zone) and entry_trigger != "none" and cooldown == 0:
                any_active = any(p.freerisk_active for p in positions)
                same_side = [p for p in positions if p.side == desired_side]
                non_freerisk_same_side = [p for p in same_side if not p.freerisk_active]

                if any_active and (not non_freerisk_same_side) and sig.sl != 0.0:
                    # add-on allowed
                    entry_px = ask_from_mid(close_mid, point) if desired_side == "long" else bid_from_mid(close_mid, point)
                    comment = f"auto:{SYMBOL}:{entry_trigger}"
                    pos = Position(
                        id=pos_id_seq,
                        side=desired_side,
                        entry_time=t,
                        entry_price=entry_px,
                        volume=float(VOLUME_LOTS),
                        sl=float(sig.sl),
                        tp=float(sig.tp),
                        comment=comment,
                        entry_trigger=entry_trigger,
                        freerisk_active=False
                    )
                    pos_id_seq += 1
                    positions.append(pos)

        # -------------------------
        # 3) SL/TP management (end of bar)
        # -------------------------
        if positions:
            for pos in positions:
                # freerisk trailing
                freerisk_update_trailing(pos, close_mid, sig.atr, point)
                # normal dynamic TP/SL rules
                update_bollinger_sltp_like_autotrade(pos, sig, point)

        # -------------------------
        # 4) Equity curve (mark-to-market at close)
        # -------------------------
        unreal = 0.0
        for pos in positions:
            if pos.side == "long":
                mkt = bid_from_mid(close_mid, point)
            else:
                mkt = ask_from_mid(close_mid, point)
            unreal += calc_profit(pos.side, pos.entry_price, mkt, pos.volume)

        equity = balance + unreal
        equity_curve.append((t, balance, unreal, equity, len(positions)))

    # Build outputs
    trades_df = pd.DataFrame([asdict(x) for x in trades])
    eq_df = pd.DataFrame(equity_curve, columns=["time","balance","unrealized","equity","open_positions"]).set_index("time")

    # Metrics
    total_pnl = float(trades_df["pnl"].sum()) if not trades_df.empty else 0.0
    winrate = float((trades_df["pnl"] > 0).mean()) * 100.0 if not trades_df.empty else 0.0
    max_equity = eq_df["equity"].cummax()
    dd = (eq_df["equity"] - max_equity) / max_equity
    max_dd = float(dd.min()) * 100.0 if len(dd) else 0.0

    print("\n========== BACKTEST SUMMARY ==========")
    print(f"Symbol: {SYMBOL}")
    print(f"Bars: {len(df)}  (warmup={warmup})")
    print(f"Trades: {len(trades_df)}")
    print(f"Net PnL: {total_pnl:.2f}")
    print(f"Final Balance (realized): {balance:.2f}")
    print(f"Final Equity (incl unrealized): {eq_df['equity'].iloc[-1]:.2f}")
    print(f"Win rate: {winrate:.1f}%")
    print(f"Max drawdown: {max_dd:.2f}%")
    print("=====================================\n")

    # Save
    out_trades = "backtest_trades.csv"
    out_equity = "backtest_equity.csv"
    trades_df.to_csv(out_trades, index=False)
    eq_df.to_csv(out_equity)
    print(f"Saved: {out_trades}, {out_equity}")

    # Optional quick plot
    try:
        import matplotlib.pyplot as plt
        plt.figure()
        plt.plot(eq_df.index, eq_df["equity"])
        plt.title("Equity Curve")
        plt.xlabel("Time (UTC)")
        plt.ylabel("Equity")
        plt.tight_layout()
        plt.savefig("equity_curve.png", dpi=160)
        print("Saved: equity_curve.png")
    except Exception as e:
        print(f"(plot skipped) {e}")

    # Shutdown MT5 if used
    if USE_MT5:
        try:
            import MetaTrader5 as mt5
            mt5.shutdown()
        except Exception:
            pass

if __name__ == "__main__":
    run_backtest()
