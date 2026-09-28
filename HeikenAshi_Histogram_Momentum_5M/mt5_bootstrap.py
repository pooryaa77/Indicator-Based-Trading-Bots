#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
orchestrator_signal.py — Orchestrator for 5-MA Strategy
"""

import os, sys, time, json, platform, subprocess, signal
from datetime import datetime, timezone
import MetaTrader5 as mt5
from mt5_bootstrap import mt5_bootstrap

# ========= Config =========
SYMBOL              = "XAUUSD"
SIGNAL_JSON         = f"{SYMBOL}_signal.json"
JUSTCHART_PY        = "justchart.py"

# Execution guardrails
MAX_SPREAD_POINTS   = 500  # Increased slightly for XAU volatility
DEVIATION_POINTS    = 100
VOLUME_LOTS         = 0.01
MAGIC               = 40615

# Timeouts
JUSTCHART_TIMEOUT_S = 600
WAIT_TF_FALLBACK    = "M1"  # Strategy is M1 based

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.environ["MT5_PATH"] = r"C:\MT5_C\terminal64.exe" # CHECK THIS PATH

MIN_SL_BUMP_POINTS  = 10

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
    }.get(s, mt5.TIMEFRAME_M1)

def last_closed_bar_time(symbol: str, tf_const):
    rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, 3)
    if rates is None or len(rates) < 2: return None
    return int(rates[-2]["time"])

def wait_until_any_new_candle(symbol: str, tf_map: dict[str, int], max_wait_sec: int = 120, poll_sec: int = 1):
    start = time.time()
    prev = {k: last_closed_bar_time(symbol, v) for k, v in tf_map.items()}
    print(f"[{now_utc()}] Waiting for new candle (M1)...")

    while True:
        time.sleep(poll_sec)
        for k, v in tf_map.items():
            cur = last_closed_bar_time(symbol, v)
            if cur and prev.get(k) and cur > prev[k]:
                print(f"[{now_utc()}] New {k.upper()} candle detected.")
                return k
        if (time.time() - start) >= max_wait_sec:
            return None

def run_script(pyfile: str, args: list[str] | None = None, timeout: int = 600):
    cmd = [sys.executable, os.path.join(BASE_DIR, pyfile), *(args or [])]
    env = os.environ.copy()
    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if platform.system() == "Windows" else 0
    p = subprocess.Popen(cmd, cwd=BASE_DIR, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, creationflags=creationflags)
    try:
        out, err = p.communicate(timeout=timeout)
        return (p.returncode, False, out, err)
    except subprocess.TimeoutExpired:
        p.kill()
        return (-9, True, "", "timeout")

# ========= MT5 helpers =========
def resolve_symbol(base: str) -> str:
    s = mt5.symbol_info(base)
    if s and (s.visible or mt5.symbol_select(base, True)): return base
    cands = mt5.symbols_get()
    for sym in (cands or []):
        if sym.name.upper().startswith(base.upper()) and (sym.visible or mt5.symbol_select(sym.name, True)):
            return sym.name
    raise RuntimeError(f"Symbol {base} not found.")

def get_current_position_details(symbol: str) -> dict:
    positions = mt5.positions_get(symbol=symbol)
    if not positions: return {"side": "none", "ticket": None, "volume": 0.0, "sl": 0.0, "tp": 0.0}
    pos = positions[0]
    side = "long" if pos.type == mt5.POSITION_TYPE_BUY else "short"
    return {"side": side, "ticket": pos.ticket, "volume": pos.volume, "sl": pos.sl, "tp": pos.tp}

def close_position(symbol: str, ticket: int, side: str, volume: float, comment: str = "auto:close") -> bool:
    print(f"[{now_utc()}] Closing {side} {ticket}. Reason: {comment}")
    tick = mt5.symbol_info_tick(symbol)
    if not tick: return False
    price = tick.bid if side == "long" else tick.ask
    type_op = mt5.ORDER_TYPE_SELL if side == "long" else mt5.ORDER_TYPE_BUY
    req = {
        "action": mt5.TRADE_ACTION_DEAL, "symbol": symbol, "volume": float(volume),
        "type": type_op, "position": ticket, "price": price, "deviation": DEVIATION_POINTS,
        "magic": MAGIC, "comment": comment, "type_filling": mt5.ORDER_FILLING_IOC,
    }
    res = mt5.order_send(req)
    if res and res.retcode == mt5.TRADE_RETCODE_DONE:
        print(f"[{now_utc()}] Closed successfully.")
        return True
    print(f"[{now_utc()}] Close failed: {res.comment if res else 'Unknown'}")
    return False

def place_market_order(symbol: str, side: str, sl: float, tp: float = 0.0):
    tick = mt5.symbol_info_tick(symbol)
    if not tick: return
    info = mt5.symbol_info(symbol)
    price = tick.ask if side == "long" else tick.bid
    req = {
        "action": mt5.TRADE_ACTION_DEAL, "symbol": symbol, "volume": VOLUME_LOTS,
        "type": mt5.ORDER_TYPE_BUY if side == "long" else mt5.ORDER_TYPE_SELL,
        "price": price, "sl": round(float(sl), info.digits), "tp": round(float(tp), info.digits),
        "deviation": DEVIATION_POINTS, "magic": MAGIC, "comment": "auto:5ma", "type_filling": mt5.ORDER_FILLING_IOC,
    }
    res = mt5.order_send(req)
    if res and res.retcode == mt5.TRADE_RETCODE_DONE:
        print(f"[{now_utc()}] Opened {side} ticket={res.order}")
    else:
        print(f"[{now_utc()}] Open failed: {res.comment if res else 'Unknown'}")

def main():
    print(f"[{now_utc()}] Orchestrator (5-MA) starting...")
    mt5_bootstrap(SYMBOL, force_path=os.environ["MT5_PATH"])
    TRADE_SYMBOL = resolve_symbol(SYMBOL)
    
    # We default to M1 for this strategy
    tf_const = mt5.TIMEFRAME_M1

    while True:
        try:
            # 1) Snapshot
            pos = get_current_position_details(TRADE_SYMBOL)
            curr_side = pos["side"]

            # 2) Run Strategy
            rc, _, _, _ = run_script(JUSTCHART_PY, timeout=JUSTCHART_TIMEOUT_S)
            if rc != 0:
                time.sleep(10)
                continue

            # 3) Read Signal
            sig_path = os.path.join(BASE_DIR, SIGNAL_JSON)
            if not os.path.exists(sig_path):
                time.sleep(5)
                continue
            
            with open(sig_path, "r", encoding="utf-8") as f:
                sig = json.load(f)

            desired_side = sig.get("side", "neutral")
            desired_sl   = float(sig.get("sl", 0.0))
            force_exit   = bool(sig.get("force_exit", False)) # <-- NEW: Check for Bollinger Exit
            reason       = sig.get("reason", "")

            # 4) Execute Rules
            
            # Rule A: Force Exit (Bollinger logic)
            if curr_side != "none" and force_exit:
                # Check if the force exit applies to our current direction
                # (Logic handled in justchart, but we double check direction matching if needed)
                # JustChart says "force_exit" is true if current conditions hit exit criteria for specific sides
                print(f"[{now_utc()}] FORCE EXIT triggered (Bollinger). Reason: {reason}")
                close_position(TRADE_SYMBOL, pos["ticket"], curr_side, pos["volume"], "BollingerExit")
                # Do not open immediately after a forced exit
            
            # Rule B: Standard Entry/Reversal
            elif desired_side != "neutral":
                if curr_side == "none":
                    print(f"[{now_utc()}] Entry Signal: {desired_side}. {reason}")
                    place_market_order(TRADE_SYMBOL, desired_side, desired_sl)
                elif curr_side != desired_side:
                    # Reverse? Strategy says "Stay with position" if exception, 
                    # but if Trend flips, we usually reverse.
                    # The user said: "if we see [exception] we are NOT allowed to close present position... must stay"
                    # However, if it's a standard trend flip, we reverse.
                    # The signal logic in justchart handles the "don't switch" priority.
                    print(f"[{now_utc()}] Reversing {curr_side} -> {desired_side}. {reason}")
                    close_position(TRADE_SYMBOL, pos["ticket"], curr_side, pos["volume"])
                    time.sleep(1)
                    place_market_order(TRADE_SYMBOL, desired_side, desired_sl)
            
            else:
                if curr_side != "none":
                    print(f"[{now_utc()}] Neutral signal. Holding {curr_side}.")

            # 5) Wait for next M1 candle
            wait_until_any_new_candle(TRADE_SYMBOL, {"m1": tf_const})

        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"Error: {e}")
            time.sleep(10)
    mt5.shutdown()

if __name__ == "__main__":
    main()