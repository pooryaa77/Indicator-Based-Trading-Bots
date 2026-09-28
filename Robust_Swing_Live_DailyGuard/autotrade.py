#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
orchestrator_signal.py — Orchestrator for justchart.py (MA/Bollinger/ATR strategy)

Key rules (UPDATED FOR HEDGING):
  - Do NOT close positions on neutral signals.
  - HEDGING MODE: If a Buy exists and a Sell signal comes, KEEP the Buy and OPEN the Sell.
  - Close ONLY if: (a) SL is hit (handled by broker), or (b) Trailing SL is hit.
  - Never open a new position while in range (unless managing Freerisk add-ons).

This version includes:
  1) Risk-based lot sizing (approx 1% risk).
  2) Trailing SL instead of TP (TP=0).
  3) Hedging logic (No auto-reversal/closing of opposite trades).

NEW (your requested changes):
  4) Broker-day daily loss guard:
       - Detect broker "day start" from the open time of the current D1 candle.
       - If drawdown from start-of-day balance to current equity >= 3% -> block NEW entries
         until next broker day.
  5) Working-hours restriction:
       - Only open NEW trades inside a configurable time window (default 20:00 -> 07:00),
         using BROKER time (derived from D1 candle open alignment).
       - Still manages trailing SL for existing positions outside window.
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

# ---- Lot sizing ----
USE_RISK_BASED_LOTS = True
RISK_PERCENT        = 0.5       # 1% of balance risked at SL
FALLBACK_VOLUME_LOTS = 0.1      # used if risk sizing fails for any reason

MAGIC               = 0

# Timeouts
JUSTCHART_TIMEOUT_S = 600

# Wait fallback if interval invalid
WAIT_TF_FALLBACK    = "M1"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.environ["MT5_PATH"] = r"C:\MT5_F\terminal64.exe"

# Trailing behavior tuning
MIN_SL_BUMP_POINTS  = 10   # don't spam modify unless SL can tighten by >= this many points

# ---- Global trailing SL instead of TP ----
USE_TRAILING_INSTEAD_OF_TP = True
TRAIL_ATR_MULTIPLIER       = 1.2   # trail distance = 1.2*ATR (tighten-only)
FORCE_BROKER_DAY_START_UTC = True

# ========= Strategy-specific parameters =========
# NOTE: "pips" here means price_diff / point.

# SL
SL_ATR_MULTIPLIER      = 1.2   # ATR*1.2 base for SL (kept)
SL_MIN_DIST_PIPS       = 120
TRIG3_EXTRA_SL_PIPS    = 120

# TP / Bollinger distance (still used as VIRTUAL TP for FREERISK trigger)
BOLLINGER_DIST         = 0.0
MAX_TP_DISTANCE_PIPS   = 250
TP_ATR_MULTIPLIER      = 1.8

# ========= FREERISK mode =========
FREERISK_ENABLED           = False
FREERISK_PARTIAL_CLOSE_LOT = 0.05
FREERISK_TRAIL_ATR_MULT    = 1.0
FREERISK_STATE_FILE        = os.path.join(BASE_DIR, f"{SYMBOL}_freerisk_state.json")

# =============================================================================
# NEW (1): Broker-day daily loss guard
# =============================================================================
DAILY_LOSS_GUARD_ENABLED      = True
DAILY_LOSS_LIMIT_PERCENT      = 3.0  # stop NEW entries when drawdown >= 3%
DAILY_GUARD_STATE_FILE        = os.path.join(BASE_DIR, f"{SYMBOL}_daily_guard_state.json")

# How we compute daily loss:
# - baseline = start-of-broker-day BALANCE (stored once per broker-day)
# - drawdown uses CURRENT EQUITY vs baseline balance:
#       drawdown_money = max(0, baseline_balance - current_equity)
#       drawdown_pct   = drawdown_money / baseline_balance * 100
# This includes floating P/L automatically via equity.

# =============================================================================
# NEW (2): Working-hours restriction (BROKER time)
# =============================================================================
WORK_HOURS_ENABLED = True
WORK_WINDOW_START  = dt_time(5, 0)  # 20:00
WORK_WINDOW_END    = dt_time(18, 0)   # 07:00
WORK_HOURS_USE_BROKER_TIME = True    # recommended True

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
    # after sorting in justchart they drop forming bar; here we just want last closed
    # copy_rates_from_pos returns newest-first; last element is oldest. we use [-2] as before.
    return int(rates[-2]["time"])

def wait_until_any_new_candle(symbol: str, tf_map: dict[str, int],
                              max_wait_sec: int | None = None, poll_sec: int = 2):
    start = time.time()
    if max_wait_sec is None:
        max_wait_sec = 900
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

# =============================================================================
# NEW: Broker day/time helpers (derive broker midnight from current D1 bar open)
# =============================================================================

def broker_day_start_utc(symbol: str) -> datetime | None:
    if FORCE_BROKER_DAY_START_UTC:
        now = datetime.now(timezone.utc)
        return datetime(now.year, now.month, now.day, 0, 0, 0, tzinfo=timezone.utc)

    try:
        rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_D1, 0, 1)
        if rates is None or len(rates) == 0:
            return None
        ts = int(rates[0]["time"])
        return datetime.fromtimestamp(ts, timezone.utc)
    except Exception:
        return None

def broker_timezone_from_day_start(day_start_utc: datetime) -> timezone:
    """
    Build a fixed-offset tz where broker midnight aligns with the D1 open.

    If the D1 open is 22:00 UTC, broker offset is +02:00.
    """
    sod = day_start_utc.hour * 3600 + day_start_utc.minute * 60 + day_start_utc.second
    # offset seconds to shift UTC so that day_start becomes 00:00
    offset = (86400 - sod) % 86400
    # convert to signed minimal offset (e.g., 23:00 becomes -01:00)
    if offset > 43200:
        offset -= 86400
    return timezone(timedelta(seconds=offset))

def now_broker_time(symbol: str) -> datetime:
    ds = broker_day_start_utc(symbol)
    if ds is None:
        return datetime.now(timezone.utc)
    btz = broker_timezone_from_day_start(ds)
    return datetime.now(timezone.utc).astimezone(btz)

def _time_in_window(t: dt_time, start: dt_time, end: dt_time) -> bool:
    """
    Handles windows that cross midnight.
    """
    if start <= end:
        return start <= t <= end
    return (t >= start) or (t <= end)

def is_within_work_hours(symbol: str) -> bool:
    if not WORK_HOURS_ENABLED:
        return True
    if WORK_HOURS_USE_BROKER_TIME:
        bt = now_broker_time(symbol)
        return _time_in_window(bt.time(), WORK_WINDOW_START, WORK_WINDOW_END)
    # fallback: UTC
    return _time_in_window(datetime.now(timezone.utc).time(), WORK_WINDOW_START, WORK_WINDOW_END)

# =============================================================================
# NEW: Daily guard state
# =============================================================================

def _load_daily_guard_state() -> dict:
    try:
        if os.path.exists(DAILY_GUARD_STATE_FILE):
            with open(DAILY_GUARD_STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f) or {}
    except Exception:
        pass
    return {}

def _save_daily_guard_state(st: dict) -> None:
    try:
        with open(DAILY_GUARD_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[{now_utc()}] WARN: cannot save daily guard state: {e}")

def daily_guard_update_and_check(symbol: str) -> tuple[bool, float, float, datetime | None]:
    """
    Returns:
      halted_today (bool),
      drawdown_pct (float),
      baseline_balance (float),
      broker_day_start (datetime|None)
    """
    if not DAILY_LOSS_GUARD_ENABLED:
        return (False, 0.0, 0.0, None)

    day_start = broker_day_start_utc(symbol)
    if day_start is None:
        # if we can't detect broker day, do not halt
        return (False, 0.0, 0.0, None)

    st = _load_daily_guard_state()
    day_key = day_start.isoformat()

    acc = mt5.account_info()
    if acc is None:
        return (False, 0.0, 0.0, day_start)

    # If new broker day -> reset baseline/halt
    if st.get("day_key") != day_key:
        st = {
            "day_key": day_key,
            "broker_day_start_utc": day_key,
            "baseline_balance": float(acc.balance),
            "halted": False,
            "halted_at_utc": None,
            "last_update_utc": now_utc(),
        }
        _save_daily_guard_state(st)

    baseline_balance = float(st.get("baseline_balance") or 0.0)
    if baseline_balance <= 0:
        baseline_balance = float(acc.balance) if float(acc.balance) > 0 else 1.0

    equity = float(acc.equity)
    drawdown_money = max(0.0, baseline_balance - equity)
    drawdown_pct = (drawdown_money / baseline_balance) * 100.0

    halted = bool(st.get("halted", False))
    if (not halted) and (drawdown_pct >= DAILY_LOSS_LIMIT_PERCENT):
        st["halted"] = True
        st["halted_at_utc"] = now_utc()
        st["last_update_utc"] = now_utc()
        _save_daily_guard_state(st)
        halted = True

    # Update timestamp (optional)
    st["last_update_utc"] = now_utc()
    _save_daily_guard_state(st)

    return (halted, float(drawdown_pct), float(baseline_balance), day_start)

# ========= FREERISK state =========

def _load_freerisk_state() -> dict:
    try:
        if os.path.exists(FREERISK_STATE_FILE):
            with open(FREERISK_STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f) or {}
    except Exception:
        pass
    return {}

def _save_freerisk_state(st: dict) -> None:
    try:
        with open(FREERISK_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[{now_utc()}] WARN: cannot save freerisk state: {e}")

def _freerisk_key(ticket: int) -> str:
    return str(int(ticket))

def freerisk_is_active(ticket: int) -> bool:
    st = _load_freerisk_state()
    return bool(st.get(_freerisk_key(ticket), {}).get("active", False))

def freerisk_set_active(ticket: int, active: bool) -> None:
    st = _load_freerisk_state()
    k = _freerisk_key(ticket)
    st.setdefault(k, {})
    st[k]["active"] = bool(active)
    st[k]["updated_at"] = now_utc()
    _save_freerisk_state(st)

def freerisk_forget(ticket: int) -> None:
    st = _load_freerisk_state()
    k = _freerisk_key(ticket)
    if k in st:
        del st[k]
        _save_freerisk_state(st)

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

def get_positions(symbol: str) -> list[dict]:
    positions = mt5.positions_get(symbol=symbol)
    if positions is None or len(positions) == 0:
        return []
    out = []
    for pos in positions:
        side = "long" if pos.type == mt5.POSITION_TYPE_BUY else ("short" if pos.type == mt5.POSITION_TYPE_SELL else "none")
        out.append({
            "side": side,
            "ticket": pos.ticket,
            "volume": float(pos.volume),
            "sl": float(pos.sl),
            "tp": float(pos.tp),
            "price_open": float(pos.price_open),
            "comment": pos.comment or "",
        })
    return out

def close_position(symbol: str, ticket: int, side: str, volume: float) -> bool:
    print(f"[{now_utc()}] Attempting to close {side} position, ticket={ticket}, volume={volume}...")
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
    freerisk_forget(ticket)
    return True

def _normalize_volume(symbol: str, vol: float) -> float:
    info = mt5.symbol_info(symbol)
    if info is None:
        return max(0.0, float(vol))
    vmin = float(getattr(info, "volume_min", 0.01) or 0.01)
    vmax = float(getattr(info, "volume_max", 100.0) or 100.0)
    vstep = float(getattr(info, "volume_step", vmin) or vmin)

    vol = float(vol)
    if vol <= 0:
        return vmin

    steps = int((vol - vmin) / vstep) if vol >= vmin else 0
    v = vmin + steps * vstep
    v = max(vmin, min(v, vmax))

    dec = 0
    if vstep < 1:
        s = f"{vstep:.10f}".rstrip("0")
        if "." in s:
            dec = len(s.split(".")[1])
    return round(v, dec)

def calc_risk_volume(symbol: str, side: str, entry_price: float, sl_price: float,
                     risk_percent: float = 1.0) -> float:
    """
    Compute volume such that loss at SL ≈ risk_percent% of balance.
    """
    try:
        acc = mt5.account_info()
        info = mt5.symbol_info(symbol)
        if acc is None or info is None:
            return _normalize_volume(symbol, FALLBACK_VOLUME_LOTS)

        balance = float(acc.balance)
        risk_money = balance * (float(risk_percent) / 100.0)

        order_type = mt5.ORDER_TYPE_BUY if side == "long" else mt5.ORDER_TYPE_SELL

        profit_1lot = mt5.order_calc_profit(order_type, symbol, 1.0, entry_price, sl_price)
        if profit_1lot is None:
            return _normalize_volume(symbol, FALLBACK_VOLUME_LOTS)

        loss_1lot = abs(float(profit_1lot))
        if loss_1lot <= 0:
            return _normalize_volume(symbol, FALLBACK_VOLUME_LOTS)

        raw_vol = risk_money / loss_1lot
        vol = _normalize_volume(symbol, raw_vol)

        vmin = float(getattr(info, "volume_min", 0.01) or 0.01)
        if vol <= vmin:
            return _normalize_volume(symbol, vmin)

        return vol
    except Exception:
        return _normalize_volume(symbol, FALLBACK_VOLUME_LOTS)

def place_market_order(symbol: str, side: str, sl: float, tp: float = 0.0,
                       entry_trigger: str = "none", volume: float | None = None):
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

    if USE_TRAILING_INSTEAD_OF_TP:
        tp_rounded = 0.0
    else:
        tp_rounded = round(float(tp or 0.0), digits)

    price = tick.ask if side == "long" else tick.bid

    if volume is None:
        if USE_RISK_BASED_LOTS and sl_rounded > 0:
            volume = calc_risk_volume(symbol, side, entry_price=float(price), sl_price=float(sl_rounded),
                                      risk_percent=RISK_PERCENT)
        else:
            volume = FALLBACK_VOLUME_LOTS

    volume = _normalize_volume(symbol, float(volume))

    safe_trigger = (entry_trigger or "none").lower()
    comment = f"auto:{symbol}:{safe_trigger}"

    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": float(volume),
        "type": mt5.ORDER_TYPE_BUY if side == "long" else mt5.ORDER_TYPE_SELL,
        "price": round(float(price), digits),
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
    print(f"[{now_utc()}] Order sent: ticket={res.order}, side={side}, vol={volume}, sl={sl_rounded}, tp={tp_rounded}, trig={safe_trigger}")
    freerisk_set_active(res.order, False)
    return res.order

def modify_position_sltp(symbol: str, ticket: int, new_sl: float, new_tp: float, comment: str):
    info = mt5.symbol_info(symbol)
    if info is None:
        return False
    digits = info.digits
    req = {
        "action": mt5.TRADE_ACTION_SLTP,
        "symbol": symbol,
        "position": ticket,
        "sl": round(float(new_sl), digits) if new_sl else 0.0,
        "tp": round(float(new_tp), digits) if new_tp else 0.0,
        "magic": MAGIC,
        "comment": comment,
    }
    res = mt5.order_send(req)
    if res is None:
        print(f"[{now_utc()}] ERROR modify SLTP: order_send() None. Error: {mt5.last_error()}")
        return False
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        print(f"[{now_utc()}] ERROR modify SLTP: retcode={res.retcode}, comment={res.comment}")
        return False
    return True

# ========= VIRTUAL TP helper (used for FREERISK trigger) =========

def calc_virtual_tp_from_signal(pos: dict, sig: dict) -> float:
    side = pos.get("side")
    if side not in {"long", "short"}:
        return 0.0

    info = mt5.symbol_info(sig.get("symbol") or SYMBOL) or mt5.symbol_info(SYMBOL)
    if info is None:
        return 0.0
    point = info.point

    entry_price = float(pos.get("price_open") or 0.0)
    if entry_price <= 0:
        return 0.0

    atr_val = float(sig.get("atr", 0.0) or 0.0)
    bb = sig.get("bollinger") or {}
    upper = float(bb.get("upper", 0.0) or 0.0)
    lower = float(bb.get("lower", 0.0) or 0.0)
    if atr_val <= 0 or upper <= 0 or lower <= 0:
        return 0.0

    if side == "long":
        base_tp = upper - BOLLINGER_DIST * atr_val
        if base_tp <= entry_price:
            base_tp = entry_price + TP_ATR_MULTIPLIER * atr_val
        dist_pips = (base_tp - entry_price) / point
        return (entry_price + TP_ATR_MULTIPLIER * atr_val) if dist_pips > MAX_TP_DISTANCE_PIPS else base_tp

    base_tp = lower + BOLLINGER_DIST * atr_val
    if base_tp >= entry_price:
        base_tp = entry_price - TP_ATR_MULTIPLIER * atr_val
    dist_pips = (entry_price - base_tp) / point
    return (entry_price - TP_ATR_MULTIPLIER * atr_val) if dist_pips > MAX_TP_DISTANCE_PIPS else base_tp

# ========= FREERISK management =========

def freerisk_maybe_partial_and_trail(symbol: str, pos: dict, sig: dict) -> None:
    if not FREERISK_ENABLED:
        return
    side = pos.get("side")
    if side not in {"long", "short"}:
        return

    info = mt5.symbol_info(symbol)
    tick = mt5.symbol_info_tick(symbol)
    if info is None or tick is None:
        return
    point = info.point

    ticket = int(pos["ticket"])
    vol = float(pos.get("volume") or 0.0)

    atr_val = float(sig.get("atr", 0.0) or 0.0)
    if atr_val <= 0:
        return

    price_now = tick.bid if side == "long" else tick.ask
    active = freerisk_is_active(ticket)

    if not active:
        vtp = calc_virtual_tp_from_signal(pos, sig)
        if vtp > 0.0:
            tp_hit = (price_now >= vtp) if side == "long" else (price_now <= vtp)
            if tp_hit:
                partial = min(FREERISK_PARTIAL_CLOSE_LOT, vol)
                print(f"[{now_utc()}] FREERISK: virtual TP hit for ticket={ticket}. Closing partial={partial} and switching to ATR trailing.")
                ok = close_position(symbol, ticket, side, partial)
                if not ok:
                    return

                time.sleep(0.6)
                plist = get_positions(symbol)
                p2 = next((p for p in plist if int(p["ticket"]) == ticket), None)
                if p2 is None:
                    freerisk_forget(ticket)
                    return

                tick2 = mt5.symbol_info_tick(symbol)
                if tick2 is None:
                    return
                price_now = tick2.bid if side == "long" else tick2.ask

                new_sl = (price_now - FREERISK_TRAIL_ATR_MULT * atr_val) if side == "long" else (price_now + FREERISK_TRAIL_ATR_MULT * atr_val)
                if side == "long" and new_sl >= price_now:
                    new_sl = price_now - atr_val
                if side == "short" and new_sl <= price_now:
                    new_sl = price_now + atr_val

                ok2 = modify_position_sltp(symbol, ticket, new_sl=new_sl, new_tp=0.0, comment="auto:freerisk_start")
                if ok2:
                    freerisk_set_active(ticket, True)
                    print(f"[{now_utc()}] FREERISK activated: ticket={ticket}, SL={new_sl}, TP=0")
                return

    if active:
        target_sl = (price_now - FREERISK_TRAIL_ATR_MULT * atr_val) if side == "long" else (price_now + FREERISK_TRAIL_ATR_MULT * atr_val)
        cur_sl = float(pos.get("sl") or 0.0)

        tighten = (target_sl > cur_sl + MIN_SL_BUMP_POINTS*point) if side == "long" else (target_sl < cur_sl - MIN_SL_BUMP_POINTS*point)
        if not tighten:
            return

        if side == "long" and target_sl >= price_now:
            return
        if side == "short" and target_sl <= price_now:
            return

        ok = modify_position_sltp(symbol, ticket, new_sl=target_sl, new_tp=0.0, comment="auto:freerisk_trail")
        if ok:
            print(f"[{now_utc()}] FREERISK trail updated: ticket={ticket}, SL={target_sl}")

# ========= Global ATR trailing SL (1.2*ATR) =========

def maybe_trail_sl_atr(symbol: str, pos: dict, sig: dict) -> None:
    if not USE_TRAILING_INSTEAD_OF_TP:
        return

    side = pos.get("side")
    if side not in {"long", "short"}:
        return

    ticket = int(pos["ticket"])
    if FREERISK_ENABLED and freerisk_is_active(ticket):
        return

    atr_val = float(sig.get("atr", 0.0) or 0.0)
    if atr_val <= 0:
        return

    info = mt5.symbol_info(symbol)
    tick = mt5.symbol_info_tick(symbol)
    if info is None or tick is None:
        return
    point = info.point

    price_now = tick.bid if side == "long" else tick.ask
    cur_sl = float(pos.get("sl") or 0.0)

    target_sl = (price_now - TRAIL_ATR_MULTIPLIER * atr_val) if side == "long" else (price_now + TRAIL_ATR_MULTIPLIER * atr_val)

    tighten = (target_sl > cur_sl + MIN_SL_BUMP_POINTS*point) if side == "long" else (target_sl < cur_sl - MIN_SL_BUMP_POINTS*point)
    if not tighten:
        if float(pos.get("tp") or 0.0) != 0.0:
            modify_position_sltp(symbol, ticket, new_sl=cur_sl, new_tp=0.0, comment="auto:tp_remove")
        return

    if side == "long" and target_sl >= price_now:
        return
    if side == "short" and target_sl <= price_now:
        return

    ok = modify_position_sltp(symbol, ticket, new_sl=target_sl, new_tp=0.0, comment="auto:atr_trail")
    if ok:
        print(f"[{now_utc()}] ATR trail updated: ticket={ticket}, SL={target_sl}, TP=0")

# ========= Main loop =========

def main():
    print(f"[{now_utc()}] Orchestrator (strategy) starting for {SYMBOL}")
    mt5_bootstrap(SYMBOL, force_path=r"C:\MT5_F\terminal64.exe")

    TRADE_SYMBOL = resolve_symbol(SYMBOL)
    print(f"[{now_utc()}] Using symbol: {TRADE_SYMBOL}")

    tf_const_default = tf_payload_to_mt5(WAIT_TF_FALLBACK)
    if tf_const_default is None:
        print(f"FATAL: Invalid WAIT_TF_FALLBACK '{WAIT_TF_FALLBACK}'. Exiting.")
        return

    while True:
        try:
            # -----------------------------------------------------------------
            # NEW: Daily loss guard + work-hours guard (affects ONLY NEW entries)
            # -----------------------------------------------------------------
            halted_today, dd_pct, baseline_bal, day_start = daily_guard_update_and_check(TRADE_SYMBOL)
            within_hours = is_within_work_hours(TRADE_SYMBOL)

            if day_start is not None:
                bt = now_broker_time(TRADE_SYMBOL)
                print(
                    f"[{now_utc()}] BrokerTime={bt.strftime('%Y-%m-%d %H:%M:%S %z')} "
                    f"BrokerDayStartUTC={day_start.strftime('%Y-%m-%d %H:%M:%S %z')} "
                    f"DailyDD={dd_pct:.2f}% (limit={DAILY_LOSS_LIMIT_PERCENT:.2f}%) "
                    f"Halted={halted_today} WorkHours={within_hours}"
                )

            positions = get_positions(TRADE_SYMBOL)

            long_positions = [p for p in positions if p["side"] == "long"]
            short_positions = [p for p in positions if p["side"] == "short"]
            has_long = len(long_positions) > 0
            has_short = len(short_positions) > 0

            # Decide if we are allowed to place NEW trades now
            allow_new_entries = True
            if DAILY_LOSS_GUARD_ENABLED and halted_today:
                allow_new_entries = False
            if WORK_HOURS_ENABLED and (not within_hours):
                allow_new_entries = False

            # If not allowed and we have no positions, reduce work: just sleep a bit.
            # (We still loop to detect next broker day / next work window.)
            if (not allow_new_entries) and (not positions):
                reason = "DAILY LOSS HALT" if halted_today else "OUTSIDE WORK HOURS"
                print(f"[{now_utc()}] {reason}: No open positions -> not generating signals. Sleeping 60s...")
                time.sleep(60)
                continue

            # 1) Generate signal (we still do this if positions exist, for trailing ATR)
            rc, tmo, _, _ = run_script(JUSTCHART_PY, timeout=JUSTCHART_TIMEOUT_S)
            if tmo:
                print(f"[{now_utc()}] WARN: {JUSTCHART_PY} timed out. Waiting 30s...")
                time.sleep(30)
                continue
            if rc != 0:
                print(f"[{now_utc()}] WARN: {JUSTCHART_PY} failed (rc={rc}). Waiting 30s...")
                time.sleep(30)
                continue

            # 2) Read signal JSON
            sig_path = os.path.join(BASE_DIR, SIGNAL_JSON)
            if not os.path.exists(sig_path):
                print(f"[{now_utc()}] WARN: {SIGNAL_JSON} not found. Waiting 30s...")
                time.sleep(30)
                continue

            with open(sig_path, "r", encoding="utf-8") as f:
                sig = json.load(f)

            desired_side     = (sig.get("side") or "neutral").strip().lower()
            desired_sl       = float(sig.get("sl_initial", sig.get("sl", 0.0)))
            desired_tp       = float(sig.get("tp", 0.0))
            is_range_zone    = bool(sig.get("is_range_zone", False))
            reason           = sig.get("reason", "N/A")
            interval_str     = (sig.get("interval") or "").strip().lower()
            trigger_tf       = tf_payload_to_mt5(interval_str) or tf_const_default
            sl_method        = (sig.get("sl_method") or "atr_static").lower()
            trail_cfg        = sig.get("trail") or {}
            exit_cfg         = (sig.get("exit") or {}).get("rsi") or {}
            entry_trigger    = (sig.get("entry_trigger") or "none").strip().lower()

            print(
                f"[{now_utc()}] State: Longs={len(long_positions)}, Shorts={len(short_positions)}. "
                f"Signal={desired_side}, Range={is_range_zone}, SL0={desired_sl}, Reason={reason}"
            )

            # ---------- 3) Reconcile (HEDGING LOGIC) ----------
            # NEW: only open trades if allow_new_entries is True.
            if not allow_new_entries:
                block_reason = []
                if halted_today:
                    block_reason.append(f"DAILY_DD>={DAILY_LOSS_LIMIT_PERCENT}%")
                if WORK_HOURS_ENABLED and (not within_hours):
                    block_reason.append("OUTSIDE_WORK_HOURS")
                print(f"[{now_utc()}] Entry blocked ({' + '.join(block_reason)}). Managing existing positions only.")

            else:
                if desired_side == "neutral":
                    print(f"[{now_utc()}] Signal is neutral → Holding any existing positions.")

                elif desired_side == "long":
                    if not has_long:
                        if is_range_zone:
                            print(f"[{now_utc()}] Signal LONG but Range Zone detected → SKIPPING Open.")
                        elif desired_sl == 0.0:
                            print(f"[{now_utc()}] Signal LONG but SL is 0.0 → SKIPPING Open.")
                        else:
                            print(f"[{now_utc()}] Signal LONG → Opening BUY position (Hedging enabled).")
                            place_market_order(
                                TRADE_SYMBOL,
                                side="long",
                                sl=desired_sl,
                                tp=(0.0 if USE_TRAILING_INSTEAD_OF_TP else (desired_tp or 0.0)),
                                entry_trigger=entry_trigger,
                                volume=None
                            )

                    elif has_long and FREERISK_ENABLED and not is_range_zone and entry_trigger != "none":
                        any_active = any(freerisk_is_active(int(p["ticket"])) for p in long_positions)
                        if any_active and desired_sl != 0.0:
                            print(f"[{now_utc()}] FREERISK: Add-on allowed (already trailing). Opening additional LONG.")
                            place_market_order(
                                TRADE_SYMBOL,
                                side="long",
                                sl=desired_sl,
                                tp=(0.0 if USE_TRAILING_INSTEAD_OF_TP else (desired_tp or 0.0)),
                                entry_trigger=entry_trigger,
                                volume=None
                            )
                    else:
                        print(f"[{now_utc()}] Signal LONG but already have LONG positions → Holding.")

                elif desired_side == "short":
                    if not has_short:
                        if is_range_zone:
                            print(f"[{now_utc()}] Signal SHORT but Range Zone detected → SKIPPING Open.")
                        elif desired_sl == 0.0:
                            print(f"[{now_utc()}] Signal SHORT but SL is 0.0 → SKIPPING Open.")
                        else:
                            print(f"[{now_utc()}] Signal SHORT → Opening SELL position (Hedging enabled).")
                            place_market_order(
                                TRADE_SYMBOL,
                                side="short",
                                sl=desired_sl,
                                tp=(0.0 if USE_TRAILING_INSTEAD_OF_TP else (desired_tp or 0.0)),
                                entry_trigger=entry_trigger,
                                volume=None
                            )

                    elif has_short and FREERISK_ENABLED and not is_range_zone and entry_trigger != "none":
                        any_active = any(freerisk_is_active(int(p["ticket"])) for p in short_positions)
                        if any_active and desired_sl != 0.0:
                            print(f"[{now_utc()}] FREERISK: Add-on allowed (already trailing). Opening additional SHORT.")
                            place_market_order(
                                TRADE_SYMBOL,
                                side="short",
                                sl=desired_sl,
                                tp=(0.0 if USE_TRAILING_INSTEAD_OF_TP else (desired_tp or 0.0)),
                                entry_trigger=entry_trigger,
                                volume=None
                            )
                    else:
                        print(f"[{now_utc()}] Signal SHORT but already have SHORT positions → Holding.")

            # ---------- 4) Manage SL (Trailing for ALL positions) ----------
            positions = get_positions(TRADE_SYMBOL)
            if positions:
                for p in positions:
                    freerisk_maybe_partial_and_trail(TRADE_SYMBOL, p, sig)

                positions = get_positions(TRADE_SYMBOL)
                for p in positions:
                    maybe_trail_sl_atr(TRADE_SYMBOL, p, sig)

            # ---------- 5) Wait until ANY TF advances ----------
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
