#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
strategy.py — Kalman Filter + SMA Crossover Strategy for MetaTrader 5
======================================================================

Signal logic
────────────
  • Kalman filter direction determines the ALLOWED trade side:
      – Kalman rising (green)  → only BUY signals are taken
      – Kalman falling (red)   → only SELL signals are taken

  • Entry trigger (crossover of SMA vs Kalman line):
      – SMA crosses Kalman from BELOW → BUY  (only when Kalman is green/rising)
      – SMA crosses Kalman from ABOVE → SELL (only when Kalman is red/falling)

Position structure (2 positions per signal)
────────────────────────────────────────────
  Position A  — fixed TP
      SL = SL_ATR_MULT × ATR
      TP = TP1_ATR_MULT × ATR

  Position B  — trailing SL
      SL = SL_ATR_MULT × ATR (initial hard SL sent to broker)
      TP = 0 (no fixed TP)
      The SL is tightened every new candle to (price − TRAIL_ATR_MULT × ATR)
      for longs, or (price + TRAIL_ATR_MULT × ATR) for shorts.

All parameters are in config.py.
The strategy runs all enabled timeframes simultaneously in a single loop.

Files produced
──────────────
  trade_report.csv         — one row per trade (entry written on open, exit
                             columns filled once position closes)
  open_trades_state.json   — persists open-position data across restarts
"""

import os
import sys
import time
import json
import math
import csv
from datetime import datetime, timezone, timedelta
from typing import Optional

import MetaTrader5 as mt5
import numpy as np

from mt5_connect import mt5_connect, mt5_disconnect
from config import (
    SYMBOL, MAGIC, MAX_SPREAD_POINTS, DEVIATION_POINTS,
    TIMEFRAME_ENABLED,
    KALMAN_ADAPT_LEN, KALMAN_VOL_TYPE, KALMAN_R_MULT, KALMAN_Q_MULT,
    SMA_PERIOD, ATR_PERIOD,
    SL_ATR_MULT, TP1_ATR_MULT, TRAIL_ATR_MULT,
    RISK_PER_POSITION_PCT, FALLBACK_LOT,
    MIN_SL_BUMP_POINTS,
    REPORT_ENABLED, TRADE_REPORT_FILE, OPEN_TRADES_STATE_FILE,
    HISTORY_DAYS_BACK, POLL_INTERVAL_SEC, MAX_CANDLE_WAIT_SEC,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REPORT_PATH     = os.path.join(BASE_DIR, TRADE_REPORT_FILE)
STATE_PATH      = os.path.join(BASE_DIR, OPEN_TRADES_STATE_FILE)

# ──────────────────────────────────────────────────────────────────────────────
# Timeframe maps
# ──────────────────────────────────────────────────────────────────────────────

_TF_STR_TO_CONST: dict[str, int] = {
    "1m":  mt5.TIMEFRAME_M1,
    "5m":  mt5.TIMEFRAME_M5,
    "15m": mt5.TIMEFRAME_M15,
    "1h":  mt5.TIMEFRAME_H1,
    "4h":  mt5.TIMEFRAME_H4,
    "1d":  mt5.TIMEFRAME_D1,
}

_TF_STR_TO_SECONDS: dict[str, int] = {
    "1m":  60,
    "5m":  300,
    "15m": 900,
    "1h":  3600,
    "4h":  14400,
    "1d":  86400,
}

def tf_const(tf: str) -> int:
    return _TF_STR_TO_CONST[tf]


# ──────────────────────────────────────────────────────────────────────────────
# Logging helpers
# ──────────────────────────────────────────────────────────────────────────────

def ts() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

def log(msg: str) -> None:
    print(f"[{ts()}] {msg}", flush=True)


# ──────────────────────────────────────────────────────────────────────────────
# Indicator calculations (pure Python / numpy, replicate Pine Script logic)
# ──────────────────────────────────────────────────────────────────────────────

def calc_atr(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int) -> np.ndarray:
    """Wilder ATR (same as Pine's ta.atr)."""
    n = len(closes)
    tr = np.empty(n)
    tr[0] = highs[0] - lows[0]
    for i in range(1, n):
        tr[i] = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i]  - closes[i - 1]),
        )
    atr = np.empty(n)
    atr[:period] = np.nan
    if n >= period:
        atr[period - 1] = float(np.mean(tr[:period]))
        alpha = 1.0 / period
        for i in range(period, n):
            atr[i] = atr[i - 1] * (1.0 - alpha) + tr[i] * alpha
    return atr


def calc_stdev(closes: np.ndarray, period: int) -> np.ndarray:
    """Rolling standard deviation."""
    n = len(closes)
    result = np.full(n, np.nan)
    for i in range(period - 1, n):
        result[i] = float(np.std(closes[i - period + 1 : i + 1], ddof=1))
    return result


def calc_kalman(
    closes: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    adapt_len: int,
    vol_type: str,
    k_R: float,
    k_Q: float,
) -> np.ndarray:
    """
    Adaptive Kalman Filter (1-D, volatility-based) matching mrKovacs101's
    Pine Script implementation exactly.
    """
    n = len(closes)

    if vol_type == "ATR":
        vol = calc_atr(highs, lows, closes, adapt_len)
    else:  # StdDev
        vol = calc_stdev(closes, adapt_len)

    epsilon = 1e-10   # replaces syminfo.mintick * 10

    est   = np.full(n, np.nan)
    P_arr = np.full(n, np.nan)

    kalman_est = None
    P = 1.0

    for i in range(n):
        v = vol[i]
        if math.isnan(v):
            continue

        if kalman_est is None:
            kalman_est = closes[i]

        v = max(v, epsilon)

        R = (k_R * v) ** 2
        Q = (k_Q * v) ** 2

        # Prediction
        pred  = kalman_est
        P_pred = P + Q

        # Update
        K = P_pred / (P_pred + R)
        kalman_est = pred + K * (closes[i] - pred)
        P = (1 - K) * P_pred

        est[i]   = kalman_est
        P_arr[i] = P

    return est


def calc_sma(closes: np.ndarray, period: int) -> np.ndarray:
    """Simple moving average."""
    n = len(closes)
    result = np.full(n, np.nan)
    for i in range(period - 1, n):
        result[i] = float(np.mean(closes[i - period + 1 : i + 1]))
    return result


# ──────────────────────────────────────────────────────────────────────────────
# Signal detection
# ──────────────────────────────────────────────────────────────────────────────

def detect_signal(
    closes: np.ndarray,
    highs:  np.ndarray,
    lows:   np.ndarray,
) -> tuple[str, float, np.ndarray, np.ndarray]:
    """
    Returns:
        signal    : "buy" | "sell" | "none"
        atr_value : current ATR (last bar)
        kalman    : full kalman array
        sma       : full sma array

    Signal rules:
        • Kalman rising (green)  → allowed to BUY
        • Kalman falling (red)   → allowed to SELL
        • BUY  trigger: SMA crosses Kalman from below (prev SMA < prev K, now SMA > K)
        • SELL trigger: SMA crosses Kalman from above (prev SMA > prev K, now SMA < K)
    """
    kalman = calc_kalman(closes, highs, lows,
                         KALMAN_ADAPT_LEN, KALMAN_VOL_TYPE,
                         KALMAN_R_MULT, KALMAN_Q_MULT)
    sma    = calc_sma(closes, SMA_PERIOD)
    atr    = calc_atr(highs, lows, closes, ATR_PERIOD)

    # Need at least 3 valid bars
    # Find last two fully formed (closed) bars: indices [-2] and [-3]
    # (index [-1] is the currently forming bar — we use [-2] as "last closed")
    idx_now  = len(closes) - 2   # last closed bar
    idx_prev = len(closes) - 3   # bar before that

    if idx_prev < 0:
        return "none", 0.0, kalman, sma

    k_now   = kalman[idx_now]
    k_prev  = kalman[idx_prev]
    s_now   = sma[idx_now]
    s_prev  = sma[idx_prev]
    atr_val = atr[idx_now]

    if any(math.isnan(x) for x in [k_now, k_prev, s_now, s_prev, atr_val]):
        return "none", 0.0, kalman, sma

    # Kalman direction
    kalman_rising  = k_now > k_prev
    kalman_falling = k_now < k_prev

    # Crossover detection
    sma_crossed_above = (s_prev < k_prev) and (s_now >= k_now)   # SMA ↑ through Kalman
    sma_crossed_below = (s_prev > k_prev) and (s_now <= k_now)   # SMA ↓ through Kalman

    if sma_crossed_above and kalman_rising:
        return "buy", float(atr_val), kalman, sma

    if sma_crossed_below and kalman_falling:
        return "sell", float(atr_val), kalman, sma

    return "none", float(atr_val), kalman, sma


# ──────────────────────────────────────────────────────────────────────────────
# MT5 data fetching
# ──────────────────────────────────────────────────────────────────────────────

BARS_NEEDED = max(KALMAN_ADAPT_LEN, SMA_PERIOD, ATR_PERIOD) * 4 + 10

def fetch_rates(symbol: str, tf: str, count: int = BARS_NEEDED) -> Optional[np.ndarray]:
    """Return structured array of OHLCV bars (newest last). Returns None on failure."""
    rates = mt5.copy_rates_from_pos(symbol, tf_const(tf), 0, count)
    if rates is None or len(rates) < max(KALMAN_ADAPT_LEN, SMA_PERIOD, ATR_PERIOD) + 3:
        return None
    return rates


def last_closed_bar_time(symbol: str, tf: str) -> Optional[int]:
    """Unix timestamp of the most recently CLOSED bar."""
    rates = mt5.copy_rates_from_pos(symbol, tf_const(tf), 0, 3)
    if rates is None or len(rates) < 2:
        return None
    return int(rates[-2]["time"])


# ──────────────────────────────────────────────────────────────────────────────
# Lot sizing
# ──────────────────────────────────────────────────────────────────────────────

def compute_lot(symbol: str, sl_price_distance: float) -> float:
    """
    Risk-based lot sizing:
        lot = (balance × RISK_PER_POSITION_PCT) / (sl_distance × tick_value / tick_size)
    Falls back to FALLBACK_LOT on any error.
    """
    try:
        acc  = mt5.account_info()
        info = mt5.symbol_info(symbol)
        if acc is None or info is None:
            raise ValueError("No account/symbol info")

        balance   = float(acc.balance)
        tick_val  = float(info.trade_tick_value)
        tick_size = float(info.trade_tick_size)

        if sl_price_distance <= 0 or tick_size <= 0 or tick_val <= 0:
            raise ValueError("Invalid SL distance or tick values")

        risk_amount = balance * RISK_PER_POSITION_PCT
        lot_raw     = risk_amount / (sl_price_distance / tick_size * tick_val)
        lot         = max(info.volume_min,
                          round(lot_raw / info.volume_step) * info.volume_step)
        lot         = min(lot, info.volume_max)
        return round(lot, 2)

    except Exception as exc:
        log(f"[lot_sizing] Fallback to {FALLBACK_LOT}: {exc}")
        return FALLBACK_LOT


# ──────────────────────────────────────────────────────────────────────────────
# Spread check
# ──────────────────────────────────────────────────────────────────────────────

def spread_ok(symbol: str) -> bool:
    info = mt5.symbol_info(symbol)
    if info is None:
        return False
    return info.spread <= MAX_SPREAD_POINTS


# ──────────────────────────────────────────────────────────────────────────────
# Order execution
# ──────────────────────────────────────────────────────────────────────────────

def place_order(
    symbol: str,
    side: str,         # "buy" or "sell"
    lot:   float,
    sl:    float,
    tp:    float,
    comment: str,
) -> Optional[int]:
    """
    Send a market order to MT5 with hard SL and TP.
    Returns the position ticket on success, None on failure.
    """
    info = mt5.symbol_info(symbol)
    tick = mt5.symbol_info_tick(symbol)
    if info is None or tick is None:
        log(f"[order] Cannot fetch symbol/tick info for {symbol}")
        return None

    digits = info.digits
    order_type = mt5.ORDER_TYPE_BUY if side == "buy" else mt5.ORDER_TYPE_SELL
    price      = tick.ask if side == "buy" else tick.bid

    req = {
        "action":        mt5.TRADE_ACTION_DEAL,
        "symbol":        symbol,
        "volume":        lot,
        "type":          order_type,
        "price":         round(price, digits),
        "sl":            round(sl,    digits),
        "tp":            round(tp,    digits) if tp else 0.0,
        "deviation":     DEVIATION_POINTS,
        "magic":         MAGIC,
        "comment":       comment[:31],          # MT5 max comment length
        "type_filling":  mt5.ORDER_FILLING_IOC,
    }

    res = mt5.order_send(req)
    if res is None:
        log(f"[order] order_send() returned None: {mt5.last_error()}")
        return None
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        log(f"[order] order_send() failed: retcode={res.retcode} comment={res.comment}")
        return None

    log(
        f"[order] ✅ Placed {side.upper()} on {symbol} | "
        f"ticket={res.order}  lot={lot}  price={round(price,digits)}  "
        f"SL={round(sl,digits)}  TP={round(tp,digits) if tp else 'none'}  "
        f"comment={comment!r}"
    )
    return int(res.order)


def modify_sltp(symbol: str, ticket: int, new_sl: float, new_tp: float) -> bool:
    """Send a SLTP modification order to MT5."""
    info = mt5.symbol_info(symbol)
    if info is None:
        return False
    digits = info.digits
    req = {
        "action":   mt5.TRADE_ACTION_SLTP,
        "symbol":   symbol,
        "position": ticket,
        "sl":       round(new_sl, digits),
        "tp":       round(new_tp, digits) if new_tp else 0.0,
        "magic":    MAGIC,
    }
    res = mt5.order_send(req)
    if res is None or res.retcode != mt5.TRADE_RETCODE_DONE:
        log(f"[modify] Failed ticket={ticket}: {mt5.last_error()}")
        return False
    return True


# ──────────────────────────────────────────────────────────────────────────────
# Positions
# ──────────────────────────────────────────────────────────────────────────────

def get_positions(symbol: str) -> list[dict]:
    """Return all open positions for this symbol and MAGIC number."""
    raw = mt5.positions_get(symbol=symbol)
    if raw is None:
        return []
    out = []
    for p in raw:
        if int(p.magic) != MAGIC:
            continue
        out.append({
            "ticket":     int(p.ticket),
            "side":       "buy" if p.type == mt5.POSITION_TYPE_BUY else "sell",
            "volume":     float(p.volume),
            "price_open": float(p.price_open),
            "sl":         float(p.sl),
            "tp":         float(p.tp),
            "profit":     float(p.profit),
            "comment":    str(p.comment or ""),
            "time":       int(p.time),
        })
    return out


# ──────────────────────────────────────────────────────────────────────────────
# Trade report (CSV)
# ──────────────────────────────────────────────────────────────────────────────
# Layout:
#   ticket | entry_time | exit_time | side | timeframe | sl | tp | pnl
#
# Workflow:
#   • On OPEN  : write a row with entry fields; exit_time/pnl = "" (pending)
#   • On CLOSE : update that row in-place with exit_time and pnl
# ──────────────────────────────────────────────────────────────────────────────

REPORT_COLUMNS = [
    "ticket", "entry_time", "exit_time", "side", "timeframe", "sl", "tp", "pnl"
]


def _ensure_report() -> None:
    if not REPORT_ENABLED:
        return
    if not os.path.exists(REPORT_PATH):
        with open(REPORT_PATH, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=REPORT_COLUMNS)
            writer.writeheader()
        log(f"[report] Created trade report: {REPORT_PATH}")


def _read_report_rows() -> list[dict]:
    if not os.path.exists(REPORT_PATH):
        return []
    with open(REPORT_PATH, "r", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _write_report_rows(rows: list[dict]) -> None:
    with open(REPORT_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=REPORT_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def report_open(ticket: int, side: str, tf: str, sl: float, tp: float) -> None:
    """Add a new row when a trade is opened."""
    if not REPORT_ENABLED:
        return
    _ensure_report()
    row = {
        "ticket":     str(ticket),
        "entry_time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "exit_time":  "",
        "side":       side,
        "timeframe":  tf,
        "sl":         f"{sl:.5f}",
        "tp":         f"{tp:.5f}" if tp else "",
        "pnl":        "",
    }
    with open(REPORT_PATH, "a", newline="", encoding="utf-8") as f:
        csv.DictWriter(f, fieldnames=REPORT_COLUMNS).writerow(row)
    log(f"[report] Logged OPEN  ticket={ticket}  {side}  TF={tf}  SL={sl:.5f}  TP={tp:.5f if tp else 0}")


def report_close(ticket: int, pnl: float) -> None:
    """Fill in exit_time and pnl for a previously opened trade row."""
    if not REPORT_ENABLED:
        return
    rows = _read_report_rows()
    updated = False
    exit_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    for row in rows:
        if str(row["ticket"]) == str(ticket) and row["exit_time"] == "":
            row["exit_time"] = exit_time
            row["pnl"]       = f"{pnl:+.2f}"
            updated = True
            break
    if updated:
        _write_report_rows(rows)
        log(f"[report] Logged CLOSE ticket={ticket}  pnl={pnl:+.2f}")
    else:
        log(f"[report] WARN: Could not find open row for ticket={ticket} to close")


# ──────────────────────────────────────────────────────────────────────────────
# Open trades state (JSON — survives restarts)
# ──────────────────────────────────────────────────────────────────────────────

def _load_state() -> dict:
    try:
        if os.path.exists(STATE_PATH):
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                return json.load(f) or {}
    except Exception:
        pass
    return {"open_trades": {}}


def _save_state(st: dict) -> None:
    try:
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=2)
    except Exception as exc:
        log(f"[state] Cannot save state: {exc}")


def track_open(ticket: int, side: str, tf: str, sl: float, tp: float,
               lot: float, label: str) -> None:
    """Store open position metadata in the JSON state file."""
    st = _load_state()
    st.setdefault("open_trades", {})[str(ticket)] = {
        "ticket":     ticket,
        "side":       side,
        "timeframe":  tf,
        "sl":         sl,
        "tp":         tp,
        "lot":        lot,
        "label":      label,   # "A" (fixed TP) or "B" (trailing)
        "opened_at":  datetime.now(timezone.utc).isoformat(),
    }
    _save_state(st)


def forget_ticket(ticket: int) -> None:
    """Remove a ticket from the open trades state."""
    st = _load_state()
    st.setdefault("open_trades", {}).pop(str(ticket), None)
    _save_state(st)


def get_tracked() -> dict:
    return _load_state().get("open_trades", {})


# ──────────────────────────────────────────────────────────────────────────────
# Closed-trade PnL lookup via MT5 deal history
# ──────────────────────────────────────────────────────────────────────────────

def get_closed_pnl(ticket: int) -> Optional[float]:
    """Return net PnL (profit + swap + commission) for a closed position ticket."""
    utc_to   = datetime.now(timezone.utc)
    utc_from = utc_to - timedelta(days=HISTORY_DAYS_BACK)
    deals = mt5.history_deals_get(utc_from, utc_to)
    if deals is None:
        return None
    net = 0.0
    found = False
    for d in deals:
        pid = getattr(d, "position_id", None) or getattr(d, "position", None)
        if pid is not None and int(pid) == ticket:
            net   += float(getattr(d, "profit",     0.0) or 0.0)
            net   += float(getattr(d, "swap",       0.0) or 0.0)
            net   += float(getattr(d, "commission", 0.0) or 0.0)
            found  = True
    return net if found else None


# ──────────────────────────────────────────────────────────────────────────────
# Reconcile closed positions
# ──────────────────────────────────────────────────────────────────────────────

def reconcile_closed(symbol: str, current_positions: list[dict]) -> None:
    """
    Check if any tracked tickets are no longer in the open position list.
    If so, look up their PnL in deal history and write the close row in the report.
    """
    tracked        = get_tracked()
    open_tickets   = {p["ticket"] for p in current_positions}
    closed_tickets = [int(tk) for tk in tracked if int(tk) not in open_tickets]

    for ticket in sorted(closed_tickets):
        pnl = get_closed_pnl(ticket)
        if pnl is None:
            log(f"[reconcile] History not ready for closed ticket={ticket}, will retry next loop.")
            continue
        report_close(ticket, pnl)
        forget_ticket(ticket)
        log(f"[reconcile] Position closed: ticket={ticket}  pnl={pnl:+.2f}")


# ──────────────────────────────────────────────────────────────────────────────
# Trailing SL management (Position B)
# ──────────────────────────────────────────────────────────────────────────────

def update_trailing_sl(symbol: str, positions: list[dict], atr_by_tf: dict[str, float]) -> None:
    """
    For every open position labelled "B" (trailing), tighten the SL if price
    has moved far enough in our favour.

    Uses the ATR of the position's own timeframe to compute the trail distance.
    """
    tracked = get_tracked()
    info    = mt5.symbol_info(symbol)
    tick    = mt5.symbol_info_tick(symbol)
    if info is None or tick is None:
        return

    point  = info.point
    digits = info.digits

    for pos in positions:
        ticket = pos["ticket"]
        rec    = tracked.get(str(ticket))
        if rec is None or rec.get("label") != "B":
            continue

        side    = pos["side"]
        cur_sl  = pos["sl"]
        tf      = rec.get("timeframe", "1h")
        atr_val = atr_by_tf.get(tf, 0.0)

        if atr_val <= 0:
            continue

        price_now  = tick.bid if side == "buy" else tick.ask
        trail_dist = TRAIL_ATR_MULT * atr_val

        if side == "buy":
            target_sl = price_now - trail_dist
            should_tighten = (
                target_sl > cur_sl + MIN_SL_BUMP_POINTS * point
                and target_sl < price_now
            )
        else:
            target_sl = price_now + trail_dist
            should_tighten = (
                target_sl < cur_sl - MIN_SL_BUMP_POINTS * point
                and target_sl > price_now
            )

        if not should_tighten:
            continue

        ok = modify_sltp(symbol, ticket, new_sl=target_sl, new_tp=0.0)
        if ok:
            log(
                f"[trail] Tightened SL ticket={ticket}  {side.upper()}  "
                f"TF={tf}  new_SL={round(target_sl, digits)}  "
                f"(was {round(cur_sl, digits)})  ATR={atr_val:.5f}"
            )
            # Update tracked SL
            tracked[str(ticket)]["sl"] = target_sl
            st = _load_state()
            st.setdefault("open_trades", {})[str(ticket)] = tracked[str(ticket)]
            _save_state(st)


# ──────────────────────────────────────────────────────────────────────────────
# Open dual positions on a signal
# ──────────────────────────────────────────────────────────────────────────────

def open_dual_positions(symbol: str, side: str, atr_val: float, tf: str) -> None:
    """
    Open two positions on a signal:

        A — fixed SL + fixed TP (TP1_ATR_MULT × ATR)
        B — fixed SL + trailing SL (no fixed TP; SL follows price)

    Both positions are sized to risk RISK_PER_POSITION_PCT of balance.
    Hard SL and TP (for A) are sent directly to MT5.
    """
    info = mt5.symbol_info(symbol)
    tick = mt5.symbol_info_tick(symbol)
    if info is None or tick is None:
        log(f"[open] Cannot fetch symbol info for {symbol}")
        return

    digits    = info.digits
    price_now = tick.ask if side == "buy" else tick.bid

    sl_dist = SL_ATR_MULT  * atr_val
    tp1_dist = TP1_ATR_MULT * atr_val

    if side == "buy":
        sl_price  = price_now - sl_dist
        tp_price  = price_now + tp1_dist
    else:
        sl_price  = price_now + sl_dist
        tp_price  = price_now - tp1_dist

    sl_price = round(sl_price, digits)
    tp_price = round(tp_price, digits)

    lot = compute_lot(symbol, sl_dist)

    if not spread_ok(symbol):
        log(f"[open] Spread too wide — skipping entry on {tf}")
        return

    log(
        f"[open] Signal {side.upper()} on {tf} | "
        f"price={round(price_now,digits)}  SL={sl_price}  "
        f"TP={tp_price}  trail_SL_initial={sl_price}  "
        f"ATR={atr_val:.5f}  lot×2={lot}"
    )

    # ── Position A: fixed TP ──────────────────────────────────────────────────
    ticket_a = place_order(
        symbol, side, lot,
        sl=sl_price, tp=tp_price,
        comment=f"KS_{tf}_A",
    )
    if ticket_a:
        track_open(ticket_a, side, tf, sl_price, tp_price, lot, label="A")
        report_open(ticket_a, side, tf, sl_price, tp_price)

    # ── Position B: trailing SL (no fixed TP) ────────────────────────────────
    ticket_b = place_order(
        symbol, side, lot,
        sl=sl_price, tp=0.0,
        comment=f"KS_{tf}_B",
    )
    if ticket_b:
        track_open(ticket_b, side, tf, sl_price, 0.0, lot, label="B")
        report_open(ticket_b, side, tf, sl_price, 0.0)


# ──────────────────────────────────────────────────────────────────────────────
# Candle-change detection
# ──────────────────────────────────────────────────────────────────────────────

def wait_for_new_candle(
    symbol: str,
    active_tfs: list[str],
    prev_bar_times: dict[str, Optional[int]],
) -> list[str]:
    """
    Poll until at least one active timeframe shows a new closed bar.
    Returns the list of TFs that have a new candle.
    """
    log(f"[candle] Waiting for new closed bar on: {active_tfs} …")
    start = time.time()

    while True:
        time.sleep(POLL_INTERVAL_SEC)
        new_tfs = []
        for tf in active_tfs:
            cur = last_closed_bar_time(symbol, tf)
            prev = prev_bar_times.get(tf)
            if cur and prev and cur > prev:
                new_tfs.append(tf)
        if new_tfs:
            log(f"[candle] New closed bar(s) detected: {new_tfs}")
            return new_tfs
        if (time.time() - start) >= MAX_CANDLE_WAIT_SEC:
            log(f"[candle] Timeout after {MAX_CANDLE_WAIT_SEC}s — proceeding anyway.")
            return active_tfs  # Process all to be safe


# ──────────────────────────────────────────────────────────────────────────────
# Main loop
# ──────────────────────────────────────────────────────────────────────────────

def main() -> None:
    log("=" * 70)
    log("Kalman + SMA Crossover Strategy — Starting")
    log("=" * 70)

    # Validate config
    active_tfs = [tf for tf, enabled in TIMEFRAME_ENABLED.items() if enabled]
    if not active_tfs:
        log("FATAL: No timeframes enabled in config.py. Exiting.")
        sys.exit(1)

    log(f"Symbol          : {SYMBOL}")
    log(f"Active TFs      : {active_tfs}")
    log(f"Kalman params   : adapt_len={KALMAN_ADAPT_LEN}  vol={KALMAN_VOL_TYPE}  R×={KALMAN_R_MULT}  Q×={KALMAN_Q_MULT}")
    log(f"SMA period      : {SMA_PERIOD}")
    log(f"ATR period      : {ATR_PERIOD}")
    log(f"SL ATR mult     : {SL_ATR_MULT}×  TP1 ATR mult: {TP1_ATR_MULT}×  Trail ATR mult: {TRAIL_ATR_MULT}×")
    log(f"Risk per pos    : {RISK_PER_POSITION_PCT*100:.1f}% of balance")
    log(f"Report file     : {REPORT_PATH}")
    log("=" * 70)

    # Connect to MT5
    mt5_connect()

    # Prepare report
    _ensure_report()

    # Initialise last-bar timestamps so we don't fire on startup
    prev_bar_times: dict[str, Optional[int]] = {}
    for tf in active_tfs:
        prev_bar_times[tf] = last_closed_bar_time(SYMBOL, tf)
        log(f"[init] TF={tf}  last closed bar = {prev_bar_times[tf]}")

    log("Entering main loop …")

    while True:
        try:
            # ── Wait for any new candle ───────────────────────────────────────
            triggered_tfs = wait_for_new_candle(SYMBOL, active_tfs, prev_bar_times)

            # Update timestamps
            for tf in triggered_tfs:
                prev_bar_times[tf] = last_closed_bar_time(SYMBOL, tf)

            # ── Fetch current open positions ──────────────────────────────────
            positions = get_positions(SYMBOL)
            log(
                f"[loop] Open positions: {len(positions)} "
                f"(buy={sum(1 for p in positions if p['side']=='buy')}, "
                f"sell={sum(1 for p in positions if p['side']=='sell')})"
            )

            # ── Reconcile any closed trades ───────────────────────────────────
            reconcile_closed(SYMBOL, positions)

            # ── Compute ATR for each active TF (for trailing SL) ─────────────
            atr_by_tf: dict[str, float] = {}
            for tf in active_tfs:
                rates = fetch_rates(SYMBOL, tf)
                if rates is None:
                    log(f"[atr] Not enough data for TF={tf}, skipping.")
                    continue
                highs  = rates["high"].astype(float)
                lows   = rates["low"].astype(float)
                closes = rates["close"].astype(float)
                atr_arr = calc_atr(highs, lows, closes, ATR_PERIOD)
                atr_val = float(atr_arr[-2]) if not math.isnan(atr_arr[-2]) else 0.0
                atr_by_tf[tf] = atr_val

            # ── Update trailing SL for Position-B trades ──────────────────────
            if positions:
                log("[trail] Checking trailing SL for open positions …")
                update_trailing_sl(SYMBOL, positions, atr_by_tf)

            # ── Check signals on triggered timeframes only ────────────────────
            for tf in triggered_tfs:
                log(f"[signal] Evaluating TF={tf} …")

                rates = fetch_rates(SYMBOL, tf)
                if rates is None:
                    log(f"[signal] Insufficient data for TF={tf}, skipping.")
                    continue

                highs  = rates["high"].astype(float)
                lows   = rates["low"].astype(float)
                closes = rates["close"].astype(float)

                signal, atr_val, kalman, sma = detect_signal(closes, highs, lows)

                # Log indicator state for the last closed bar
                idx = len(closes) - 2
                k_val = kalman[idx] if not math.isnan(kalman[idx]) else float("nan")
                s_val = sma[idx]    if not math.isnan(sma[idx])    else float("nan")
                k_dir = (
                    "GREEN↑" if kalman[idx] > kalman[idx-1] else "RED↓"
                ) if idx > 0 and not math.isnan(kalman[idx-1]) else "n/a"

                log(
                    f"[signal] TF={tf}  Kalman={k_val:.5f} ({k_dir})  "
                    f"SMA={s_val:.5f}  ATR={atr_val:.5f}  → signal={signal.upper()}"
                )

                if signal == "none" or atr_val <= 0:
                    log(f"[signal] No actionable signal on TF={tf}.")
                    continue

                # ── Check if we already have a position from this TF & side ──
                existing_sides = {
                    get_tracked().get(str(p["ticket"]), {}).get("timeframe"): p["side"]
                    for p in positions
                }
                # More precise: count by (tf, side)
                same_tf_same_side = any(
                    get_tracked().get(str(p["ticket"]), {}).get("timeframe") == tf
                    and p["side"] == signal
                    for p in positions
                )

                if same_tf_same_side:
                    log(
                        f"[signal] Already have a {signal.upper()} position on TF={tf} "
                        f"— holding, not opening duplicate."
                    )
                    continue

                log(
                    f"[signal] *** ENTRY SIGNAL {signal.upper()} on TF={tf} ***  "
                    f"Opening 2 positions (A=fixed TP, B=trailing SL)"
                )
                open_dual_positions(SYMBOL, signal, atr_val, tf)

            # Refresh positions after potential new orders
            positions = get_positions(SYMBOL)
            reconcile_closed(SYMBOL, positions)

        except KeyboardInterrupt:
            log("Interrupted by user.")
            break
        except Exception as exc:
            log(f"[error] Unhandled exception in main loop: {exc}")
            import traceback
            traceback.print_exc()
            log("Recovering in 10 seconds …")
            time.sleep(10)

    mt5_disconnect()
    log("Strategy stopped.")


if __name__ == "__main__":
    main()
