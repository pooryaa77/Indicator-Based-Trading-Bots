#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
autotrade.py — Orchestrator for justchart.py (PSAR stop-and-reverse)

Flow per cycle:
  1) Run justchart.py  -> produces {SYMBOL}_signal.json
  2) Read signal (side, sl, interval, is_range_zone=false)
  3) Inspect current MT5 position (long, short, none)
  4) Reconcile state:
       - If desired == current: tighten-only trail SL to latest (PSAR or ATR candidate)
       - If desired == neutral: close any open position
       - If desired != neutral and current != none:
           * If old code had range hold, we skip it now (PSAR is SAR) -> reverse
       - If desired != neutral and current == none: open new position
  5) Wait until NEXT CLOSED candle for the emitted interval (fallback if invalid) -> repeat

Hardened with:
  - Subprocess timeouts/kill
  - Spread guard, deviation, magic, volume controls
  - Windows-friendly termination
"""

import os, sys, time, json, platform, subprocess, signal
from datetime import datetime, timezone
from typing import Optional
import MetaTrader5 as mt5

from mt5_bootstrap import mt5_bootstrap

# =========
# Config
# =========
SYMBOL               = "XAUUSD"
SIGNAL_JSON          = f"{SYMBOL}_signal.json"
JUSTCHART_PY         = "justchart.py"

# Execution guardrails
MAX_SPREAD_POINTS    = 300
DEVIATION_POINTS     = 80
VOLUME_LOTS          = 0.10
MAGIC                = 40615

# Timeouts
JUSTCHART_TIMEOUT_S  = 600

# Wait fallback (if signal JSON lacks/has invalid interval)
# NOTE: keep this consistent with your justchart.py TF_LOGIC_1 (e.g. "5m")
WAIT_TF_FALLBACK     = "M1"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Optional: force a specific terminal path via env (Windows example)
os.environ.setdefault("MT5_PATH", r"C:\MT5_D\terminal64.exe")

# =========
# Utilities
# =========
def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()

def tf_payload_to_mt5(interval_payload: str):
    """Converts payload like '5m' or 'H1' to an MT5 TIMEFRAME constant."""
    s = (interval_payload or "").strip().lower()
    return {
        "1m": mt5.TIMEFRAME_M1, "m1": mt5.TIMEFRAME_M1,
        "5m": mt5.TIMEFRAME_M5, "m5": mt5.TIMEFRAME_M5,
        "15m": mt5.TIMEFRAME_M15, "m15": mt5.TIMEFRAME_M15,
        "1h":  mt5.TIMEFRAME_H1, "h1": mt5.TIMEFRAME_H1,
        "2h":  mt5.TIMEFRAME_H2, "h2": mt5.TIMEFRAME_H2,
        "4h":  mt5.TIMEFRAME_H4, "h4": mt5.TIMEFRAME_H4,
        "1d":  mt5.TIMEFRAME_D1, "d1": mt5.TIMEFRAME_D1,
    }.get(s, None)

def tf_payload_seconds(interval_payload: str) -> int:
    """Converts payload like '5m' or 'H1' to seconds. Default 300s."""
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

def wait_next_candle_or_timeout(symbol: str, tf_const, interval_str: str,
                                max_wait_sec: int | None = None, poll_sec: int = 2) -> bool:
    """
    Waits for the next CLOSED candle. Returns True if a new closed bar is detected, else False on timeout.
    """
    start = time.time()
    tf_secs = tf_payload_seconds(interval_str)
    if max_wait_sec is None:
        max_wait_sec = max(600, tf_secs * 3 + 60)  # >=10m or 3 bars + 1m buffer

    prev = last_closed_bar_time(symbol, tf_const)
    if prev is None:
        print(f"[{now_utc()}] WARN: Could not get last_closed_bar_time. Sleeping 10s.")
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

# =========
# MT5 helpers
# =========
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
        return {"side": "none", "ticket": None, "volume": 0.0}
    pos = positions[0]
    side = "none"
    if pos.type == mt5.POSITION_TYPE_BUY:
        side = "long"
    elif pos.type == mt5.POSITION_TYPE_SELL:
        side = "short"
    return {"side": side, "ticket": pos.ticket, "volume": pos.volume}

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
    print(f"[{now_utc()}] Order sent successfully: ticket={res.order}, side={side}, sl={sl_rounded}, tp={tp_rounded}")
    return res.order

# --- NEW: modify SL helper (tighten-only trailing) ---
def modify_position_sl(symbol: str, ticket: int, new_sl: float) -> bool:
    """Modify only the SL/TP of an existing position (TRADE_ACTION_SLTP)."""
    info = mt5.symbol_info(symbol)
    if info is None:
        print(f"[{now_utc()}] ERROR: symbol_info None for {symbol}")
        return False
    digits = info.digits
    new_sl = round(float(new_sl), digits)

    req = {
        "action": mt5.TRADE_ACTION_SLTP,
        "position": int(ticket),
        "symbol": symbol,
        "sl": new_sl,
        # Keep TP unchanged: omit "tp" to preserve broker default OR set to 0.0 to leave unchanged if broker allows
        # Many brokers require sending both; if so, read existing TP and pass it here.
        "magic": MAGIC,
        "comment": "auto:trail_sl"
    }
    # Read current TP and include it to be safe cross-broker
    positions = mt5.positions_get(symbol=symbol)
    if positions:
        for p in positions:
            if p.ticket == ticket:
                current_tp = float(getattr(p, "tp", 0.0) or 0.0)
                req["tp"] = round(current_tp, digits)
                break

    res = mt5.order_send(req)
    if res is None:
        print(f"[{now_utc()}] ERROR SLTP modify returned None: {mt5.last_error()}")
        return False
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        print(f"[{now_utc()}] ERROR SLTP modify failed: retcode={res.retcode} comment={res.comment}")
        return False
    print(f"[{now_utc()}] Modified SL for ticket={ticket} to {new_sl}")
    return True

def tighten_only_sl(side: str, current_sl: float, candidate_sl: float) -> float:
    """
    Return tightened SL if it improves in the correct direction; else keep current.
    For long, SL should go UP (towards price). For short, SL should go DOWN.
    """
    cur = float(current_sl or 0.0)
    cand = float(candidate_sl or 0.0)
    if cand == 0.0:
        return cur
    if cur == 0.0:
        return cand
    if side == "long":
        return max(cur, cand)
    if side == "short":
        return min(cur, cand)
    return cur

# =========
# Main loop
# =========
def main():
    print(f"[{now_utc()}] Orchestrator (PSAR strategy) starting for {SYMBOL}")

    # Bind to MT5 terminal (path via env or force_path)
    mt5_bootstrap(SYMBOL, force_path=os.getenv("MT5_PATH"))

    TRADE_SYMBOL = resolve_symbol(SYMBOL)
    print(f"[{now_utc()}] Using symbol: {TRADE_SYMBOL}")

    tf_const_default = tf_payload_to_mt5(WAIT_TF_FALLBACK)
    if tf_const_default is None:
        print(f"FATAL: Invalid WAIT_TF_FALLBACK '{WAIT_TF_FALLBACK}'. Exiting.")
        return

    while True:
        try:
            # 1) Inspect current position
            pos_details = get_current_position_details(TRADE_SYMBOL)
            current_side = pos_details["side"]

            # 2) Generate fresh signal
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
            if desired_side not in {"long", "short", "neutral"}:
                desired_side = "neutral"

            desired_sl = float(sig.get("sl", 0.0))
            reason = sig.get("reason", "N/A")
            # PSAR strategy sets range to False; keep read for compatibility
            is_range_zone = bool(sig.get("is_range_zone", False))

            interval_payload = (sig.get("interval") or "").strip().lower()
            tf_const = tf_payload_to_mt5(interval_payload)
            if tf_const is None:
                print(f"[{now_utc()}] WARN: Invalid interval '{interval_payload}', falling back to {WAIT_TF_FALLBACK}.")
                tf_const = tf_const_default
                interval_payload = WAIT_TF_FALLBACK

            print(f"[{now_utc()}] State: Current={current_side}, Desired={desired_side}, SL={desired_sl}, Reason={reason}")

            # 4) Reconcile state
            if desired_side == current_side:
                # SAR trailing: tighten-only SL each closed bar
                if desired_side in ("long", "short") and desired_sl != 0.0 and pos_details["ticket"]:
                    positions = mt5.positions_get(symbol=TRADE_SYMBOL)
                    if positions:
                        pos = positions[0]
                        current_sl = float(getattr(pos, "sl", 0.0) or 0.0)
                        new_sl = tighten_only_sl(desired_side, current_sl, desired_sl)
                        if new_sl != current_sl and new_sl != 0.0:
                            modify_position_sl(TRADE_SYMBOL, pos.ticket, new_sl)

            elif desired_side == "neutral" and current_side != "none":
                print(f"[{now_utc()}] Neutral signal -> closing {current_side} position {pos_details['ticket']}...")
                close_position(TRADE_SYMBOL, pos_details['ticket'], current_side, pos_details['volume'])

            elif desired_side != "neutral" and current_side != "none":
                # For PSAR we do stop-and-reverse (ignore range holds)
                print(f"[{now_utc()}] Reversing from {current_side} to {desired_side}...")
                close_position(TRADE_SYMBOL, pos_details['ticket'], current_side, pos_details['volume'])
                time.sleep(2.0)
                if desired_sl != 0.0:
                    place_market_order(TRADE_SYMBOL, side=desired_side, sl=desired_sl, tp=0.0)
                else:
                    print(f"[{now_utc()}] WARN: Desired {desired_side} but SL=0.0 — not opening.")

            elif desired_side != "neutral" and current_side == "none":
                if desired_sl != 0.0:
                    print(f"[{now_utc()}] Opening new {desired_side} position...")
                    place_market_order(TRADE_SYMBOL, side=desired_side, sl=desired_sl, tp=0.0)
                else:
                    print(f"[{now_utc()}] WARN: Desired {desired_side} but SL=0.0 — not opening.")

            # 5) Wait next candle (closed)
            wait_next_candle_or_timeout(TRADE_SYMBOL, tf_const, interval_payload)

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
