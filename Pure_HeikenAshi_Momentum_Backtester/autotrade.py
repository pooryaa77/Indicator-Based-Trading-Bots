#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
orchestrator_signal.py — Orchestrator for justchart.py

Flow per cycle:
  1) Run justchart.py  → produces XAUUSD_signal.json
  2) Read signal (side, sl/sl_initial, sl_method, trail, is_range_zone, interval)
  3) Get current position state (long, short, none)
  4) Reconcile state; place/close/reverse
  5) If sl_method == atr_trailing and a position is open, tighten SL based on ATR
  6) Wait until next CLOSED candle (based on "interval") → repeat
"""

import os, sys, time, json, platform, subprocess, signal
from datetime import datetime, timezone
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
VOLUME_LOTS         = 0.10
MAGIC               = 40615

# Timeouts
JUSTCHART_TIMEOUT_S = 600

# Wait fallback (if signal JSON lacks/has invalid interval)
WAIT_TF_FALLBACK    = "M15"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.environ["MT5_PATH"] = r"C:\MT5_B\terminal64.exe"

# Trailing behavior tuning
MIN_SL_BUMP_POINTS  = 10   # don't spam modify unless SL can tighten by >= this many points

# ========= Utilities =========
def now_utc():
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
        "1m": 60, "m1": 60,
        "5m": 300, "m5": 300,
        "15m": 900, "m15": 900,
        "1h": 3600, "h1": 3600,
        "2h": 7200, "h2": 7200,
        "4h": 14400, "h4": 14400,
        "1d": 86400, "d1": 86400,
    }.get(s, 300)

def last_closed_bar_time(symbol: str, tf_const):
    rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, 3)
    if rates is None or len(rates) < 2:
        return None
    return int(rates[-2]["time"])

def wait_next_candle_or_timeout(symbol: str, tf_const, interval_str: str, max_wait_sec: int | None = None, poll_sec: int = 2):
    start = time.time()
    tf_secs = tf_payload_seconds(interval_str)
    if max_wait_sec is None:
        max_wait_sec = tf_secs * 3 + 60
        if max_wait_sec < 600:
            max_wait_sec = 600

    prev = last_closed_bar_time(symbol, tf_const)
    if prev is None:
        print(f"[{now_utc()}] WARN: Could not get last_closed_bar_time. Waiting 10s.")
        time.sleep(10)
        return False

    print(f"[{now_utc()}] Waiting for next {interval_str.upper()} candle (after {datetime.fromtimestamp(prev, timezone.utc)})...")
    while True:
        time.sleep(poll_sec)
        cur = last_closed_bar_time(symbol, tf_const)
        if cur and cur > prev:
            print(f"[{now_utc()}] New candle detected at {datetime.fromtimestamp(cur, timezone.utc)}.")
            return True
        if (time.time() - start) >= max_wait_sec:
            print(f"[{now_utc()}] No new candle in {int(max_wait_sec/60)}m — proceeding.")
            return False

def run_script(pyfile: str, args: list[str] = None, timeout: int = 600):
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
        cmd, cwd=BASE_DIR, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
        creationflags=creationflags
    )
    try:
        out, err = p.communicate(timeout=timeout)
        rc = p.returncode
        print(f"[{now_utc()}] {pyfile} exit={rc}")
        if out: print("----- stdout -----"); print(out.strip()); print("------------------")
        if err: print("----- stderr -----"); print(err.strip()); print("------------------")
        return (rc, False, out, err)
    except subprocess.TimeoutExpired:
        print(f"[{now_utc()}] TIMEOUT: {pyfile} exceeded {timeout}s. Terminating…")
        if platform.system() == "Windows":
            try:
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
        return {"side": "none", "ticket": None, "volume": 0.0, "sl": 0.0, "tp": 0.0, "price_open": 0.0}
    pos = positions[0]
    side = "none"
    if pos.type == mt5.POSITION_TYPE_BUY:
        side = "long"
    elif pos.type == mt5.POSITION_TYPE_SELL:
        side = "short"
    return {"side": side, "ticket": pos.ticket, "volume": pos.volume, "sl": pos.sl, "tp": pos.tp, "price_open": pos.price_open}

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
        "type_filling": mt5.ORDER_FILLING_IOC
    }
    res = mt5.order_send(req)
    if res is None:
        print(f"[{now_utc()}] ERROR closing {ticket}: order_send() returned None. Error: {mt5.last_error()}")
        return False
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        print(f"[{now_utc()}] ERROR closing {ticket}: order_send() failed. Retcode={res.retcode}, Comment={res.comment}")
        return False
    print(f"[{now_utc()}] Position {ticket} close order sent successfully.")
    return True

def place_market_order(symbol: str, side: str, sl: float, tp: float = 0.0):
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

    sl_rounded = round(float(sl), digits)
    tp_rounded = round(float(tp), digits)
    price = tick.ask if side == "long" else tick.bid

    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": float(VOLUME_LOTS),
        "type":   mt5.ORDER_TYPE_BUY if side == "long" else mt5.ORDER_TYPE_SELL,
        "price":  round(price, digits),
        "sl":     sl_rounded,
        "tp":     tp_rounded,
        "deviation": DEVIATION_POINTS,
        "magic":  MAGIC,
        "comment": f"auto:{symbol}",
        "type_filling": mt5.ORDER_FILLING_IOC
    }
    res = mt5.order_send(req)
    if res is None:
        raise RuntimeError(f"order_send() returned None: {mt5.last_error()}")
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        raise RuntimeError(f"order_send() failed: retcode={res.retcode}, comment={res.comment}")
    print(f"[{now_utc()}] Order sent: ticket={res.order}, side={side}, sl={sl_rounded}, tp={tp_rounded}")
    return res.order

def modify_position_sl(symbol: str, ticket: int, new_sl: float, keep_tp: float):
    """Modify only SL/TP for an open position."""
    info = mt5.symbol_info(symbol)
    if info is None:
        print(f"[{now_utc()}] modify_position_sl: symbol_info None"); return False
    digits = info.digits
    req = {
        "action": mt5.TRADE_ACTION_SLTP,
        "symbol": symbol,
        "position": ticket,
        "sl": round(float(new_sl), digits),
        "tp": round(float(keep_tp or 0.0), digits),
        "magic": MAGIC,
        "comment": "auto:trail"
    }
    res = mt5.order_send(req)
    if res is None:
        print(f"[{now_utc()}] ERROR trail SL: order_send() returned None. Error: {mt5.last_error()}")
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
    high_low   = df['high'] - df['low']
    high_close = (df['high'] - df['close'].shift(1)).abs()
    low_close  = (df['low']  - df['close'].shift(1)).abs()
    tr  = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    atr = tr.ewm(span=period, adjust=False).mean()
    return float(atr.iloc[-2])  # use last closed bar ATR

def maybe_trail_position(symbol: str, pos: dict, trail_cfg: dict):
    """Tighten SL to price -/+ ATR*multiplier (never loosen)."""
    if not trail_cfg or not trail_cfg.get("enabled", False):
        return
    side = pos["side"]
    if side not in {"long","short"}:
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

    # Only tighten:
    better = (target_sl > current_sl + MIN_SL_BUMP_POINTS*point) if side == "long" \
             else (target_sl < current_sl - MIN_SL_BUMP_POINTS*point)

    if only_tighten and not better:
        return

    # Don't set SL beyond current market price (invalid)
    if side == "long" and target_sl >= price:
        return
    if side == "short" and target_sl <= price:
        return

    modify_position_sl(symbol, pos["ticket"], target_sl, keep_tp)

# ========= Main loop =========
def main():
    print(f"[{now_utc()}] Orchestrator (strategy) starting for {SYMBOL}")
    mt5_bootstrap(SYMBOL, force_path=r"C:\MT5_B\terminal64.exe")

    TRADE_SYMBOL = resolve_symbol(SYMBOL)
    print(f"[{now_utc()}] Using symbol: {TRADE_SYMBOL}")

    tf_const_default = tf_payload_to_mt5(WAIT_TF_FALLBACK)
    if tf_const_default is None:
        print(f"FATAL: Invalid WAIT_TF_FALLBACK '{WAIT_TF_FALLBACK}'. Exiting.")
        return

    while True:
        try:
            # 1) Current position
            pos_details = get_current_position_details(TRADE_SYMBOL)
            current_side = pos_details["side"]

            # 2) Generate signal
            rc, tmo, _, _ = run_script(JUSTCHART_PY, timeout=JUSTCHART_TIMEOUT_S)
            if tmo:
                print(f"[{now_utc()}] WARN: {JUSTCHART_PY} timed out. Waiting 30s...")
                time.sleep(30); continue
            if rc != 0:
                print(f"[{now_utc()}] WARN: {JUSTCHART_PY} failed (rc={rc}). Waiting 30s...")
                time.sleep(30); continue

            # 3) Read signal JSON
            sig_path = os.path.join(BASE_DIR, SIGNAL_JSON)
            if not os.path.exists(sig_path):
                print(f"[{now_utc()}] WARN: {SIGNAL_JSON} not found. Waiting 30s...")
                time.sleep(30); continue

            with open(sig_path, "r", encoding="utf-8") as f:
                sig = json.load(f)

            desired_side = (sig.get("side") or "neutral").strip().lower()
            if desired_side not in {"long","short","neutral"}:
                desired_side = "neutral"

            desired_sl = float(sig.get("sl_initial", sig.get("sl", 0.0)))
            is_range_zone = bool(sig.get("is_range_zone", False))
            reason = sig.get("reason", "N/A")
            interval_payload = (sig.get("interval") or "").strip().lower()
            tf_const = tf_payload_to_mt5(interval_payload)
            if tf_const is None:
                print(f"[{now_utc()}] WARN: Invalid interval '{interval_payload}', falling back to {WAIT_TF_FALLBACK}.")
                tf_const = tf_const_default
                interval_payload = WAIT_TF_FALLBACK

            sl_method = (sig.get("sl_method") or "atr_static").lower()
            trail_cfg = sig.get("trail") or {}

            print(f"[{now_utc()}] State Check: Curr={current_side}, Desired={desired_side}, Range={is_range_zone}, SL0={desired_sl}, Method={sl_method}, Reason={reason}")

            # 4) Reconcile
            if desired_side == current_side:
                pass

            elif desired_side == "neutral" and current_side != "none":
                print(f"[{now_utc()}] Signal neutral → closing {current_side} {pos_details['ticket']}...")
                close_position(TRADE_SYMBOL, pos_details['ticket'], current_side, pos_details['volume'])

            elif desired_side != "neutral" and current_side != "none":
                if is_range_zone:
                    print(f"[{now_utc()}] Range zone detected. Holding current {current_side}, ignoring {desired_side}.")
                else:
                    print(f"[{now_utc()}] Reversing {current_side} → {desired_side}...")
                    close_position(TRADE_SYMBOL, pos_details['ticket'], current_side, pos_details['volume'])
                    time.sleep(2.0)
                    if desired_sl != 0.0:
                        place_market_order(TRADE_SYMBOL, side=desired_side, sl=desired_sl, tp=0.0)
                    else:
                        print(f"[{now_utc()}] WARN: Desired {desired_side} but SL is 0.0. Not opening.")

            elif desired_side != "neutral" and current_side == "none":
                if is_range_zone:
                    print(f"[{now_utc()}] Range zone detected. Not opening new {desired_side}.")
                else:
                    if desired_sl != 0.0:
                        print(f"[{now_utc()}] Opening new {desired_side} position...")
                        place_market_order(TRADE_SYMBOL, side=desired_side, sl=desired_sl, tp=0.0)
                    else:
                        print(f"[{now_utc()}] WARN: Desired {desired_side} but SL is 0.0. Not opening.")

            # 5) Trailing management (once per loop; runs only if there is an open position)
            pos_details = get_current_position_details(TRADE_SYMBOL)
            if pos_details["side"] in {"long","short"} and sl_method == "atr_trailing":
                maybe_trail_position(TRADE_SYMBOL, pos_details, trail_cfg)

            # 6) Wait next candle
            wait_next_candle_or_timeout(TRADE_SYMBOL, tf_const, interval_payload)

        except KeyboardInterrupt:
            print("\n[info] Interrupted by user."); break
        except Exception as e:
            print(f"[error] Main loop exception: {e}")
            import traceback; traceback.print_exc()
            print(f"[{now_utc()}] Recovering in 10 seconds...")
            time.sleep(10)

    mt5.shutdown()
    print(f"[{now_utc()}] Orchestrator stopped.")

if __name__ == "__main__":
    main()
