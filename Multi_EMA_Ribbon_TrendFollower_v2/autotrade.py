#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
orchestrator_signal.py — Orchestrator for justchart.py (MA/Bollinger/ATR strategy)

Rules this file enforces:

  - Do NOT close positions on neutral signals.
  - Close ONLY if: (a) SL is hit (handled by broker), or (b) RSI exit triggers (if enabled),
    or (c) an opposite signal appears AND we are NOT in range (then reverse).
  - Never open (or reverse into) a new position while in range; if already in a
    position during range → HOLD.

Loop:

  1) Run justchart.py → XAUUSD_signal.json
  2) Read signal (side, is_range_zone, sl/sl_initial, sl_method, trail, exit.rsi,
     interval, tp/manual_rr/rr_value, range_just_ended, entry_trigger, etc.)
  3) Reconcile with the rules above
  4) Manage SL/TP based on Bollinger + ATR rules
  5) Wait until ANY of (trigger TF, trailing TF, RSI TF) prints a new CLOSED
     candle → repeat

This version:

  - Implements your MA/Bollinger/ATR strategy.
  - SL is static with ATR*1.2 base and custom minimum distances + trig3 rules.
  - TP is tied to Bollinger bands and updated at each loop (within trading hours),
    with a 250-pip max distance and a fallback TP at 1.8*ATR.
  - Trading hours restriction (08:30–19:30 Tehran) can be toggled on/off via
    RESTRICT_TRADING_HOURS at the top of the file.
"""

import os, sys, time, json, platform, subprocess, signal
from datetime import datetime, timezone, timedelta, time as dt_time
from typing import Optional
import MetaTrader5 as mt5

from mt5_bootstrap import mt5_bootstrap

# ========= Config =========

SYMBOL              = "XAUUSD"
SIGNAL_JSON         = f"{SYMBOL}_signal.json"
JUSTCHART_PY        = "justchart.py"

# Execution guardrails
MAX_SPREAD_POINTS   = 300
DEVIATION_POINTS    = 80
VOLUME_LOTS         = 0.1      # lot size for new positions
MAGIC               = 40615

# Timeouts
JUSTCHART_TIMEOUT_S = 600

# Wait fallback if interval invalid
WAIT_TF_FALLBACK    = "M1"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.environ["MT5_PATH"] = r"C:\MT5_C\terminal64.exe"

# Trailing behavior tuning (still used if you ever set sl_method=atr_trailing)
MIN_SL_BUMP_POINTS  = 10   # don't spam modify unless SL can tighten by >= this many points

# ========= Strategy-specific parameters =========
# NOTE: "pips" here means price_diff / point.

# SL
SL_ATR_MULTIPLIER      = 1.2   # ATR*1.2 base for SL
SL_MIN_DIST_PIPS       = 120   # if SL distance < 120 pips → set to 120 pips
TRIG3_EXTRA_SL_PIPS    = 120   # for trig3: SL 120 pips beyond MA5/MA6

# TP / Bollinger distance
BOLLINGER_DIST         = 0.0   # "bollingerdist" in ATR units; 0=exact band, 0.5=0.5*ATR inside band
MAX_TP_DISTANCE_PIPS   = 250   # if band-based TP > 250 pips away → use ATR RR instead
TP_ATR_MULTIPLIER      = 1.8   # TP distance = 1.8*ATR when capped

# ========= Time / Session =========

# Toggle: whether to restrict by Tehran trading hours
RESTRICT_TRADING_HOURS = False   # <— set to False for 24/7 trading

# Tehran is UTC+3:30 (no DST currently)
TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
SESSION_START = dt_time(8, 30)   # 08:30
SESSION_END   = dt_time(19, 30)  # 19:30

def is_within_trading_hours() -> bool:
    """
    Return True iff current time in Tehran is between 08:30 and 19:30
    (inclusive of endpoints).
    """
    now_utc_dt = datetime.now(timezone.utc)
    now_tehran = now_utc_dt.astimezone(TEHRAN_TZ)
    t = now_tehran.time()
    return SESSION_START <= t <= SESSION_END

# ========= Utilities =========

def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()

def tf_payload_to_mt5(interval_payload: str):
    s = (interval_payload or "").strip().lower()
    return {
        "1m": mt5.TIMEFRAME_M1, "m1": mt5.TIMEFRAME_M1,
        "5m": mt5.TIMEFRAME_M5, "m5": mt5.TIMEFRAME_M5,
        "15m": mt5.TIMEFRAME_M15, "m15": mt5.TIMEFRAME_M15,
        "1h":  mt5.TIMEFRAME_H1,  "h1":  mt5.TIMEFRAME_H1,
        "2h":  mt5.TIMEFRAME_H2,  "h2":  mt5.TIMEFRAME_H2,
        "4h":  mt5.TIMEFRAME_H4,  "h4":  mt5.TIMEFRAME_H4,
        "1d":  mt5.TIMEFRAME_D1,  "d1":  mt5.TIMEFRAME_D1,
    }.get(s, None)

def tf_payload_seconds(interval_payload: str) -> int:
    s = (interval_payload or "").strip().lower()
    return {
        "1m": 60, "m1": 60, "5m": 300, "m5": 300, "15m": 900, "m15": 900,
        "1h": 3600, "h1": 3600, "2h": 7200, "h2": 7200, "4h": 14400, "h4": 14400,
        "1d": 86400, "d1": 86400,
    }.get(s, 300)

def last_closed_bar_time(symbol: str, tf_const):
    rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, 3)
    if rates is None or len(rates) < 2:
        return None
    return int(rates[-2]["time"])

def wait_until_any_new_candle(symbol: str, tf_map: dict[str, int],
                              max_wait_sec: int | None = None, poll_sec: int = 2):
    start = time.time()
    if max_wait_sec is None:
        max_wait_sec = 900  # 15m default
    prev = {k: last_closed_bar_time(symbol, v) for k, v in tf_map.items()}
    print(f"[{now_utc()}] Waiting for next candle on ANY of: {list(tf_map.keys())} ...")

    while True:
        time.sleep(poll_sec)
        for k, v in tf_map.items():
            cur = last_closed_bar_time(symbol, v)
            if cur and prev.get(k) and cur > prev[k]:
                print(f"[{now_utc()}] New {k.upper()} candle detected at {datetime.fromtimestamp(cur, timezone.utc)}.")
                return k
        if (time.time() - start) >= max_wait_sec:
            print(f"[{now_utc()}] No new candle in {int(max_wait_sec/60)}m — proceeding.")
            return None

def run_script(pyfile: str, args: list[str] | None = None, timeout: int = 600):
    args = args or []
    cmd = [sys.executable, os.path.join(BASE_DIR, pyfile), *args]
    print(f"[{now_utc()}] Running: {' '.join(cmd)}")
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    creationflags = 0
    if platform.system() == "Windows":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP
    p = subprocess.Popen(
        cmd,
        cwd=BASE_DIR,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
    )
    try:
        out, err = p.communicate(timeout=timeout)
        rc = p.returncode
        print(f"[{now_utc()}] {pyfile} exit={rc}")
        if out:
            print("----- stdout -----")
            print(out.strip())
            print("------------------")
        if err:
            print("----- stderr -----")
            print(err.strip())
            print("------------------")
        return (rc, False, out, err)
    except subprocess.TimeoutExpired:
        print(f"[{now_utc()}] TIMEOUT: {pyfile} exceeded {timeout}s. Terminating…")
        if platform.system() == "Windows":
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(p.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:
                p.kill()
        else:
            try:
                os.killpg(os.getpgid(p.pid), signal.SIGKILL)
            except Exception:
                p.kill()
        return (-9, True, "", "timeout")

# ========= MT5 helpers =========

def resolve_symbol(base: str) -> str:
    s = mt5.symbol_info(base)
    if s and (s.visible or mt5.symbol_select(base, True)):
        return base
    cands = mt5.symbols_get()
    if not cands:
        raise RuntimeError("No symbols available from terminal. Is the account connected?")
    for sym in cands:
        name = sym.name
        if name.upper().startswith(base.upper()):
            if sym.visible or mt5.symbol_select(name, True):
                return name
    raise RuntimeError(f"No visible symbol matching '{base}'. Add it in Market Watch or check broker suffix.")

def get_current_position_details(symbol: str) -> dict:
    positions = mt5.positions_get(symbol=symbol)
    if positions is None or len(positions) == 0:
        return {
            "side": "none",
            "ticket": None,
            "volume": 0.0,
            "sl": 0.0,
            "tp": 0.0,
            "price_open": 0.0,
            "comment": "",
        }
    pos = positions[0]
    side = "long" if pos.type == mt5.POSITION_TYPE_BUY else ("short" if pos.type == mt5.POSITION_TYPE_SELL else "none")
    return {
        "side": side,
        "ticket": pos.ticket,
        "volume": pos.volume,
        "sl": pos.sl,
        "tp": pos.tp,
        "price_open": pos.price_open,
        "comment": pos.comment or "",
    }

def close_position(symbol: str, ticket: int, side: str, volume: float) -> bool:
    print(f"[{now_utc()}] Attempting to close {side} position, ticket={ticket}...")
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        print(f"[{now_utc()}] WARN: Could not get tick to close {ticket}. MT5 error: {mt5.last_error()}")
        return False
    price = tick.bid if side == "long" else tick.ask
    req_type = mt5.ORDER_TYPE_SELL if side == "long" else mt5.ORDER_TYPE_BUY
    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": float(volume),
        "type": req_type,
        "position": ticket,
        "price": price,
        "deviation": DEVIATION_POINTS,
        "magic": MAGIC,
        "comment": f"auto:close {ticket}",
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    res = mt5.order_send(req)
    if res is None:
        print(f"[{now_utc()}] ERROR closing {ticket}: order_send() None. Error: {mt5.last_error()}")
        return False
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        print(f"[{now_utc()}] ERROR closing {ticket}: retcode={res.retcode}, Comment={res.comment}")
        return False
    print(f"[{now_utc()}] Position {ticket} close order sent successfully.")
    return True

def place_market_order(symbol: str, side: str, sl: float, tp: float = 0.0, entry_trigger: str = "none"):
    info = mt5.symbol_info(symbol)
    if info is None:
        raise RuntimeError("mt5.symbol_info() returned None")
    point  = info.point
    digits = info.digits
    tick   = mt5.symbol_info_tick(symbol)
    if tick is None:
        raise RuntimeError("mt5.symbol_info_tick() returned None")
    spread_points = int(abs(tick.ask - tick.bid) / point)
    if spread_points > MAX_SPREAD_POINTS:
        raise RuntimeError(f"Spread too wide: {spread_points} > {MAX_SPREAD_POINTS}")

    sl_rounded = round(float(sl), digits) if sl else 0.0
    tp_rounded = round(float(tp or 0.0), digits)
    price = tick.ask if side == "long" else tick.bid

    # Include entry_trigger in comment so we can detect trig3 later from the position
    safe_trigger = (entry_trigger or "none").lower()
    comment = f"auto:{symbol}:{safe_trigger}"

    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": float(VOLUME_LOTS),
        "type": mt5.ORDER_TYPE_BUY if side == "long" else mt5.ORDER_TYPE_SELL,
        "price": round(price, digits),
        "sl": sl_rounded,
        "tp": tp_rounded,
        "deviation": DEVIATION_POINTS,
        "magic": MAGIC,
        "comment": comment,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }

    res = mt5.order_send(req)
    if res is None:
        raise RuntimeError(f"order_send() returned None: {mt5.last_error()}")
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        raise RuntimeError(f"order_send() failed: retcode={res.retcode}, comment={res.comment}")
    print(f"[{now_utc()}] Order sent: ticket={res.order}, side={side}, sl={sl_rounded}, tp={tp_rounded}, trig={safe_trigger}")
    return res.order

def modify_position_sl(symbol: str, ticket: int, new_sl: float, keep_tp: float):
    info = mt5.symbol_info(symbol)
    if info is None:
        print(f"[{now_utc()}] modify_position_sl: symbol_info None")
        return False
    digits = info.digits
    req = {
        "action": mt5.TRADE_ACTION_SLTP,
        "symbol": symbol,
        "position": ticket,
        "sl": round(float(new_sl), digits),
        "tp": round(float(keep_tp or 0.0), digits),
        "magic": MAGIC,
        "comment": "auto:trail",
    }
    res = mt5.order_send(req)
    if res is None:
        print(f"[{now_utc()}] ERROR trail SL: order_send() None. Error: {mt5.last_error()}")
        return False
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        print(f"[{now_utc()}] ERROR trail SL: retcode={res.retcode}, comment={res.comment}")
        return False
    print(f"[{now_utc()}] Trailing SL modified -> {req['sl']}")
    return True

def _tfstr_to_const(tf_str: str):
    c = tf_payload_to_mt5(tf_str)
    if c is None:
        c = tf_payload_to_mt5(WAIT_TF_FALLBACK)
    return c

def _calc_atr_on_tf(symbol: str, tf_str: str, period: int) -> float:
    tfc = _tfstr_to_const(tf_str)
    rates = mt5.copy_rates_from_pos(symbol, tfc, 0, max(200, period*3))
    if rates is None or len(rates) < period+2:
        return 0.0
    import pandas as pd
    df = pd.DataFrame(rates)
    high_low   = df["high"] - df["low"]
    high_close = (df["high"] - df["close"].shift(1)).abs()
    low_close  = (df["low"]  - df["close"].shift(1)).abs()
    tr  = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    atr = tr.ewm(span=period, adjust=False).mean()
    return float(atr.iloc[-2])  # last closed bar

def _calc_rsi_on_tf(symbol: str, tf_str: str, period: int) -> tuple[float, float]:
    """
    Return (rsi_prev, rsi_curr) on the requested TF, both taken from CLOSED bars.
    rsi_curr is the RSI of the latest closed bar; rsi_prev is the one just before it.
    If not enough data, returns (nan, nan).
    """
    tfc = _tfstr_to_const(tf_str)
    rates = mt5.copy_rates_from_pos(symbol, tfc, 0, max(200, period*3))
    if rates is None or len(rates) < period+3:
        return (float("nan"), float("nan"))
    import pandas as pd, numpy as np
    df = pd.DataFrame(rates)
    close = pd.Series(df["close"])
    chg = close.diff().to_numpy()
    gains = chg.clip(min=0.0)
    losses = (-chg.clip(max=0.0))
    n = len(close)
    if n <= period:
        return (float("nan"), float("nan"))
    avg_gain = np.empty(n)
    avg_loss = np.empty(n)
    avg_gain[:] = np.nan
    avg_loss[:] = np.nan
    avg_gain[period] = np.nanmean(gains[1:period+1])
    avg_loss[period] = np.nanmean(losses[1:period+1])
    for i in range(period + 1, n):
        avg_gain[i] = (avg_gain[i-1] * (period - 1) + gains[i]) / period
        avg_loss[i] = (avg_loss[i-1] * (period - 1) + losses[i]) / period
    rs = avg_gain / avg_loss
    rsi = 100.0 - (100.0 / (1.0 + rs))
    # handle zero-loss edge cases
    if avg_loss[-1] == 0 and avg_gain[-1] > 0:
        rsi[-1] = 100.0
    if avg_loss[-1] == 0 and avg_gain[-1] == 0:
        rsi[-1] = 50.0

    if len(rsi) < 3:
        return (float("nan"), float("nan"))
    rsi_prev = float(rsi[-3])
    rsi_curr = float(rsi[-2])
    return (rsi_prev, rsi_curr)

def maybe_trail_position(symbol: str, pos: dict, trail_cfg: dict):
    """Old ATR trailing (kept for compatibility; normally unused in this strategy)."""
    if not trail_cfg or not trail_cfg.get("enabled", False):
        return
    side = pos["side"]
    if side not in {"long", "short"}:
        return
    tick = mt5.symbol_info_tick(symbol)
    info = mt5.symbol_info(symbol)
    if tick is None or info is None:
        return
    point  = info.point
    price  = tick.bid if side == "long" else tick.ask
    tf   = (trail_cfg.get("tf") or "m5").lower()
    per  = int(trail_cfg.get("atr_period", 14))
    mult = float(trail_cfg.get("atr_multiplier", 1.5))
    only_tighten = bool(trail_cfg.get("only_tighten", True))
    atr = _calc_atr_on_tf(symbol, tf, per)
    if atr <= 0:
        return
    trail_dist = atr * mult
    target_sl = (price - trail_dist) if side == "long" else (price + trail_dist)
    current_sl = float(pos.get("sl") or 0.0)
    keep_tp    = float(pos.get("tp") or 0.0)
    better = (target_sl > current_sl + MIN_SL_BUMP_POINTS*point) if side == "long" \
             else (target_sl < current_sl - MIN_SL_BUMP_POINTS*point)
    if only_tighten and not better:
        return
    if side == "long" and target_sl >= price:
        return
    if side == "short" and target_sl <= price:
        return
    modify_position_sl(symbol, pos["ticket"], target_sl, keep_tp)

def maybe_rsi_exit(symbol: str, pos: dict, rsi_cfg: dict) -> bool:
    """Hysteresis RSI exits (kept for compatibility; not active in this strategy)."""
    if not rsi_cfg or not rsi_cfg.get("enabled", False):
        return False
    side = pos["side"]
    if side not in {"long", "short"}:
        return False

    tf = (rsi_cfg.get("tf") or "m5").lower()
    per = int(rsi_cfg.get("period", 14))
    overbought = float(rsi_cfg.get("overbought", 80.0))
    oversold   = float(rsi_cfg.get("oversold", 20.0))

    rsi_prev, rsi_curr = _calc_rsi_on_tf(symbol, tf, per)
    if rsi_prev != rsi_prev or rsi_curr != rsi_curr:  # NaNs
        return False

    if side == "long" and (rsi_prev >= overbought and rsi_curr < overbought):
        print(f"[{now_utc()}] RSI hysteresis exit: long closed (RSI {rsi_prev:.2f}→{rsi_curr:.2f} crosses ↓ {overbought})")
        close_position(symbol, pos["ticket"], side, pos["volume"])
        return True

    if side == "short" and (rsi_prev <= oversold and rsi_curr > oversold):
        print(f"[{now_utc()}] RSI hysteresis exit: short closed (RSI {rsi_prev:.2f}→{rsi_curr:.2f} crosses ↑ {oversold})")
        close_position(symbol, pos["ticket"], side, pos["volume"])
        return True

    return False

def maybe_update_bollinger_tp(symbol: str, pos: dict, sig: dict):
    """
    Update SL & TP based on latest Bollinger bands + ATR + trigger rules.

    - SL stays static but is forced to:
        * be at least SL_MIN_DIST_PIPS away from entry
        * for trig3: 120 pips beyond MA5/MA6 as requested
    - TP is tied to Bollinger bands:
        * Long: upper - BOLLINGER_DIST * ATR
        * Short: lower + BOLLINGER_DIST * ATR
        * If band-based TP > MAX_TP_DISTANCE_PIPS away, use entry ± TP_ATR_MULTIPLIER * ATR
    """
    side = pos.get("side")
    if side not in {"long", "short"}:
        return

    info = mt5.symbol_info(symbol)
    if info is None:
        return
    point  = info.point
    digits = info.digits

    entry_price = float(pos.get("price_open") or 0.0)
    current_sl  = float(pos.get("sl") or 0.0)
    current_tp  = float(pos.get("tp") or 0.0)
    comment     = (pos.get("comment") or "").lower()

    # Indicators from last justchart signal
    atr_val = float(sig.get("atr", 0.0) or 0.0)
    bb      = sig.get("bollinger") or {}
    upper   = float(bb.get("upper", 0.0) or 0.0)
    lower   = float(bb.get("lower", 0.0) or 0.0)
    ma_dict = sig.get("ma") or {}

    if atr_val <= 0 or upper <= 0 or lower <= 0 or entry_price <= 0:
        return

    # --- SL adjustment ---
    min_dist_price = SL_MIN_DIST_PIPS * point

    new_sl = current_sl

    if side == "long":
        # Ensure minimum SL distance
        if current_sl <= 0 or (entry_price - current_sl) < min_dist_price:
            new_sl = entry_price - min_dist_price

        # Special rule for buy_trig3: SL must be 120 pips below MA5
        if "buy_trig3" in comment:
            ma5 = float(ma_dict.get("ma5", 0.0) or 0.0)
            if ma5 > 0:
                trig3_sl = ma5 - TRIG3_EXTRA_SL_PIPS * point
                if new_sl > trig3_sl:
                    new_sl = trig3_sl

    elif side == "short":
        if current_sl <= 0 or (current_sl - entry_price) < min_dist_price:
            new_sl = entry_price + min_dist_price

        # Special rule for sell_trig3: SL must be 120 pips above MA6
        if "sell_trig3" in comment:
            ma6 = float(ma_dict.get("ma6", 0.0) or 0.0)
            if ma6 > 0:
                trig3_sl = ma6 + TRIG3_EXTRA_SL_PIPS * point
                if new_sl < trig3_sl:
                    new_sl = trig3_sl

    # --- TP adjustment (Bollinger-based) ---
    if side == "long":
        base_tp = upper - BOLLINGER_DIST * atr_val
        if base_tp <= entry_price:
            base_tp = entry_price + TP_ATR_MULTIPLIER * atr_val
        dist_pips = (base_tp - entry_price) / point
        if dist_pips > MAX_TP_DISTANCE_PIPS:
            new_tp = entry_price + TP_ATR_MULTIPLIER * atr_val
        else:
            new_tp = base_tp
    else:  # short
        base_tp = lower + BOLLINGER_DIST * atr_val
        if base_tp >= entry_price:
            base_tp = entry_price - TP_ATR_MULTIPLIER * atr_val
        dist_pips = (entry_price - base_tp) / point
        if dist_pips > MAX_TP_DISTANCE_PIPS:
            new_tp = entry_price - TP_ATR_MULTIPLIER * atr_val
        else:
            new_tp = base_tp

    # Round
    new_sl_rounded = round(float(new_sl), digits) if new_sl else 0.0
    new_tp_rounded = round(float(new_tp), digits)

    # Avoid spamming small changes
    changed = False
    if new_sl_rounded and (current_sl <= 0 or abs(new_sl_rounded - current_sl) >= point):
        changed = True
    if abs(new_tp_rounded - current_tp) >= point:
        changed = True

    if not changed:
        return

    req = {
        "action": mt5.TRADE_ACTION_SLTP,
        "symbol": symbol,
        "position": pos["ticket"],
        "sl": new_sl_rounded,
        "tp": new_tp_rounded,
        "magic": MAGIC,
        "comment": "auto:bollinger_tp",
    }
    res = mt5.order_send(req)
    if res is None:
        print(f"[{now_utc()}] ERROR maybe_update_bollinger_tp: order_send() None. Error: {mt5.last_error()}")
        return
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        print(f"[{now_utc()}] ERROR maybe_update_bollinger_tp: retcode={res.retcode}, comment={res.comment}")
        return
    print(f"[{now_utc()}] Updated SL/TP via Bollinger: SL={new_sl_rounded}, TP={new_tp_rounded}")

# ========= Main loop =========

def main():
    print(f"[{now_utc()}] Orchestrator (strategy) starting for {SYMBOL}")
    mt5_bootstrap(SYMBOL, force_path=r"C:\MT5_C\terminal64.exe")

    TRADE_SYMBOL = resolve_symbol(SYMBOL)
    print(f"[{now_utc()}] Using symbol: {TRADE_SYMBOL}")

    tf_const_default = tf_payload_to_mt5(WAIT_TF_FALLBACK)
    if tf_const_default is None:
        print(f"FATAL: Invalid WAIT_TF_FALLBACK '{WAIT_TF_FALLBACK}'. Exiting.")
        return

    while True:
        try:
            # ---- Trading session guard (Tehran time, optional) ----
            if RESTRICT_TRADING_HOURS and (not is_within_trading_hours()):
                now_utc_dt = datetime.now(timezone.utc)
                now_tehran = now_utc_dt.astimezone(TEHRAN_TZ)
                print(
                    f"[{now_utc()}] Outside Tehran trading hours "
                    f"(Tehran now={now_tehran.strftime('%Y-%m-%d %H:%M:%S')}) "
                    f"→ skipping logic, sleeping 60s..."
                )
                time.sleep(60)
                continue

            # 1) Current position snapshot
            pos_details = get_current_position_details(TRADE_SYMBOL)
            current_side = pos_details["side"]

            # 2) Generate signal
            rc, tmo, _, _ = run_script(JUSTCHART_PY, timeout=JUSTCHART_TIMEOUT_S)
            if tmo:
                print(f"[{now_utc()}] WARN: {JUSTCHART_PY} timed out. Waiting 30s...")
                time.sleep(30)
                continue
            if rc != 0:
                print(f"[{now_utc()}] WARN: {JUSTCHART_PY} failed (rc={rc}). Waiting 30s...")
                time.sleep(30)
                continue

            # 3) Read signal JSON
            sig_path = os.path.join(BASE_DIR, SIGNAL_JSON)
            if not os.path.exists(sig_path):
                print(f"[{now_utc()}] WARN: {SIGNAL_JSON} not found. Waiting 30s...")
                time.sleep(30)
                continue

            with open(sig_path, "r", encoding="utf-8") as f:
                sig = json.load(f)

            desired_side     = (sig.get("side") or "neutral").strip().lower()   # "neutral"|"long"|"short"
            desired_sl       = float(sig.get("sl_initial", sig.get("sl", 0.0)))
            desired_tp       = float(sig.get("tp", 0.0))
            manual_rr        = bool(sig.get("manual_rr", False))
            rr_value         = float(sig.get("rr_value", 0.0))
            is_range_zone    = bool(sig.get("is_range_zone", False))
            range_just_ended = bool(sig.get("range_just_ended", False))
            reason           = sig.get("reason", "N/A")
            interval_str     = (sig.get("interval") or "").strip().lower()
            trigger_tf       = tf_payload_to_mt5(interval_str) or tf_const_default

            sl_method        = (sig.get("sl_method") or "atr_static").lower()
            trail_cfg        = sig.get("trail") or {}
            exit_cfg         = (sig.get("exit") or {}).get("rsi") or {}
            entry_trigger    = (sig.get("entry_trigger") or "none").strip().lower()

            print(
                f"[{now_utc()}] State: Curr={current_side}, Desired={desired_side}, "
                f"Range={is_range_zone}, RangeJustEnded={range_just_ended}, "
                f"SL0={desired_sl}, TP0={desired_tp}, Method={sl_method}, "
                f"RR(manual)={manual_rr}/{rr_value}, Trigger={entry_trigger}, Reason={reason}"
            )

            # ---------- 4) Reconcile (STRICT RULES) ----------

            opposite = (
                current_side in {"long", "short"}
                and desired_side in {"long", "short"}
                and desired_side != current_side
            )

            if desired_side == current_side:
                # HOLD
                pass

            elif desired_side == "neutral":
                # HOLD (do NOT close on neutral)
                print(f"[{now_utc()}] Desired is neutral → holding existing position as-is.")

            elif opposite and current_side != "none":
                if is_range_zone:
                    print(f"[{now_utc()}] Opposite signal but Range zone detected → HOLD (no reverse).")
                else:
                    print(f"[{now_utc()}] Opposite signal and not in range → REVERSE {current_side} → {desired_side}")
                    close_position(TRADE_SYMBOL, pos_details["ticket"], current_side, pos_details["volume"])
                    time.sleep(2.0)
                    if desired_sl != 0.0:
                        place_market_order(
                            TRADE_SYMBOL,
                            side=desired_side,
                            sl=desired_sl,
                            tp=desired_tp or 0.0,
                            entry_trigger=entry_trigger,
                        )
                    else:
                        print(f"[{now_utc()}] WARN: Reverse wanted but SL is 0.0 → Not opening new side.")

            elif desired_side in {"long", "short"} and current_side == "none":
                if is_range_zone:
                    print(f"[{now_utc()}] Range zone detected → Not opening new {desired_side}. HOLD flat.")
                else:
                    if desired_sl != 0.0:
                        print(f"[{now_utc()}] Opening new {desired_side} position with trigger={entry_trigger}...")
                        place_market_order(
                            TRADE_SYMBOL,
                            side=desired_side,
                            sl=desired_sl,
                            tp=desired_tp or 0.0,
                            entry_trigger=entry_trigger,
                        )
                    else:
                        print(f"[{now_utc()}] WARN: Desired {desired_side} but SL is 0.0 → Not opening.")

            # 5) Exit/TP management based on Bollinger + SL rules
            pos_details = get_current_position_details(TRADE_SYMBOL)
            if pos_details["side"] in {"long", "short"}:
                # Adjust SL & TP using Bollinger + ATR every loop (within trading hours)
                maybe_update_bollinger_tp(TRADE_SYMBOL, pos_details, sig)

                # Old RSI/ATR logic is kept but sl_method is "atr_static" in this strategy,
                # so they won't typically run.
                if sl_method in {"rsi_exit", "hybrid_atr_rsi"} and exit_cfg.get("enabled", False):
                    if maybe_rsi_exit(TRADE_SYMBOL, pos_details, exit_cfg):
                        # Position closed by RSI hysteresis exit
                        pass
                    else:
                        if sl_method == "hybrid_atr_rsi":
                            pos_details = get_current_position_details(TRADE_SYMBOL)
                            if pos_details["side"] in {"long", "short"}:
                                maybe_trail_position(TRADE_SYMBOL, pos_details, trail_cfg)
                else:
                    if sl_method == "atr_trailing":
                        maybe_trail_position(TRADE_SYMBOL, pos_details, trail_cfg)

            # 6) Build the set of TFs to wake on and wait until ANY advances
            tf_map: dict[str, int] = {}
            key_trigger = (interval_str or WAIT_TF_FALLBACK).lower()
            tf_map[key_trigger] = trigger_tf

            if sl_method in {"atr_trailing", "hybrid_atr_rsi"} and (trail_cfg.get("enabled", False)):
                trail_tf_str = (trail_cfg.get("tf") or key_trigger).lower()
                tf_map[trail_tf_str] = tf_payload_to_mt5(trail_tf_str) or trigger_tf

            if sl_method in {"rsi_exit", "hybrid_atr_rsi"} and exit_cfg.get("enabled", False):
                rsi_tf_str = (exit_cfg.get("tf") or key_trigger).lower()
                tf_map[rsi_tf_str] = tf_payload_to_mt5(rsi_tf_str) or trigger_tf

            wait_until_any_new_candle(TRADE_SYMBOL, tf_map)

        except KeyboardInterrupt:
            print("\n[info] Interrupted by user.")
            break
        except Exception as e:
            print(f"[error] Main loop exception: {e}")
            import traceback
            traceback.print_exc()
            print(f"[{now_utc()}] Recovering in 10 seconds...")
            time.sleep(10)

    mt5.shutdown()
    print(f"[{now_utc()}] Orchestrator stopped.")

if __name__ == "__main__":
    main()
