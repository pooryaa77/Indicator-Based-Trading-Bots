#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
orchestrator_signal.py — Orchestrator for justchart.py (MQL5 Logic + Selectable SL Method)

Flow per cycle:
  1) Run justchart.py       → produces XAUUSD_signal.json (direction only)
  2) Read signal (side, interval)
  3) Get current position state (long, short, none) + Current SL/TP
  4) If SL_METHOD == 'ATR_TRAIL': manage Trailing Stop using ATR chandelier
     If SL_METHOD == 'ATR_FIXED' : no trailing; SL stays at initial ATR
  5) Reconcile state based on signal (Close on opposite/neutral, Enter on signal)
     - Calculate initial ATR SL + Fixed TP when entering
  6) Wait until next CLOSED candle (based on signal "interval") → repeat
"""

import os, sys, time, json, platform, subprocess, signal
from datetime import datetime, timezone
from typing import Optional, Tuple
import MetaTrader5 as mt5
import pandas as pd  # Needed for ATR calculation

# --- Assuming mt5_bootstrap.py exists in the same directory ---
try:
    from mt5_bootstrap import mt5_bootstrap
except ImportError:
    print("ERROR: mt5_bootstrap.py not found. Please ensure it's in the same directory.")
    sys.exit(1)

# =========
# Config
# =========
SYMBOL               = "XAUUSD"
SIGNAL_JSON          = f"{SYMBOL}_signal.json"
JUSTCHART_PY         = "justchart.py"

# --- SL Method Switch ---
#   'ATR_FIXED' : initial SL = ATR * ATR_MULTIPLIER. No trailing thereafter.
#   'ATR_TRAIL' : initial SL = ATR * ATR_MULTIPLIER, then chandelier trailing each closed bar.
SL_METHOD            = "ATR_TRAIL"   # <-- choose: 'ATR_FIXED' or 'ATR_TRAIL'
ALLOWED_SL_METHODS   = {"ATR_FIXED", "ATR_TRAIL"}

# Execution guardrails
MAX_SPREAD_POINTS    = 300
DEVIATION_POINTS     = 80
VOLUME_LOTS          = 0.01  # initial lots
MAGIC                = 40615

# --- SL/TP Config ---
ATR_TIMEFRAME        = "1m"   # Timeframe for ATR calculation (initial SL and trailing)
ATR_PERIOD           = 14
ATR_MULTIPLIER       = 1.5    # both for initial SL and the trailing offset
TP_POINTS            = 1000   # Fixed TP distance in points (server points)

# Trailing nuances (only applies when SL_METHOD == 'ATR_TRAIL')
# The trailing rule below already requires new SL to be:
#  - LONG: above entry and above current SL
#  - SHORT: below entry and below current SL
# If you want to require a minimum improvement step, set TRAIL_MIN_STEP_POINTS > 0
TRAIL_MIN_STEP_POINTS = 0     # e.g., 20 points to avoid tiny updates (0 = use 1 'point' minimum)

# Timeouts
JUSTCHART_TIMEOUT_S  = 600

# Wait fallback (should match ATR_TIMEFRAME ideally)
WAIT_TF_FALLBACK     = "M1"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# --- IMPORTANT: Set your MT5 terminal path here ---
mt5_terminal_path = r"C:\MT5_A\terminal64.exe"  # Example path, CHANGE THIS
if not os.path.exists(mt5_terminal_path):
    print(f"ERROR: MT5 terminal path not found: {mt5_terminal_path}")
    print("Please set the correct path in autotrade.py")
    sys.exit(1)
os.environ["MT5_PATH"] = mt5_terminal_path

# =========
# Utilities
# =========
def now_utc(): return datetime.now(timezone.utc).isoformat()

def tf_payload_to_mt5(interval_payload: str):
    s = (interval_payload or "").strip().lower()
    return {"1m": mt5.TIMEFRAME_M1, "m1": mt5.TIMEFRAME_M1,
            "5m": mt5.TIMEFRAME_M5, "m5": mt5.TIMEFRAME_M5,
            "15m": mt5.TIMEFRAME_M15, "m15": mt5.TIMEFRAME_M15,
            "1h": mt5.TIMEFRAME_H1, "h1": mt5.TIMEFRAME_H1,
            "2h": mt5.TIMEFRAME_H2, "h2": mt5.TIMEFRAME_H2,
            "4h": mt5.TIMEFRAME_H4, "h4": mt5.TIMEFRAME_H4,
            "1d": mt5.TIMEFRAME_D1, "d1": mt5.TIMEFRAME_D1}.get(s, None)

def tf_payload_seconds(interval_payload: str) -> int:
    s = (interval_payload or "").strip().lower()
    return {"1m": 60, "m1": 60, "5m": 300, "m5": 300, "15m": 900, "m15": 900,
            "1h": 3600, "h1": 3600, "2h": 7200, "h2": 7200, "4h": 14400, "h4": 14400,
            "1d": 86400, "d1": 86400}.get(s, 60)  # Default to 60s (M1)

def last_closed_bar_time(symbol: str, tf_const):
    rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, 3)
    if rates is None or len(rates) < 2: return None
    return int(rates[-2]["time"])  # [-2] is the last fully closed bar

def wait_next_candle_or_timeout(symbol: str, tf_const, interval_str: str, max_wait_sec: int | None = None, poll_sec: int = 1):
    start = time.time()
    tf_secs = tf_payload_seconds(interval_str)
    if max_wait_sec is None:
        max_wait_sec = max(tf_secs * 3 + 15, 180)
    prev = last_closed_bar_time(symbol, tf_const)
    if prev is None:
        print(f"[{now_utc()}] WARN: Could not get last_closed_bar_time. Waiting 5s.")
        time.sleep(5)
        return False
    print(f"[{now_utc()}] Waiting for next {interval_str.upper()} candle (after {datetime.fromtimestamp(prev, timezone.utc)})...")
    while True:
        time.sleep(poll_sec)
        cur = last_closed_bar_time(symbol, tf_const)
        if cur and cur > prev:
            print(f"[{now_utc()}] New candle detected at {datetime.fromtimestamp(cur, timezone.utc)}.")
            return True
        if (time.time() - start) >= max_wait_sec:
            print(f"[{now_utc()}] No new candle detected within timeout ({int(max_wait_sec)}s). Proceeding.")
            return False

def run_script(pyfile: str, args: list[str] = None, timeout: int = 600):
    args = args or []
    cmd = [sys.executable, os.path.join(BASE_DIR, pyfile), *args]
    print(f"[{now_utc()}] Running: {' '.join(cmd)}")
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if platform.system() == "Windows" else 0
    p = subprocess.Popen(cmd, cwd=BASE_DIR, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace",
                         creationflags=creationflags)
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
        pid = p.pid
        try:
            if platform.system() == "Windows":
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                               check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                os.killpg(os.getpgid(pid), signal.SIGKILL)
        except Exception as e_kill:
            print(f"[{now_utc()}] Error terminating process {pid}: {e_kill}")
            try:
                p.kill()
            except Exception as e_kill2:
                print(f"[{now_utc()}] Fallback kill failed for {pid}: {e_kill2}")
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            print(f"[{now_utc()}] Process {pid} did not terminate after kill attempt.")
        return (-9, True, "", "timeout")

# =========
# MT5 helpers
# =========
def resolve_symbol(base: str) -> str:
    s = mt5.symbol_info(base)
    if s and (s.visible or mt5.symbol_select(base, True)): return base
    cands = mt5.symbols_get()
    if not cands: raise RuntimeError("No symbols from terminal.")
    for sym in cands:
        name = sym.name
        if name.upper().startswith(base.upper()) and (sym.visible or mt5.symbol_select(name, True)):
            return name
    raise RuntimeError(f"No visible symbol matching '{base}'. Add it in Market Watch or check broker suffix.")

def get_current_position_details(symbol: str) -> dict:
    positions = mt5.positions_get(symbol=symbol)
    if positions is None:
        print(f"[{now_utc()}] WARN: mt5.positions_get returned None. Error: {mt5.last_error()}")
        return {"side": "none", "ticket": None, "volume": 0.0, "sl": 0.0, "tp": 0.0, "open_price": 0.0}
    if len(positions) == 0:
        return {"side": "none", "ticket": None, "volume": 0.0, "sl": 0.0, "tp": 0.0, "open_price": 0.0}
    pos = positions[0]  # one position per symbol
    side = "long" if pos.type == mt5.POSITION_TYPE_BUY else "short" if pos.type == mt5.POSITION_TYPE_SELL else "none"
    return {"side": side, "ticket": pos.ticket, "volume": pos.volume,
            "sl": pos.sl, "tp": pos.tp, "open_price": pos.price_open}

def close_position(symbol: str, ticket: int, side: str, volume: float) -> bool:
    print(f"[{now_utc()}] Attempting to close {side} position, ticket={ticket}...")
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        print(f"[{now_utc()}] WARN: Could not get tick to close {ticket}. MT5 error: {mt5.last_error()}")
        return False
    price = tick.bid if side == "long" else tick.ask
    req_type = mt5.ORDER_TYPE_SELL if side == "long" else mt5.ORDER_TYPE_BUY
    req = {"action": mt5.TRADE_ACTION_DEAL, "symbol": symbol, "volume": float(volume), "type": req_type,
           "position": ticket, "price": price, "deviation": DEVIATION_POINTS, "magic": MAGIC,
           "comment": f"auto:close {ticket}", "type_filling": mt5.ORDER_FILLING_IOC}
    res = mt5.order_send(req)
    if res is None:
        print(f"[{now_utc()}] ERROR closing {ticket}: order_send() returned None. Error: {mt5.last_error()}")
        return False
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        if res.retcode in [mt5.TRADE_RETCODE_POSITION_CLOSED, mt5.TRADE_RETCODE_NO_CHANGES, mt5.TRADE_RETCODE_REJECT]:
            print(f"[{now_utc()}] Info closing {ticket}: possibly already closed or rejected (retcode={res.retcode})")
            return True
        print(f"[{now_utc()}] ERROR closing {ticket}: retcode={res.retcode}, comment={res.comment}")
        return False
    print(f"[{now_utc()}] Position {ticket} close order sent successfully.")
    return True

def calculate_atr(symbol: str, interval: str, period: int) -> Optional[float]:
    tf_const = tf_payload_to_mt5(interval)
    if tf_const is None: return None
    num_bars_atr = period + 30 + 1
    rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, num_bars_atr)
    if rates is None or len(rates) < period + 1: return None
    df = pd.DataFrame(rates)[['high', 'low', 'close']]
    high_low  = df['high'] - df['low']
    high_close = (df['high'] - df['close'].shift(1)).abs()
    low_close  = (df['low']  - df['close'].shift(1)).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1/period, adjust=False, min_periods=period).mean()
    if atr.empty or pd.isna(atr.iloc[-2]): return None
    return float(atr.iloc[-2])  # last closed bar

def place_market_order(symbol: str, side: str, atr_value: float):
    info = mt5.symbol_info(symbol)
    if info is None: raise RuntimeError("mt5.symbol_info() returned None")
    point = info.point; digits = info.digits; stops_level = info.trade_stops_level
    tick = mt5.symbol_info_tick(symbol)
    if tick is None: raise RuntimeError("mt5.symbol_info_tick() returned None")
    spread_points = int(abs(tick.ask - tick.bid) / point)
    if spread_points > MAX_SPREAD_POINTS: raise RuntimeError(f"Spread too wide: {spread_points} > {MAX_SPREAD_POINTS}")

    sl_distance_points = atr_value / point * ATR_MULTIPLIER
    tp_distance_points = TP_POINTS

    price = tick.ask if side == "long" else tick.bid
    if side == "long":
        sl_price = price - sl_distance_points * point
        tp_price = price + tp_distance_points * point
        min_sl = tick.bid - stops_level * point
        if sl_price > min_sl: sl_price = min_sl
        min_tp = tick.ask + stops_level * point
        if tp_price < min_tp and TP_POINTS > 0: tp_price = min_tp
    else:
        sl_price = price + sl_distance_points * point
        tp_price = price - tp_distance_points * point
        max_sl = tick.ask + stops_level * point
        if sl_price < max_sl: sl_price = max_sl
        max_tp = tick.bid - stops_level * point
        if tp_price > max_tp and TP_POINTS > 0: tp_price = max_tp

    sl_rounded = round(sl_price, digits)
    tp_rounded = round(tp_price, digits) if TP_POINTS > 0 else 0.0

    req = {"action": mt5.TRADE_ACTION_DEAL, "symbol": symbol, "volume": float(VOLUME_LOTS),
           "type": mt5.ORDER_TYPE_BUY if side == "long" else mt5.ORDER_TYPE_SELL,
           "price": round(price, digits), "sl": sl_rounded, "tp": tp_rounded,
           "deviation": DEVIATION_POINTS, "magic": MAGIC, "comment": f"auto:{symbol}",
           "type_filling": mt5.ORDER_FILLING_IOC}
    res = mt5.order_send(req)
    if res is None: raise RuntimeError(f"order_send() returned None: {mt5.last_error()}")
    if res.retcode != mt5.TRADE_RETCODE_DONE: raise RuntimeError(f"order_send() failed: retcode={res.retcode}, comment={res.comment}")
    print(f"[{now_utc()}] Order sent: ticket={res.order}, side={side}, sl={sl_rounded}, tp={tp_rounded} (ATR={atr_value:.{digits}f})")
    return res.order

def modify_position_sltp(symbol: str, ticket: int, side: str, new_sl: float, current_tp: float) -> bool:
    """Modifies only the Stop Loss, keeping the current Take Profit."""
    info = mt5.symbol_info(symbol)
    if info is None:
        print(f"[{now_utc()}] WARN: modify_position_sltp: Cannot get symbol info.")
        return False
    digits = info.digits; stops_level = info.trade_stops_level; point = info.point
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        print(f"[{now_utc()}] WARN: modify_position_sltp: Cannot get tick info.")
        return False

    sl_rounded = round(float(new_sl), digits) if new_sl != 0.0 else 0.0
    tp_rounded = round(float(current_tp), digits) if current_tp != 0.0 else 0.0

    if side == "long":
        min_allowable_sl = tick.bid - stops_level * point
        if sl_rounded > min_allowable_sl and sl_rounded != 0.0:
            sl_rounded = round(min_allowable_sl, digits)
    elif side == "short":
        max_allowable_sl = tick.ask + stops_level * point
        if sl_rounded < max_allowable_sl and sl_rounded != 0.0:
            sl_rounded = round(max_allowable_sl, digits)

    pos_info = get_current_position_details(symbol)
    if pos_info['ticket'] == ticket:
        current_sl_rounded = round(pos_info['sl'], digits) if pos_info['sl'] != 0.0 else 0.0
        current_tp_rounded = round(pos_info['tp'], digits) if pos_info['tp'] != 0.0 else 0.0
        min_step = max(info.point, TRAIL_MIN_STEP_POINTS * info.point)
        if abs(sl_rounded - current_sl_rounded) < min_step and abs(tp_rounded - current_tp_rounded) < info.point/2:
            print(f"[{now_utc()}] SL/TP already near target (Target SL={sl_rounded}, TP={tp_rounded}).")
            return True

    req = {"action": mt5.TRADE_ACTION_SLTP, "symbol": symbol, "position": ticket,
           "sl": sl_rounded, "tp": tp_rounded, "magic": MAGIC}
    res = mt5.order_send(req)
    if res is None:
        print(f"[{now_utc()}] ERROR modifying {ticket}: order_send() returned None. Error: {mt5.last_error()}")
        return False
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        if res.retcode == mt5.TRADE_RETCODE_NO_CHANGES:
            print(f"[{now_utc()}] No changes applied by server (SL={sl_rounded}, TP={tp_rounded}).")
            return True
        print(f"[{now_utc()}] ERROR modifying {ticket}: retcode={res.retcode}, Comment={res.comment}")
        return False

    print(f"[{now_utc()}] Position {ticket} modified: SL={sl_rounded}, TP={tp_rounded}")
    return True

# =========
# Trailing logic (only used if SL_METHOD == 'ATR_TRAIL')
# =========
def try_trailing_stop(symbol: str, side: str, ticket: int, current_sl: float, current_tp: float, open_price: float) -> bool:
    """Return True if a trailing update was attempted (and succeeded or deemed unnecessary)."""
    if side not in ("long", "short") or not ticket:
        return False

    current_atr = calculate_atr(symbol, ATR_TIMEFRAME, ATR_PERIOD)
    tf_const_atr = tf_payload_to_mt5(ATR_TIMEFRAME)
    rates_atr = mt5.copy_rates_from_pos(symbol, tf_const_atr, 0, 2) if tf_const_atr else None

    if current_atr is None or current_atr <= 0 or rates_atr is None or len(rates_atr) < 2:
        print(f"[{now_utc()}] WARN: Trailing skipped; ATR or rates unavailable.")
        return False

    info = mt5.symbol_info(symbol)
    if info is None:
        print(f"[{now_utc()}] WARN: Trailing skipped; no symbol info.")
        return False

    point = info.point
    digits = info.digits

    last_closed_high = rates_atr[-2]['high']
    last_closed_low  = rates_atr[-2]['low']
    atr_offset = current_atr * ATR_MULTIPLIER

    if side == "long":
        potential_new_sl = last_closed_high - atr_offset
        # Only trail up; must be above entry and above current SL
        if potential_new_sl > open_price and (current_sl == 0.0 or potential_new_sl > current_sl + max(point, TRAIL_MIN_STEP_POINTS * point)):
            return modify_position_sltp(symbol, ticket, side, round(potential_new_sl, digits), current_tp)
        else:
            print(f"[{now_utc()}] Trail LONG: no improvement (candidate={round(potential_new_sl, digits)}, current_sl={current_sl}).")
            return True

    else:  # short
        potential_new_sl = last_closed_low + atr_offset
        # Only trail down; must be below entry and below current SL
        if potential_new_sl < open_price and (current_sl == 0.0 or potential_new_sl < current_sl - max(point, TRAIL_MIN_STEP_POINTS * point)):
            return modify_position_sltp(symbol, ticket, side, round(potential_new_sl, digits), current_tp)
        else:
            print(f"[{now_utc()}] Trail SHORT: no improvement (candidate={round(potential_new_sl, digits)}, current_sl={current_sl}).")
            return True

# =========
# Main loop
# =========
def main():
    if SL_METHOD not in ALLOWED_SL_METHODS:
        print(f"FATAL: SL_METHOD must be one of {ALLOWED_SL_METHODS}, got '{SL_METHOD}'.")
        return

    print(f"[{now_utc()}] Orchestrator starting for {SYMBOL} | SL_METHOD={SL_METHOD} | ATR x {ATR_MULTIPLIER} | TP_POINTS={TP_POINTS}")
    mt5_bootstrap(SYMBOL, force_path=os.environ.get("MT5_PATH"))
    TRADE_SYMBOL = resolve_symbol(SYMBOL)
    print(f"[{now_utc()}] Using symbol: {TRADE_SYMBOL}")

    tf_const_wait_fallback = tf_payload_to_mt5(WAIT_TF_FALLBACK)
    if tf_const_wait_fallback is None:
        print(f"FATAL: Invalid WAIT_TF_FALLBACK '{WAIT_TF_FALLBACK}'.")
        return

    symbol_info = mt5.symbol_info(TRADE_SYMBOL)
    if not symbol_info:
        print(f"FATAL: Could not get symbol info for {TRADE_SYMBOL}")
        return

    while True:
        try:
            # 1) Current position state
            pos_details = get_current_position_details(TRADE_SYMBOL)
            current_side = pos_details["side"]
            current_sl   = pos_details["sl"]
            current_tp   = pos_details["tp"]
            pos_ticket   = pos_details["ticket"]
            pos_open     = pos_details["open_price"]

            # 2) Trailing (only if SL_METHOD == 'ATR_TRAIL')
            if SL_METHOD == "ATR_TRAIL" and current_side != "none" and pos_ticket:
                try_trailing_stop(TRADE_SYMBOL, current_side, pos_ticket, current_sl, current_tp, pos_open)

            # 3) Generate signal
            rc, tmo, _, _ = run_script(JUSTCHART_PY, timeout=JUSTCHART_TIMEOUT_S)
            if tmo or rc != 0:
                print(f"[{now_utc()}] WARN: {JUSTCHART_PY} failed/timed out. Waiting 30s...")
                time.sleep(30)
                continue

            # 4) Read signal
            sig_path = os.path.join(BASE_DIR, SIGNAL_JSON)
            if not os.path.exists(sig_path):
                print(f"[{now_utc()}] WARN: {SIGNAL_JSON} not found. Waiting 30s...")
                time.sleep(30)
                continue
            with open(sig_path, "r", encoding="utf-8") as f:
                sig = json.load(f)

            desired_side = (sig.get("side") or "neutral").strip().lower()
            desired_side = desired_side if desired_side in {"long", "short", "neutral"} else "neutral"
            reason = sig.get("reason", "N/A")
            interval_payload = (sig.get("interval") or "").strip().lower()
            tf_const_sig = tf_payload_to_mt5(interval_payload) or tf_const_wait_fallback
            interval_payload = interval_payload if tf_const_sig != tf_const_wait_fallback else WAIT_TF_FALLBACK

            # Refresh position after potential trailing
            pos_details = get_current_position_details(TRADE_SYMBOL)
            current_side = pos_details["side"]
            pos_ticket   = pos_details["ticket"]

            print(f"[{now_utc()}] State Check: Current={current_side}, Desired={desired_side}, Reason={reason}")

            # 5) Reconcile
            if desired_side == current_side:
                pass  # Hold
            elif current_side != "none" and (desired_side == "neutral" or desired_side != current_side):
                close_reason = "Neutral Signal" if desired_side == "neutral" else "Opposite Signal"
                print(f"[{now_utc()}] {close_reason} while holding {current_side}. Closing position {pos_ticket}...")
                close_position(TRADE_SYMBOL, pos_ticket, current_side, pos_details['volume'])
            elif desired_side != "neutral" and current_side == "none":
                current_atr = calculate_atr(TRADE_SYMBOL, ATR_TIMEFRAME, ATR_PERIOD)
                if current_atr is not None and current_atr > 0:
                    print(f"[{now_utc()}] Opening new {desired_side} position...")
                    try:
                        place_market_order(TRADE_SYMBOL, side=desired_side, atr_value=current_atr)
                    except Exception as e:
                        print(f"[{now_utc()}] ERROR placing order: {e}")
                else:
                    print(f"[{now_utc()}] WARN: Cannot open {desired_side} - Invalid ATR ({current_atr}).")

            # 6) Wait next candle
            wait_next_candle_or_timeout(TRADE_SYMBOL, tf_const_sig, interval_payload)

        except KeyboardInterrupt:
            print("\n[info] Interrupted by user.")
            break
        except Exception as e:
            print(f"[error] Main loop exception: {e}")
            import traceback; traceback.print_exc()
            print(f"[{now_utc()}] Recovering in 10 seconds...")
            time.sleep(10)

    mt5.shutdown()
    print(f"[{now_utc()}] Orchestrator stopped.")

if __name__ == "__main__":
    main()
