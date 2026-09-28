#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
orchestrator_signal.py — Orchestrator for justchart.py (MA/Bollinger/ATR strategy)

Key rules:
  - Do NOT close positions on neutral signals.
  - Close ONLY if: (a) SL is hit (handled by broker), or (b) RSI exit triggers (if enabled),
    or (c) an opposite signal appears AND we are NOT in range (then reverse).
  - Never open (or reverse into) a new position while in range; if already in a
    position during range → HOLD.

This version adds:
  - FREERISK mode (optional):
      * On TP hit: close PARTIAL lots (default 0.05), remove TP, trail SL at 1*ATR.
      * If in freerisk trailing and another trigger appears → allow adding a new position.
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
MAGIC               = 0

# Timeouts
JUSTCHART_TIMEOUT_S = 600

# Wait fallback if interval invalid
WAIT_TF_FALLBACK    = "M1"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.environ["MT5_PATH"] = r"C:\MT5_F\terminal64.exe"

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

# ========= NEW: FREERISK mode =========
FREERISK_ENABLED           = True   # <— toggle
FREERISK_PARTIAL_CLOSE_LOT = 0.05    # close this much when TP is hit
FREERISK_TRAIL_ATR_MULT    = 1.0     # SL trails at 1*ATR distance (only tightens)
FREERISK_STATE_FILE        = os.path.join(BASE_DIR, f"{SYMBOL}_freerisk_state.json")

# ========= SL Next Candle Protection =========
SL_NEXT_CANDLE_PROTECTION_ENABLED = True   # <— toggle: prevent opening if previous position hit SL in next candle
POSITION_TRACKING_FILE = os.path.join(BASE_DIR, f"{SYMBOL}_position_tracking.json")

# ========= Time / Session =========

# Toggle: whether to restrict by Tehran trading hours
RESTRICT_TRADING_HOURS = False   # <— set to False for 24/7 trading

# Tehran is UTC+3:30 (no DST currently)
TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
SESSION_START = dt_time(8, 30)   # 08:30
SESSION_END   = dt_time(19, 30)  # 19:30

def is_within_trading_hours() -> bool:
    """Return True iff current time in Tehran is between 08:30 and 19:30 (inclusive)."""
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

# ========= Position Tracking (SL Next Candle Protection) =========

def _load_position_tracking() -> dict:
    """Load position tracking state from file."""
    try:
        if os.path.exists(POSITION_TRACKING_FILE):
            with open(POSITION_TRACKING_FILE, "r", encoding="utf-8") as f:
                return json.load(f) or {}
    except Exception:
        pass
    return {}

def _save_position_tracking(tracking: dict) -> None:
    """Save position tracking state to file."""
    try:
        with open(POSITION_TRACKING_FILE, "w", encoding="utf-8") as f:
            json.dump(tracking, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[{now_utc()}] WARN: cannot save position tracking: {e}")

def track_position_opened(ticket: int, symbol: str, candle_time: int, tf_const, candle_duration_sec: int) -> None:
    """Record when a position is opened (for SL next candle protection)."""
    if not SL_NEXT_CANDLE_PROTECTION_ENABLED:
        return
    tracking = _load_position_tracking()
    k = str(int(ticket))
    tracking[k] = {
        "ticket": int(ticket),
        "symbol": symbol,
        "open_candle_time": int(candle_time),
        "tf_const": int(tf_const),
        "candle_duration_sec": int(candle_duration_sec),
        "opened_at": now_utc(),
    }
    _save_position_tracking(tracking)
    print(f"[{now_utc()}] Tracking position {ticket} opened at candle time {candle_time}")

def check_sl_hit_next_candle(symbol: str, current_candle_time: int = None) -> bool:
    """
    Check if any tracked position was closed by SL in the next candle.
    Returns True if we should block opening new positions.
    """
    if not SL_NEXT_CANDLE_PROTECTION_ENABLED:
        return False
    
    tracking = _load_position_tracking()
    if not tracking:
        return False
    
    # Check if we have a persistent block flag
    block_info = tracking.get("_block_until_candle")
    if block_info and current_candle_time:
        block_until = block_info.get("candle_time")
        if current_candle_time < block_until:
            return True
        else:
            # Block expired, remove it
            del tracking["_block_until_candle"]
            _save_position_tracking(tracking)
    
    # Get deal history from last 24 hours
    from_date = datetime.now(timezone.utc) - timedelta(days=1)
    deals = mt5.history_deals_get(from_date, datetime.now(timezone.utc), group=f"*{symbol}*")
    
    if deals is None:
        return False
    
    # Check each tracked position
    for k, pos_data in list(tracking.items()):
        if k.startswith("_"):  # Skip internal flags
            continue
            
        ticket = pos_data.get("ticket")
        open_candle_time = pos_data.get("open_candle_time")
        pos_symbol = pos_data.get("symbol", symbol)
        candle_duration_sec = pos_data.get("candle_duration_sec", 60)
        tf_const = pos_data.get("tf_const", mt5.TIMEFRAME_M1)
        
        if open_candle_time is None or ticket is None:
            continue
        
        # Find closing deals for this ticket
        ticket_deals = [d for d in deals if d.position_id == ticket and d.entry == mt5.DEAL_ENTRY_OUT]
        if not ticket_deals:
            continue
        
        # Check if position was closed by SL in the next candle
        for deal in ticket_deals:
            close_time = deal.time
            close_timestamp = int(close_time.timestamp())
            
            # Calculate next candle time range
            next_candle_start = open_candle_time + candle_duration_sec
            next_candle_end = next_candle_start + candle_duration_sec
            
            # Check if closed in the next candle
            if next_candle_start <= close_timestamp < next_candle_end:
                # Check if it was closed by SL
                sl_hit = False
                # MT5 deal reason: DEAL_REASON_SL = 4
                if deal.reason == mt5.DEAL_REASON_SL:
                    sl_hit = True
                else:
                    # Also check by comparing close price with SL from history
                    history_positions = mt5.history_positions_get(from_date, datetime.now(timezone.utc), group=f"*{pos_symbol}*")
                    if history_positions:
                        hist_pos = next((p for p in history_positions if p.ticket == ticket), None)
                        if hist_pos:
                            sl_price = float(hist_pos.sl)
                            close_price = float(deal.price)
                            # If close price is very close to SL, it was likely closed by SL
                            sym_info = mt5.symbol_info(pos_symbol)
                            if sym_info:
                                point = sym_info.point
                                if abs(close_price - sl_price) < point * 10:  # within 10 points
                                    sl_hit = True
                
                if sl_hit:
                    print(f"[{now_utc()}] Position {ticket} closed by SL in next candle. Blocking new positions until next candle.")
                    # Remove from tracking
                    del tracking[k]
                    # Set block flag to persist until next candle
                    if current_candle_time:
                        # Block until the candle after the one where SL was hit
                        tracking["_block_until_candle"] = {
                            "candle_time": next_candle_end,
                            "ticket": ticket,
                            "detected_at": now_utc(),
                        }
                    _save_position_tracking(tracking)
                    return True
    
    return False

def cleanup_position_tracking(symbol: str) -> None:
    """Remove tracking for positions that no longer exist and are old."""
    if not SL_NEXT_CANDLE_PROTECTION_ENABLED:
        return
    
    tracking = _load_position_tracking()
    if not tracking:
        return
    
    # Get current positions
    current_positions = get_positions(symbol)
    current_tickets = {int(p["ticket"]) for p in current_positions}
    
    # Remove tracking for positions that are closed and older than 2 days
    updated = False
    cutoff_time = time.time() - (2 * 86400)  # 2 days ago
    
    for k in list(tracking.keys()):
        if k.startswith("_"):  # Skip internal flags
            continue
        ticket = tracking[k].get("ticket")
        opened_at_str = tracking[k].get("opened_at", "")
        if ticket and ticket not in current_tickets:
            # Position is closed, check if it's old enough to remove
            try:
                opened_dt = datetime.fromisoformat(opened_at_str.replace('Z', '+00:00'))
                opened_ts = opened_dt.timestamp()
                if opened_ts < cutoff_time:
                    del tracking[k]
                    updated = True
            except Exception:
                # If we can't parse the date, remove it if position is closed
                del tracking[k]
                updated = True
    
    if updated:
        _save_position_tracking(tracking)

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

def get_current_position_details(symbol: str) -> dict:
    plist = get_positions(symbol)
    if not plist:
        return {"side": "none", "ticket": None, "volume": 0.0, "sl": 0.0, "tp": 0.0, "price_open": 0.0, "comment": ""}
    # keep legacy behavior: first position
    return plist[0]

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
    # cleanup freerisk state
    freerisk_forget(ticket)
    return True

def place_market_order(symbol: str, side: str, sl: float, tp: float = 0.0, entry_trigger: str = "none", candle_time: int = None, tf_const = None):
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
    # initialize freerisk tracking as inactive
    freerisk_set_active(res.order, False)
    
    # Track position for SL next candle protection
    if SL_NEXT_CANDLE_PROTECTION_ENABLED and candle_time is not None and tf_const is not None:
        # Get candle duration from timeframe
        interval_str = None
        for k, v in {
            "1m": mt5.TIMEFRAME_M1, "m1": mt5.TIMEFRAME_M1,
            "5m": mt5.TIMEFRAME_M5, "m5": mt5.TIMEFRAME_M5,
            "15m": mt5.TIMEFRAME_M15, "m15": mt5.TIMEFRAME_M15,
            "1h": mt5.TIMEFRAME_H1, "h1": mt5.TIMEFRAME_H1,
            "2h": mt5.TIMEFRAME_H2, "h2": mt5.TIMEFRAME_H2,
            "4h": mt5.TIMEFRAME_H4, "h4": mt5.TIMEFRAME_H4,
            "1d": mt5.TIMEFRAME_D1, "d1": mt5.TIMEFRAME_D1,
        }.items():
            if v == tf_const:
                interval_str = k
                break
        if interval_str:
            candle_duration_sec = tf_payload_seconds(interval_str)
            track_position_opened(res.order, symbol, candle_time, tf_const, candle_duration_sec)
    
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

# ========= FREERISK management =========

def freerisk_maybe_partial_and_trail(symbol: str, pos: dict, sig: dict) -> None:
    """
    If FREERISK enabled:
      - when TP is hit: close partial, remove TP, activate freerisk trailing.
      - if freerisk active: update trailing SL at 1*ATR from price (only tighten).
    """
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
    tp = float(pos.get("tp") or 0.0)
    sl = float(pos.get("sl") or 0.0)

    # ATR from signal (M1)
    atr_val = float(sig.get("atr", 0.0) or 0.0)
    if atr_val <= 0:
        return

    price_now = tick.bid if side == "long" else tick.ask

    active = freerisk_is_active(ticket)

    # 1) If not active yet, and TP is hit -> partial close + remove TP + set initial trailing SL
    if (not active) and tp > 0.0:
        tp_hit = (price_now >= tp) if side == "long" else (price_now <= tp)
        if tp_hit:
            partial = min(FREERISK_PARTIAL_CLOSE_LOT, vol)
            print(f"[{now_utc()}] FREERISK: TP hit for ticket={ticket}. Closing partial={partial} and switching to ATR trailing.")
            ok = close_position(symbol, ticket, side, partial)
            if not ok:
                return

            # Refresh position data (volume likely changed)
            time.sleep(0.6)
            plist = get_positions(symbol)
            # find same ticket
            p2 = next((p for p in plist if int(p["ticket"]) == ticket), None)
            if p2 is None:
                # fully closed
                freerisk_forget(ticket)
                return

            # Remove TP, set trailing SL at 1*ATR
            price_now = (mt5.symbol_info_tick(symbol).bid if side == "long" else mt5.symbol_info_tick(symbol).ask)
            new_sl = (price_now - FREERISK_TRAIL_ATR_MULT * atr_val) if side == "long" else (price_now + FREERISK_TRAIL_ATR_MULT * atr_val)
            # only makes sense if on correct side
            if side == "long" and new_sl >= price_now:
                new_sl = price_now - atr_val
            if side == "short" and new_sl <= price_now:
                new_sl = price_now + atr_val

            ok2 = modify_position_sltp(symbol, ticket, new_sl=new_sl, new_tp=0.0, comment="auto:freerisk_start")
            if ok2:
                freerisk_set_active(ticket, True)
                print(f"[{now_utc()}] FREERISK activated: ticket={ticket}, SL={new_sl}, TP=0")
            return

    # 2) If freerisk active -> update trailing SL (only tighten)
    if active:
        price_now = tick.bid if side == "long" else tick.ask
        target_sl = (price_now - FREERISK_TRAIL_ATR_MULT * atr_val) if side == "long" else (price_now + FREERISK_TRAIL_ATR_MULT * atr_val)
        cur_sl = float(pos.get("sl") or 0.0)

        # only tighten
        tighten = (target_sl > cur_sl + MIN_SL_BUMP_POINTS*point) if side == "long" else (target_sl < cur_sl - MIN_SL_BUMP_POINTS*point)
        if not tighten:
            return

        # avoid invalid SL
        if side == "long" and target_sl >= price_now:
            return
        if side == "short" and target_sl <= price_now:
            return

        ok = modify_position_sltp(symbol, ticket, new_sl=target_sl, new_tp=0.0, comment="auto:freerisk_trail")
        if ok:
            print(f"[{now_utc()}] FREERISK trail updated: ticket={ticket}, SL={target_sl}")

# ========= Main TP/SL management (Bollinger-based) =========

def maybe_update_bollinger_tp(symbol: str, pos: dict, sig: dict):
    """
    Update SL & TP based on latest Bollinger bands + ATR + trigger rules.

    IMPORTANT:
      - If FREERISK is active for this ticket, we do NOT manage TP via Bollinger here.
        Freerisk uses TP=0 and SL trailing at 1*ATR.
    """
    side = pos.get("side")
    if side not in {"long", "short"}:
        return

    ticket = int(pos["ticket"])
    if FREERISK_ENABLED and freerisk_is_active(ticket):
        return  # freerisk takes over SL/TP

    info = mt5.symbol_info(symbol)
    if info is None:
        return
    point  = info.point
    digits = info.digits

    entry_price = float(pos.get("price_open") or 0.0)
    current_sl  = float(pos.get("sl") or 0.0)
    current_tp  = float(pos.get("tp") or 0.0)
    comment     = (pos.get("comment") or "").lower()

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
        if current_sl <= 0 or (entry_price - current_sl) < min_dist_price:
            new_sl = entry_price - min_dist_price

        if "buy_trig3" in comment:
            ma5 = float(ma_dict.get("ma5", 0.0) or 0.0)
            if ma5 > 0:
                trig3_sl = ma5 - TRIG3_EXTRA_SL_PIPS * point
                if new_sl > trig3_sl:
                    new_sl = trig3_sl

    else:  # short
        if current_sl <= 0 or (current_sl - entry_price) < min_dist_price:
            new_sl = entry_price + min_dist_price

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
        new_tp = (entry_price + TP_ATR_MULTIPLIER * atr_val) if dist_pips > MAX_TP_DISTANCE_PIPS else base_tp
    else:
        base_tp = lower + BOLLINGER_DIST * atr_val
        if base_tp >= entry_price:
            base_tp = entry_price - TP_ATR_MULTIPLIER * atr_val
        dist_pips = (entry_price - base_tp) / point
        new_tp = (entry_price - TP_ATR_MULTIPLIER * atr_val) if dist_pips > MAX_TP_DISTANCE_PIPS else base_tp

    new_sl_rounded = round(float(new_sl), digits) if new_sl else 0.0
    new_tp_rounded = round(float(new_tp), digits)

    changed = False
    if new_sl_rounded and (current_sl <= 0 or abs(new_sl_rounded - current_sl) >= point):
        changed = True
    if abs(new_tp_rounded - current_tp) >= point:
        changed = True
    if not changed:
        return

    res_ok = modify_position_sltp(symbol, ticket, new_sl=new_sl_rounded, new_tp=new_tp_rounded, comment="auto:bollinger_tp")
    if res_ok:
        print(f"[{now_utc()}] Updated SL/TP via Bollinger: ticket={ticket}, SL={new_sl_rounded}, TP={new_tp_rounded}")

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

            # Snapshot positions (may be multiple if hedging + freerisk)
            positions = get_positions(TRADE_SYMBOL)
            current_side = positions[0]["side"] if positions else "none"
            
            # Cleanup position tracking for closed positions
            cleanup_position_tracking(TRADE_SYMBOL)

            # 1) Generate signal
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

            desired_side     = (sig.get("side") or "neutral").strip().lower()   # "neutral"|"long"|"short"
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
            
            # Get current candle time for position tracking
            current_candle_time = last_closed_bar_time(TRADE_SYMBOL, trigger_tf)
            
            # Check if we should block opening new positions (SL hit in next candle)
            block_new_position = check_sl_hit_next_candle(TRADE_SYMBOL, current_candle_time)

            print(
                f"[{now_utc()}] State: Curr={current_side} ({len(positions)} pos), Desired={desired_side}, "
                f"Range={is_range_zone}, SL0={desired_sl}, TP0={desired_tp}, "
                f"Method={sl_method}, Trigger={entry_trigger}, Reason={reason}, "
                f"BlockNewPos={block_new_position}"
            )

            # ---------- 3) Reconcile (STRICT RULES) ----------
            opposite = (
                current_side in {"long", "short"}
                and desired_side in {"long", "short"}
                and desired_side != current_side
            )

            if desired_side == "neutral":
                print(f"[{now_utc()}] Desired is neutral → holding existing position(s) as-is.")

            elif opposite and positions:
                if is_range_zone:
                    print(f"[{now_utc()}] Opposite signal but Range zone detected → HOLD (no reverse).")
                else:
                    if block_new_position:
                        print(f"[{now_utc()}] Blocked: Previous position hit SL in next candle. Not reversing.")
                    else:
                        print(f"[{now_utc()}] Opposite signal and not in range → REVERSE {current_side} → {desired_side}")
                        # close all positions on symbol
                        for p in positions:
                            close_position(TRADE_SYMBOL, int(p["ticket"]), p["side"], float(p["volume"]))
                            time.sleep(0.25)
                        time.sleep(1.0)
                        # open new if SL ok
                        if desired_sl != 0.0:
                            place_market_order(
                                TRADE_SYMBOL,
                                side=desired_side,
                                sl=desired_sl,
                                tp=desired_tp or 0.0,
                                entry_trigger=entry_trigger,
                                candle_time=current_candle_time,
                                tf_const=trigger_tf,
                            )
                        else:
                            print(f"[{now_utc()}] WARN: Reverse wanted but SL is 0.0 → Not opening new side.")

            elif desired_side in {"long", "short"} and not positions:
                if is_range_zone:
                    print(f"[{now_utc()}] Range zone detected → Not opening new {desired_side}. HOLD flat.")
                else:
                    if block_new_position:
                        print(f"[{now_utc()}] Blocked: Previous position hit SL in next candle. Not opening new {desired_side}.")
                    elif desired_sl != 0.0:
                        print(f"[{now_utc()}] Opening new {desired_side} position with trigger={entry_trigger}...")
                        place_market_order(
                            TRADE_SYMBOL,
                            side=desired_side,
                            sl=desired_sl,
                            tp=desired_tp or 0.0,
                            entry_trigger=entry_trigger,
                            candle_time=current_candle_time,
                            tf_const=trigger_tf,
                        )
                    else:
                        print(f"[{now_utc()}] WARN: Desired {desired_side} but SL is 0.0 → Not opening.")

            else:
                # desired_side == current_side and positions exist (HOLD normally)
                # NEW: if FREERISK enabled and ANY position is in freerisk trailing,
                # and we get another non-neutral trigger, allow adding a new position.
                if FREERISK_ENABLED and desired_side in {"long", "short"} and not is_range_zone and entry_trigger != "none":
                    any_active = any(freerisk_is_active(int(p["ticket"])) for p in positions)
                    if any_active:
                        if block_new_position:
                            print(f"[{now_utc()}] Blocked: Previous position hit SL in next candle. Not adding FREERISK position.")
                        elif desired_sl != 0.0:
                            print(f"[{now_utc()}] FREERISK: add-on allowed (already trailing). Opening additional {desired_side} position.")
                            place_market_order(
                                TRADE_SYMBOL,
                                side=desired_side,
                                sl=desired_sl,
                                tp=desired_tp or 0.0,
                                entry_trigger=entry_trigger,
                                candle_time=current_candle_time,
                                tf_const=trigger_tf,
                            )

            # ---------- 4) Manage SL/TP ----------
            positions = get_positions(TRADE_SYMBOL)
            if positions:
                for p in positions:
                    # 1) If freerisk enabled: maybe partial close & trail if TP hit
                    freerisk_maybe_partial_and_trail(TRADE_SYMBOL, p, sig)

                # refresh again (volume/positions might have changed)
                positions = get_positions(TRADE_SYMBOL)

                for p in positions:
                    # 2) Normal Bollinger TP updates (skips freerisk-active tickets)
                    maybe_update_bollinger_tp(TRADE_SYMBOL, p, sig)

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
