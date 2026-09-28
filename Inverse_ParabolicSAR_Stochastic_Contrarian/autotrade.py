#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
orchestrator_signal.py — Orchestrator for justchart.py (rules: no neutral-exit)

Rules this file enforces:
  - Do NOT close positions on neutral signals.
  - Close ONLY if: (a) SL is hit (handled by broker), or (b) RSI exit triggers, or (c) an opposite signal appears AND we are NOT in range (then reverse).
  - Never open (or reverse into) a new position while in range; if already in a position during range → HOLD.

NEW: Inversion Layer
  - Execute exactly the reverse of what justchart outputs:
      long  → short
      short → long
      And if TP is present (>0), swap SL ↔ TP.
      If TP == 0, keep SL as-is (safe), TP stays 0.

Loop:
  1) Run justchart.py → XAUUSD_signal.json
  2) Read signal (side, is_range_zone, sl/sl_initial, sl_method, trail, exit.rsi, interval, tp/manual_rr/rr_value)
  3) Invert the signal (side flip; SL/TP swap if TP present)
  4) Reconcile with the rules above
  5) Manage ATR trailing and/or RSI exits on their own TFs
  6) Wait until ANY of (trigger TF, trailing TF, RSI TF) prints a new CLOSED candle → repeat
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
VOLUME_LOTS         = 0.01
MAGIC               = 40615

# Timeouts
JUSTCHART_TIMEOUT_S = 600

# Wait fallback if interval invalid
WAIT_TF_FALLBACK    = "M5"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.environ["MT5_PATH"] = r"C:\MT5_G\terminal64.exe"

# Trailing behavior tuning
MIN_SL_BUMP_POINTS  = 10   # don't spam modify unless SL can tighten by >= this many points


# ========= Utilities =========
def now_utc(): return datetime.now(timezone.utc).isoformat()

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
    if rates is None or len(rates) < 2: return None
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

def run_script(pyfile: str, args: list[str] = None, timeout: int = 600):
    args = args or []
    cmd = [sys.executable, os.path.join(BASE_DIR, pyfile), *args]
    print(f"[{now_utc()}] Running: {' '.join(cmd)}")
    env = os.environ.copy(); env.setdefault("PYTHONIOENCODING", "utf-8"); env.setdefault("PYTHONUTF8", "1")
    creationflags = 0
    if platform.system() == "Windows": creationflags = subprocess.CREATE_NEW_PROCESS_GROUP
    p = subprocess.Popen(cmd, cwd=BASE_DIR, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace",
                         creationflags=creationflags)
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
            try: subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception: p.kill()
        else:
            try: os.killpg(os.getpgid(p.pid), signal.SIGKILL)
            except Exception: p.kill()
        return (-9, True, "", "timeout")


# ========= MT5 helpers =========
def resolve_symbol(base: str) -> str:
    s = mt5.symbol_info(base)
    if s and (s.visible or mt5.symbol_select(base, True)): return base
    cands = mt5.symbols_get()
    if not cands: raise RuntimeError("No symbols available from terminal. Is the account connected?")
    for sym in cands:
        name = sym.name
        if name.upper().startswith(base.upper()):
            if sym.visible or mt5.symbol_select(name, True): return name
    raise RuntimeError(f"No visible symbol matching '{base}'. Add it in Market Watch or check broker suffix.")

def get_current_position_details(symbol: str) -> dict:
    positions = mt5.positions_get(symbol=symbol)
    if positions is None or len(positions) == 0:
        return {"side": "none", "ticket": None, "volume": 0.0, "sl": 0.0, "tp": 0.0, "price_open": 0.0}
    pos = positions[0]
    side = "long" if pos.type == mt5.POSITION_TYPE_BUY else ("short" if pos.type == mt5.POSITION_TYPE_SELL else "none")
    return {"side": side, "ticket": pos.ticket, "volume": pos.volume, "sl": pos.sl, "tp": pos.tp, "price_open": pos.price_open}

def close_position(symbol: str, ticket: int, side: str, volume: float) -> bool:
    print(f"[{now_utc()}] Attempting to close {side} position, ticket={ticket}...")
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        print(f"[{now_utc()}] WARN: Could not get tick to close {ticket}. MT5 error: {mt5.last_error()}"); return False
    price = tick.bid if side == "long" else tick.ask
    req_type = mt5.ORDER_TYPE_SELL if side == "long" else mt5.ORDER_TYPE_BUY
    req = {
        "action": mt5.TRADE_ACTION_DEAL, "symbol": symbol, "volume": float(volume), "type": req_type,
        "position": ticket, "price": price, "deviation": DEVIATION_POINTS, "magic": MAGIC,
        "comment": f"auto:close {ticket}", "type_filling": mt5.ORDER_FILLING_IOC
    }
    res = mt5.order_send(req)
    if res is None:
        print(f"[{now_utc()}] ERROR closing {ticket}: order_send() None. Error: {mt5.last_error()}"); return False
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        print(f"[{now_utc()}] ERROR closing {ticket}: retcode={res.retcode}, Comment={res.comment}"); return False
    print(f"[{now_utc()}] Position {ticket} close order sent successfully."); return True

def place_market_order(symbol: str, side: str, sl: float, tp: float = 0.0):
    info = mt5.symbol_info(symbol)
    if info is None: raise RuntimeError("mt5.symbol_info() returned None")
    point  = info.point; digits = info.digits
    tick   = mt5.symbol_info_tick(symbol)
    if tick is None: raise RuntimeError("mt5.symbol_info_tick() returned None")
    spread_points = int(abs(tick.ask - tick.bid) / point)
    if spread_points > MAX_SPREAD_POINTS: raise RuntimeError(f"Spread too wide: {spread_points} > {MAX_SPREAD_POINTS}")

    sl_rounded = round(float(sl), digits); tp_rounded = round(float(tp or 0.0), digits)
    price = tick.ask if side == "long" else tick.bid
    req = {
        "action": mt5.TRADE_ACTION_DEAL, "symbol": symbol, "volume": float(VOLUME_LOTS),
        "type": mt5.ORDER_TYPE_BUY if side == "long" else mt5.ORDER_TYPE_SELL,
        "price": round(price, digits), "sl": sl_rounded, "tp": tp_rounded,
        "deviation": DEVIATION_POINTS, "magic": MAGIC, "comment": f"auto:{symbol}",
        "type_filling": mt5.ORDER_FILLING_IOC
    }
    res = mt5.order_send(req)
    if res is None: raise RuntimeError(f"order_send() returned None: {mt5.last_error()}")
    if res.retcode != mt5.TRADE_RETCODE_DONE: raise RuntimeError(f"order_send() failed: retcode={res.retcode}, comment={res.comment}")
    print(f"[{now_utc()}] Order sent: ticket={res.order}, side={side}, sl={sl_rounded}, tp={tp_rounded}")
    return res.order

def modify_position_sl(symbol: str, ticket: int, new_sl: float, keep_tp: float):
    info = mt5.symbol_info(symbol)
    if info is None: print(f"[{now_utc()}] modify_position_sl: symbol_info None"); return False
    digits = info.digits
    req = {
        "action": mt5.TRADE_ACTION_SLTP, "symbol": symbol, "position": ticket,
        "sl": round(float(new_sl), digits), "tp": round(float(keep_tp or 0.0), digits),
        "magic": MAGIC, "comment": "auto:trail"
    }
    res = mt5.order_send(req)
    if res is None:
        print(f"[{now_utc()}] ERROR trail SL: order_send() None. Error: {mt5.last_error()}"); return False
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        print(f"[{now_utc()}] ERROR trail SL: retcode={res.retcode}, comment={res.comment}"); return False
    print(f"[{now_utc()}] Trailing SL modified -> {req['sl']}"); return True

def _tfstr_to_const(tf_str: str):
    c = tf_payload_to_mt5(tf_str)
    if c is None: c = tf_payload_to_mt5(WAIT_TF_FALLBACK)
    return c

def _calc_atr_on_tf(symbol: str, tf_str: str, period: int) -> float:
    tfc = _tfstr_to_const(tf_str)
    rates = mt5.copy_rates_from_pos(symbol, tfc, 0, max(200, period*3))
    if rates is None or len(rates) < period+2: return 0.0
    import pandas as pd
    df = pd.DataFrame(rates)
    high_low   = df['high'] - df['low']
    high_close = (df['high'] - df['close'].shift(1)).abs()
    low_close  = (df['low']  - df['close'].shift(1)).abs()
    tr  = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    atr = tr.ewm(span=period, adjust=False).mean()
    return float(atr.iloc[-2])  # last closed bar

def _calc_rsi_on_tf(symbol: str, tf_str: str, period: int) -> float:
    tfc = _tfstr_to_const(tf_str)
    rates = mt5.copy_rates_from_pos(symbol, tfc, 0, max(200, period*3))
    if rates is None or len(rates) < period+2: return float("nan")
    import pandas as pd, numpy as np
    df = pd.DataFrame(rates)
    close = pd.Series(df['close'])
    chg = close.diff().to_numpy()
    gains = (chg.clip(min=0.0)); losses = (-chg.clip(max=0.0))
    n = len(close)
    if n <= period: return float("nan")
    avg_gain = np.empty(n); avg_loss = np.empty(n); avg_gain[:] = np.nan; avg_loss[:] = np.nan
    avg_gain[period] = np.nanmean(gains[1:period+1]); avg_loss[period] = np.nanmean(losses[1:period+1])
    for i in range(period + 1, n):
        avg_gain[i] = (avg_gain[i-1] * (period - 1) + gains[i]) / period
        avg_loss[i] = (avg_loss[i-1] * (period - 1) + losses[i]) / period
    rs = avg_gain / avg_loss; rsi = 100.0 - (100.0 / (1.0 + rs))
    if avg_loss[-1] == 0 and avg_gain[-1] > 0: rsi[-1] = 100.0
    if avg_loss[-1] == 0 and avg_gain[-1] == 0: rsi[-1] = 50.0
    return float(rsi[-2])  # last closed bar RSI

def maybe_trail_position(symbol: str, pos: dict, trail_cfg: dict):
    """Tighten SL to price -/+ ATR*multiplier (never loosen), on trail_cfg['tf'] every bar."""
    if not trail_cfg or not trail_cfg.get("enabled", False): return
    side = pos["side"]
    if side not in {"long","short"}: return

    tick = mt5.symbol_info_tick(symbol); info = mt5.symbol_info(symbol)
    if tick is None or info is None: return
    point  = info.point; price  = tick.bid if side == "long" else tick.ask

    tf   = (trail_cfg.get("tf") or "m5").lower()
    per  = int(trail_cfg.get("atr_period", 14))
    mult = float(trail_cfg.get("atr_multiplier", 1.5))
    only_tighten = bool(trail_cfg.get("only_tighten", True))

    atr = _calc_atr_on_tf(symbol, tf, per)
    if atr <= 0: return

    trail_dist = atr * mult
    target_sl = (price - trail_dist) if side == "long" else (price + trail_dist)

    current_sl = float(pos.get("sl") or 0.0)
    keep_tp    = float(pos.get("tp") or 0.0)

    better = (target_sl > current_sl + MIN_SL_BUMP_POINTS*point) if side == "long" \
             else (target_sl < current_sl - MIN_SL_BUMP_POINTS*point)
    if only_tighten and not better: return
    if side == "long" and target_sl >= price: return
    if side == "short" and target_sl <= price: return

    modify_position_sl(symbol, pos["ticket"], target_sl, keep_tp)

def maybe_rsi_exit(symbol: str, pos: dict, rsi_cfg: dict) -> bool:
    """Return True if we exited by RSI on rsi_cfg['tf'].""" 
    if not rsi_cfg or not rsi_cfg.get("enabled", False): return False
    side = pos["side"]
    if side not in {"long","short"}: return False

    tf = (rsi_cfg.get("tf") or "m5").lower()
    per = int(rsi_cfg.get("period", 14))
    overbought = float(rsi_cfg.get("overbought", 75.0))
    oversold   = float(rsi_cfg.get("oversold", 25.0))

    rsi_val = _calc_rsi_on_tf(symbol, tf, per)
    if rsi_val != rsi_val:  # NaN
        return False

    # Rule: close long if RSI > overbought; close short if RSI < oversold
    if side == "long" and rsi_val > overbought:
        print(f"[{now_utc()}] RSI exit: long closed (RSI {rsi_val:.2f} > {overbought})")
        close_position(symbol, pos['ticket'], side, pos['volume'])
        return True
    if side == "short" and rsi_val < oversold:
        print(f"[{now_utc()}] RSI exit: short closed (RSI {rsi_val:.2f} < {oversold})")
        close_position(symbol, pos['ticket'], side, pos['volume'])
        return True
    return False


# ========= Inversion helper =========
def invert_signal(side: str, sl: float, tp: float):
    """
    Flip side and swap SL/TP if TP > 0.0.
    - long  -> short
    - short -> long
    - If tp > 0: (sl', tp') = (tp, sl). Else: keep sl as-is, tp stays 0.
    """
    side = (side or "neutral").strip().lower()
    if side == "long":
        new_side = "short"
    elif side == "short":
        new_side = "long"
    else:
        new_side = "neutral"

    sl = float(sl or 0.0)
    tp = float(tp or 0.0)

    if tp > 0.0:
        return new_side, tp, sl  # swap
    else:
        return new_side, sl, 0.0 # safe default


# ========= Main loop =========
def main():
    print(f"[{now_utc()}] Orchestrator (strategy, INVERTED) starting for {SYMBOL}")
    mt5_bootstrap(SYMBOL, force_path=r"C:\MT5_G\terminal64.exe")

    TRADE_SYMBOL = resolve_symbol(SYMBOL)
    print(f"[{now_utc()}] Using symbol: {TRADE_SYMBOL}")

    tf_const_default = tf_payload_to_mt5(WAIT_TF_FALLBACK)
    if tf_const_default is None:
        print(f"FATAL: Invalid WAIT_TF_FALLBACK '{WAIT_TF_FALLBACK}'. Exiting.")
        return

    while True:
        try:
            # 1) Current position snapshot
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

            # Raw from justchart
            desired_side_raw = (sig.get("side") or "neutral").strip().lower()
            desired_sl_raw   = float(sig.get("sl_initial", sig.get("sl", 0.0)))
            desired_tp_raw   = float(sig.get("tp", 0.0))
            is_range_zone    = bool(sig.get("is_range_zone", False))
            reason           = sig.get("reason", "N/A")
            interval_str     = (sig.get("interval") or "").strip().lower()
            trigger_tf       = tf_payload_to_mt5(interval_str) or tf_const_default

            sl_method        = (sig.get("sl_method") or "atr_static").lower()
            trail_cfg        = sig.get("trail") or {}
            exit_cfg         = (sig.get("exit") or {}).get("rsi") or {}

            # 3b) INVERSION LAYER (only change here)
            desired_side, desired_sl, desired_tp = invert_signal(desired_side_raw, desired_sl_raw, desired_tp_raw)

            print(f"[{now_utc()}] READ (justchart): side={desired_side_raw}, SL={desired_sl_raw}, TP={desired_tp_raw} | "
                  f"INVERTED: side={desired_side}, SL={desired_sl}, TP={desired_tp} | "
                  f"Range={is_range_zone}, Method={sl_method}, Reason={reason}")

            # ---------- 4) Reconcile (STRICT RULES) ----------
            opposite = (current_side in {"long","short"} and desired_side in {"long","short"} and desired_side != current_side)

            if desired_side == current_side:
                pass  # HOLD

            elif desired_side == "neutral":
                # HOLD (do NOT close on neutral)
                print(f"[{now_utc()}] Desired is neutral (after inversion) → holding existing position as-is.")

            elif opposite and current_side != "none":
                if is_range_zone:
                    print(f"[{now_utc()}] Opposite signal (inverted) but Range zone detected → HOLD (no reverse).")
                else:
                    print(f"[{now_utc()}] Opposite signal (inverted) and not in range → REVERSE {current_side} → {desired_side}")
                    close_position(TRADE_SYMBOL, pos_details['ticket'], current_side, pos_details['volume'])
                    time.sleep(2.0)
                    if desired_sl != 0.0:
                        place_market_order(TRADE_SYMBOL, side=desired_side, sl=desired_sl, tp=desired_tp or 0.0)
                    else:
                        print(f"[{now_utc()}] WARN: Reverse wanted but SL is 0.0 → Not opening new side.")

            elif desired_side in {"long","short"} and current_side == "none":
                if is_range_zone:
                    print(f"[{now_utc()}] Range zone detected → Not opening new {desired_side}. HOLD flat.")
                else:
                    if desired_sl != 0.0:
                        print(f"[{now_utc()}] Opening new {desired_side} position (INVERTED signal)...")
                        place_market_order(TRADE_SYMBOL, side=desired_side, sl=desired_sl, tp=desired_tp or 0.0)
                    else:
                        print(f"[{now_utc()}] WARN: Desired {desired_side} but SL is 0.0 → Not opening.")

            # 5) Exit/Trail management on their own TFs
            pos_details = get_current_position_details(TRADE_SYMBOL)
            if pos_details["side"] in {"long","short"}:
                # RSI exit may close the position immediately
                if sl_method in {"rsi_exit", "hybrid_atr_rsi"} and exit_cfg.get("enabled", False):
                    if maybe_rsi_exit(TRADE_SYMBOL, pos_details, exit_cfg):
                        pass  # closed
                    else:
                        if sl_method == "hybrid_atr_rsi":
                            pos_details = get_current_position_details(TRADE_SYMBOL)
                            if pos_details["side"] in {"long","short"}:
                                maybe_trail_position(TRADE_SYMBOL, pos_details, trail_cfg)
                else:
                    # Pure ATR trailing
                    if sl_method == "atr_trailing":
                        maybe_trail_position(TRADE_SYMBOL, pos_details, trail_cfg)

            # 6) Build the set of TFs to wake on and wait until ANY advances
            tf_map = {}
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
