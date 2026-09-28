#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
orchestrator_signal.py — Orchestrator for justchart.py (MA/Bollinger/ATR strategy)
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
RISK_PERCENT        = 0.5       
FALLBACK_VOLUME_LOTS = 0.1      

MAGIC               = 0
comment = "auto"

# Timeouts
JUSTCHART_TIMEOUT_S = 600

# Wait fallback if interval invalid
WAIT_TF_FALLBACK    = "M1"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.environ["MT5_PATH"] = r"C:\Alpari MT5_F\terminal64.exe"

MIN_SL_BUMP_POINTS  = 10   
USE_TRAILING_INSTEAD_OF_TP = True
TRAIL_ATR_MULTIPLIER       = 1.2   

# ========= Strategy-specific parameters =========
SL_ATR_MULTIPLIER      = 1.2   
SL_MIN_DIST_PIPS       = 120
TRIG3_EXTRA_SL_PIPS    = 120

BOLLINGER_DIST         = 0.0
MAX_TP_DISTANCE_PIPS   = 250
TP_ATR_MULTIPLIER      = 1.8

# ========= FREERISK mode =========
FREERISK_ENABLED           = False
FREERISK_PARTIAL_CLOSE_LOT = 0.05
FREERISK_TRAIL_ATR_MULT    = 1.0
FREERISK_STATE_FILE        = os.path.join(BASE_DIR, f"{SYMBOL}_freerisk_state.json")

# ========= Time / Session =========
RESTRICT_TRADING_HOURS = False

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
SESSION_START = dt_time(8, 30)
SESSION_END   = dt_time(19, 30)

def is_within_trading_hours() -> bool:
    now_utc_dt = datetime.now(timezone.utc)
    now_tehran = now_utc_dt.astimezone(TEHRAN_TZ)
    t = now_tehran.time()
    return SESSION_START <= t <= SESSION_END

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

def last_closed_bar_time(symbol: str, tf_const):
    rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, 3)
    if rates is None or len(rates) < 2:
        return None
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
                print(f"[{now_utc()}] New {k.upper()} candle detected.")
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
        cmd, cwd=BASE_DIR, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", creationflags=creationflags,
    )
    try:
        out, err = p.communicate(timeout=timeout)
        rc = p.returncode
        print(f"[{now_utc()}] {pyfile} exit={rc}")
        if out: print("----- stdout -----\n", out.strip(), "\n------------------")
        if err: print("----- stderr -----\n", err.strip(), "\n------------------")
        return (rc, False, out, err)
    except subprocess.TimeoutExpired:
        print(f"[{now_utc()}] TIMEOUT: {pyfile} exceeded {timeout}s.")
        p.kill()
        return (-9, True, "", "timeout")

# ========= REPORTING =========
REPORT_ENABLED = True
TRADE_REPORT_FILE = os.path.join(BASE_DIR, f"{SYMBOL}_trade_report.csv")
OPEN_TRADES_STATE_FILE = os.path.join(BASE_DIR, f"{SYMBOL}_open_trades_state.json")

def _fmt_pct(p: float) -> str: return f"{p:+.2f}%"

def _rule_from_entry_trigger(entry_trigger: str) -> int:
    t = (entry_trigger or "").strip().lower()
    return {"buy_trig1": 1, "buy_trig2": 2, "buy_trig3": 3, "sell_trig1": 4, 
            "sell_trig2": 5, "sell_trig3": 6, "buy_trig_between": 7, "sell_trig_between": 8}.get(t, 0)

def _load_open_trades_state() -> dict:
    try:
        if os.path.exists(OPEN_TRADES_STATE_FILE):
            with open(OPEN_TRADES_STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f) or {}
    except: pass
    return {}

def _save_open_trades_state(st: dict) -> None:
    try:
        with open(OPEN_TRADES_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=2)
    except Exception as e: print(f"[{now_utc()}] WARN: cannot save open trades state: {e}")

def _ensure_report_header() -> None:
    if not REPORT_ENABLED: return
    try:
        if not os.path.exists(TRADE_REPORT_FILE):
            with open(TRADE_REPORT_FILE, "w", encoding="utf-8") as f:
                f.write("open_time_utc,ticket,side,rule,volume,profit_pct\n")
    except Exception as e: print(f"[{now_utc()}] WARN: cannot init report file: {e}")

def _append_report_row(open_time_utc: str, ticket: int, side: str, rule: int, volume: float, profit_pct: str) -> None:
    if not REPORT_ENABLED: return
    _ensure_report_header()
    try:
        line = f"{open_time_utc},{int(ticket)},{side},{int(rule)},{float(volume)},{profit_pct}\n"
        with open(TRADE_REPORT_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception as e: print(f"[{now_utc()}] WARN: cannot append report row: {e}")

def _find_new_position_ticket(symbol: str, comment: str, side: str, volume: float) -> int | None:
    try:
        plist = mt5.positions_get(symbol=symbol)
        if not plist: return None
        want_type = mt5.POSITION_TYPE_BUY if side == "long" else mt5.POSITION_TYPE_SELL
        best = None
        for p in plist:
            if p.type != want_type or (p.comment or "") != (comment or "") or abs(float(p.volume) - float(volume)) > 1e-9:
                continue
            pt = getattr(p, "time", 0) or 0
            if best is None or pt > best[0]: best = (pt, int(p.ticket))
        return best[1] if best else None
    except: return None

def _get_deals_for_position(position_ticket: int, days_back: int = 30):
    utc_to = datetime.now(timezone.utc)
    utc_from = utc_to - timedelta(days=days_back)
    deals = mt5.history_deals_get(utc_from, utc_to)
    if not deals: return []
    out = []
    for d in deals:
        pos_id = getattr(d, "position_id", None)
        pos    = getattr(d, "position", None)
        if (pos_id is not None and int(pos_id) == int(position_ticket)) or (pos is not None and int(pos) == int(position_ticket)):
            out.append(d)
    return out

def _summarize_closed_position(position_ticket: int, days_back: int = 30):
    deals = _get_deals_for_position(position_ticket, days_back=days_back)
    if not deals: return None
    net = sum(float(getattr(d, "profit", 0.0) or 0.0) + float(getattr(d, "swap", 0.0) or 0.0) + float(getattr(d, "commission", 0.0) or 0.0) for d in deals)
    return net

def _track_open_trade(symbol: str, ticket: int, side: str, rule: int, entry_trigger: str, volume: float) -> None:
    if not REPORT_ENABLED: return
    st = _load_open_trades_state()
    st.setdefault("open_trades", {})
    st.setdefault("last_close_balance", 0.0)
    st["open_trades"][str(int(ticket))] = {
        "symbol": symbol, "ticket": int(ticket), "side": side, "rule": int(rule),
        "entry_trigger": (entry_trigger or ""), "volume": float(volume), "opened_at_utc": now_utc(),
    }
    if float(st.get("last_close_balance") or 0.0) <= 0:
        try:
            acc = mt5.account_info()
            if acc: st["last_close_balance"] = float(acc.balance)
        except: pass
    st["updated_at"] = now_utc()
    _save_open_trades_state(st)

def _reconcile_trade_journal(symbol: str, current_positions: list[dict]) -> None:
    if not REPORT_ENABLED: return
    st = _load_open_trades_state()
    tracked = st.get("open_trades", {}) or {}
    open_tickets_now = set(int(p["ticket"]) for p in (current_positions or []))
    baseline = float(st.get("last_close_balance") or 0.0)
    
    if baseline <= 0:
        try:
            acc = mt5.account_info()
            if acc:
                baseline = float(acc.balance)
                st["last_close_balance"] = baseline
                _save_open_trades_state(st)
        except: pass

    closed_tickets = sorted([int(tk) for tk in tracked.keys() if int(tk) not in open_tickets_now])
    if not closed_tickets: return

    for tk in closed_tickets:
        rec = tracked.get(str(tk), {}) or {}
        open_time_utc = rec.get("opened_at_utc") or ""
        side = rec.get("side") or ""
        rule = int(rec.get("rule") or 0)
        volume = float(rec.get("volume") or 0.0)
        net_profit = _summarize_closed_position(tk, days_back=30)
        
        if net_profit is None:
            continue

        baseline = float(st.get("last_close_balance") or 0.0)
        pct = (float(net_profit) / baseline) * 100.0 if baseline > 0 else 0.0
        profit_pct_str = _fmt_pct(pct)

        _append_report_row(open_time_utc, int(tk), side, rule, volume, profit_pct_str)
        if baseline > 0: st["last_close_balance"] = baseline + float(net_profit)
        tracked.pop(str(tk), None)

    st["open_trades"] = tracked
    st["updated_at"] = now_utc()
    _save_open_trades_state(st)

# ========= FREERISK state =========
def _load_freerisk_state() -> dict:
    try:
        if os.path.exists(FREERISK_STATE_FILE):
            with open(FREERISK_STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f) or {}
    except: pass
    return {}

def _save_freerisk_state(st: dict) -> None:
    try:
        with open(FREERISK_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=2)
    except: pass

def _freerisk_key(ticket: int) -> str: return str(int(ticket))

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
    if s and (s.visible or mt5.symbol_select(base, True)): return base
    cands = mt5.symbols_get()
    if not cands: raise RuntimeError("No symbols available from terminal.")
    for sym in cands:
        name = sym.name
        if name.upper().startswith(base.upper()) and (sym.visible or mt5.symbol_select(name, True)):
            return name
    raise RuntimeError(f"No visible symbol matching '{base}'.")

def get_positions(symbol: str) -> list[dict]:
    positions = mt5.positions_get(symbol=symbol)
    if not positions: return []
    out = []
    for pos in positions:
        side = "long" if pos.type == mt5.POSITION_TYPE_BUY else ("short" if pos.type == mt5.POSITION_TYPE_SELL else "none")
        out.append({
            "side": side, "ticket": pos.ticket, "volume": float(pos.volume),
            "sl": float(pos.sl), "tp": float(pos.tp), "price_open": float(pos.price_open), "comment": pos.comment or "",
        })
    return out

def close_position(symbol: str, ticket: int, side: str, volume: float) -> bool:
    tick = mt5.symbol_info_tick(symbol)
    if not tick: return False
    price = tick.bid if side == "long" else tick.ask
    req_type = mt5.ORDER_TYPE_SELL if side == "long" else mt5.ORDER_TYPE_BUY
    req = {
        "action": mt5.TRADE_ACTION_DEAL, "symbol": symbol, "volume": float(volume),
        "type": req_type, "position": ticket, "price": price,
        "deviation": DEVIATION_POINTS, "magic": MAGIC, "comment": f"auto:close {ticket}",
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    res = mt5.order_send(req)
    if res and res.retcode == mt5.TRADE_RETCODE_DONE:
        freerisk_forget(ticket)
        return True
    return False

def _normalize_volume(symbol: str, vol: float) -> float:
    info = mt5.symbol_info(symbol)
    if not info: return max(0.0, float(vol))
    vmin = float(getattr(info, "volume_min", 0.01) or 0.01)
    vmax = float(getattr(info, "volume_max", 100.0) or 100.0)
    vstep = float(getattr(info, "volume_step", vmin) or vmin)

    vol = float(vol)
    if vol <= 0: return vmin
    steps = int((vol - vmin) / vstep) if vol >= vmin else 0
    v = vmin + steps * vstep
    v = max(vmin, min(v, vmax))

    dec = 0
    if vstep < 1:
        s = f"{vstep:.10f}".rstrip("0")
        if "." in s: dec = len(s.split(".")[1])
    return round(v, dec)

def calc_risk_volume(symbol: str, side: str, entry_price: float, sl_price: float, risk_percent: float = 1.0) -> float:
    try:
        acc = mt5.account_info()
        info = mt5.symbol_info(symbol)
        if acc is None or info is None: return _normalize_volume(symbol, FALLBACK_VOLUME_LOTS)

        balance = float(acc.balance)
        risk_money = balance * (float(risk_percent) / 100.0)
        order_type = mt5.ORDER_TYPE_BUY if side == "long" else mt5.ORDER_TYPE_SELL

        profit_1lot = mt5.order_calc_profit(order_type, symbol, 1.0, entry_price, sl_price)
        if profit_1lot is None: return _normalize_volume(symbol, FALLBACK_VOLUME_LOTS)

        loss_1lot = abs(float(profit_1lot))
        if loss_1lot <= 0: return _normalize_volume(symbol, FALLBACK_VOLUME_LOTS)

        raw_vol = risk_money / loss_1lot
        return _normalize_volume(symbol, raw_vol)
    except:
        return _normalize_volume(symbol, FALLBACK_VOLUME_LOTS)

def place_market_order(symbol: str, side: str, sl: float, tp: float = 0.0, entry_trigger: str = "none", volume: float | None = None):
    info = mt5.symbol_info(symbol)
    tick = mt5.symbol_info_tick(symbol)
    if info is None or tick is None: raise RuntimeError("mt5 info returned None")
    
    point, digits = info.point, info.digits
    spread_points = int(abs(tick.ask - tick.bid) / point)
    if spread_points > MAX_SPREAD_POINTS: raise RuntimeError(f"Spread too wide: {spread_points} > {MAX_SPREAD_POINTS}")

    sl_rounded = round(float(sl), digits) if sl else 0.0
    tp_rounded = 0.0 if USE_TRAILING_INSTEAD_OF_TP else round(float(tp or 0.0), digits)
    price = tick.ask if side == "long" else tick.bid

    if volume is None:
        if USE_RISK_BASED_LOTS and sl_rounded > 0:
            volume = calc_risk_volume(symbol, side, entry_price=float(price), sl_price=float(sl_rounded), risk_percent=RISK_PERCENT)
        else: volume = FALLBACK_VOLUME_LOTS
    volume = _normalize_volume(symbol, float(volume))

    safe_trigger = (entry_trigger or "none").lower()
    trig = "".join(ch if ch.isalnum() else "_" for ch in safe_trigger)[:12]
    symtag = "".join(ch if ch.isalnum() else "_" for ch in symbol)[:8]
    comment = f"a_{symtag}_{trig}"[:31]

    req = {
        "action": mt5.TRADE_ACTION_DEAL, "symbol": symbol, "volume": float(volume),
        "type": mt5.ORDER_TYPE_BUY if side == "long" else mt5.ORDER_TYPE_SELL,
        "price": round(float(price), digits), "sl": sl_rounded, "tp": tp_rounded,
        "deviation": DEVIATION_POINTS, "magic": MAGIC, "comment": comment, "type_filling": mt5.ORDER_FILLING_IOC,
    }

    res = mt5.order_send(req)
    if not res or res.retcode != mt5.TRADE_RETCODE_DONE:
        raise RuntimeError(f"order_send() failed: {mt5.last_error()}")
    
    freerisk_set_active(res.order, False)
    try:
        pos_ticket = _find_new_position_ticket(symbol, comment=comment, side=side, volume=volume) or int(res.order)
        rule = _rule_from_entry_trigger(safe_trigger)
        _track_open_trade(symbol, int(pos_ticket), side, rule, safe_trigger, float(volume))
    except Exception as e: print(f"[{now_utc()}] WARN: reporting OPEN tracking failed: {e}")
    return res.order

def modify_position_sltp(symbol: str, ticket: int, new_sl: float, new_tp: float, comment: str):
    info = mt5.symbol_info(symbol)
    if not info: return False
    digits = info.digits
    req = {
        "action": mt5.TRADE_ACTION_SLTP, "symbol": symbol, "position": ticket,
        "sl": round(float(new_sl), digits) if new_sl else 0.0, "tp": round(float(new_tp), digits) if new_tp else 0.0,
        "magic": MAGIC, "comment": comment,
    }
    res = mt5.order_send(req)
    return res and res.retcode == mt5.TRADE_RETCODE_DONE

def calc_virtual_tp_from_signal(pos: dict, sig: dict) -> float:
    side = pos.get("side")
    if side not in {"long", "short"}: return 0.0
    info = mt5.symbol_info(sig.get("symbol") or SYMBOL) or mt5.symbol_info(SYMBOL)
    if not info: return 0.0
    
    entry_price = float(pos.get("price_open") or 0.0)
    atr_val = float(sig.get("atr", 0.0) or 0.0)
    bb = sig.get("bollinger") or {}
    upper, lower = float(bb.get("upper", 0.0) or 0.0), float(bb.get("lower", 0.0) or 0.0)
    
    if entry_price <= 0 or atr_val <= 0 or upper <= 0 or lower <= 0: return 0.0

    if side == "long":
        base_tp = upper - BOLLINGER_DIST * atr_val
        if base_tp <= entry_price: base_tp = entry_price + TP_ATR_MULTIPLIER * atr_val
        dist_pips = (base_tp - entry_price) / info.point
        return (entry_price + TP_ATR_MULTIPLIER * atr_val) if dist_pips > MAX_TP_DISTANCE_PIPS else base_tp

    base_tp = lower + BOLLINGER_DIST * atr_val
    if base_tp >= entry_price: base_tp = entry_price - TP_ATR_MULTIPLIER * atr_val
    dist_pips = (entry_price - base_tp) / info.point
    return (entry_price - TP_ATR_MULTIPLIER * atr_val) if dist_pips > MAX_TP_DISTANCE_PIPS else base_tp

def freerisk_maybe_partial_and_trail(symbol: str, pos: dict, sig: dict) -> None:
    if not FREERISK_ENABLED: return
    side = pos.get("side")
    if side not in {"long", "short"}: return

    info, tick = mt5.symbol_info(symbol), mt5.symbol_info_tick(symbol)
    if not info or not tick: return
    
    ticket = int(pos["ticket"])
    vol, atr_val = float(pos.get("volume") or 0.0), float(sig.get("atr", 0.0) or 0.0)
    if atr_val <= 0: return

    price_now = tick.bid if side == "long" else tick.ask
    active = freerisk_is_active(ticket)

    if not active:
        vtp = calc_virtual_tp_from_signal(pos, sig)
        if vtp > 0.0:
            tp_hit = (price_now >= vtp) if side == "long" else (price_now <= vtp)
            if tp_hit:
                partial = min(FREERISK_PARTIAL_CLOSE_LOT, vol)
                if not close_position(symbol, ticket, side, partial): return
                time.sleep(0.6)
                
                tick2 = mt5.symbol_info_tick(symbol)
                if not tick2: return
                price_now = tick2.bid if side == "long" else tick2.ask

                new_sl = (price_now - FREERISK_TRAIL_ATR_MULT * atr_val) if side == "long" else (price_now + FREERISK_TRAIL_ATR_MULT * atr_val)
                if side == "long" and new_sl >= price_now: new_sl = price_now - atr_val
                if side == "short" and new_sl <= price_now: new_sl = price_now + atr_val

                if modify_position_sltp(symbol, ticket, new_sl=new_sl, new_tp=0.0, comment="auto:freerisk_start"):
                    freerisk_set_active(ticket, True)
                return

    if active:
        target_sl = (price_now - FREERISK_TRAIL_ATR_MULT * atr_val) if side == "long" else (price_now + FREERISK_TRAIL_ATR_MULT * atr_val)
        cur_sl = float(pos.get("sl") or 0.0)
        tighten = (target_sl > cur_sl + MIN_SL_BUMP_POINTS*info.point) if side == "long" else (target_sl < cur_sl - MIN_SL_BUMP_POINTS*info.point)
        
        if not tighten: return
        if (side == "long" and target_sl >= price_now) or (side == "short" and target_sl <= price_now): return

        modify_position_sltp(symbol, ticket, new_sl=target_sl, new_tp=0.0, comment="auto:freerisk_trail")

def maybe_trail_sl_atr(symbol: str, pos: dict, sig: dict) -> None:
    if not USE_TRAILING_INSTEAD_OF_TP: return
    side = pos.get("side")
    if side not in {"long", "short"}: return
    ticket = int(pos["ticket"])
    if FREERISK_ENABLED and freerisk_is_active(ticket): return

    atr_val = float(sig.get("atr", 0.0) or 0.0)
    info, tick = mt5.symbol_info(symbol), mt5.symbol_info_tick(symbol)
    if not info or not tick or atr_val <= 0: return

    price_now = tick.bid if side == "long" else tick.ask
    cur_sl = float(pos.get("sl") or 0.0)
    target_sl = (price_now - TRAIL_ATR_MULTIPLIER * atr_val) if side == "long" else (price_now + TRAIL_ATR_MULTIPLIER * atr_val)

    tighten = (target_sl > cur_sl + MIN_SL_BUMP_POINTS*info.point) if side == "long" else (target_sl < cur_sl - MIN_SL_BUMP_POINTS*info.point)
    if not tighten:
        if float(pos.get("tp") or 0.0) != 0.0:
            modify_position_sltp(symbol, ticket, new_sl=cur_sl, new_tp=0.0, comment="auto:tp_remove")
        return
    if (side == "long" and target_sl >= price_now) or (side == "short" and target_sl <= price_now): return

    modify_position_sltp(symbol, ticket, new_sl=target_sl, new_tp=0.0, comment="auto:atr_trail")

# ========= Main loop =========
def main():
    print(f"[{now_utc()}] Orchestrator (strategy) starting for {SYMBOL}")
    mt5_bootstrap(SYMBOL, force_path=r"C:\Alpari MT5_F\terminal64.exe")

    _ensure_report_header()
    TRADE_SYMBOL = resolve_symbol(SYMBOL)
    tf_const_default = tf_payload_to_mt5(WAIT_TF_FALLBACK)
    if tf_const_default is None: return

    while True:
        try:
            if RESTRICT_TRADING_HOURS and not is_within_trading_hours():
                time.sleep(60)
                continue

            positions = get_positions(TRADE_SYMBOL)
            _reconcile_trade_journal(TRADE_SYMBOL, positions)

            long_positions = [p for p in positions if p["side"] == "long"]
            short_positions = [p for p in positions if p["side"] == "short"]
            has_long, has_short = len(long_positions) > 0, len(short_positions) > 0

            rc, tmo, _, _ = run_script(JUSTCHART_PY, timeout=JUSTCHART_TIMEOUT_S)
            if tmo or rc != 0:
                time.sleep(30)
                continue

            sig_path = os.path.join(BASE_DIR, SIGNAL_JSON)
            if not os.path.exists(sig_path):
                time.sleep(30)
                continue

            with open(sig_path, "r", encoding="utf-8") as f: sig = json.load(f)

            desired_side     = (sig.get("side") or "neutral").strip().lower()
            desired_sl       = float(sig.get("sl_initial", sig.get("sl", 0.0)))
            desired_tp       = float(sig.get("tp", 0.0))  
            is_range_zone    = bool(sig.get("is_range_zone", False))
            reason           = sig.get("reason", "N/A")
            interval_str     = (sig.get("interval") or "").strip().lower()
            trigger_tf       = tf_payload_to_mt5(interval_str) or tf_const_default
            entry_trigger    = (sig.get("entry_trigger") or "none").strip().lower()

            # ---------- Reconcile (HEDGING LOGIC) ----------
            if desired_side == "long":
                if not has_long:
                    if not is_range_zone and desired_sl != 0.0:
                        place_market_order(TRADE_SYMBOL, side="long", sl=desired_sl, tp=(0.0 if USE_TRAILING_INSTEAD_OF_TP else desired_tp), entry_trigger=entry_trigger)
                elif FREERISK_ENABLED and not is_range_zone and entry_trigger != "none":
                    if any(freerisk_is_active(int(p["ticket"])) for p in long_positions) and desired_sl != 0.0:
                        place_market_order(TRADE_SYMBOL, side="long", sl=desired_sl, tp=(0.0 if USE_TRAILING_INSTEAD_OF_TP else desired_tp), entry_trigger=entry_trigger)

            elif desired_side == "short":
                if not has_short:
                    if not is_range_zone and desired_sl != 0.0:
                        place_market_order(TRADE_SYMBOL, side="short", sl=desired_sl, tp=(0.0 if USE_TRAILING_INSTEAD_OF_TP else desired_tp), entry_trigger=entry_trigger)
                elif FREERISK_ENABLED and not is_range_zone and entry_trigger != "none":
                    if any(freerisk_is_active(int(p["ticket"])) for p in short_positions) and desired_sl != 0.0:
                        place_market_order(TRADE_SYMBOL, side="short", sl=desired_sl, tp=(0.0 if USE_TRAILING_INSTEAD_OF_TP else desired_tp), entry_trigger=entry_trigger)

            # ---------- Manage SL (Trailing for ALL positions) ----------
            positions = get_positions(TRADE_SYMBOL)
            for p in positions: freerisk_maybe_partial_and_trail(TRADE_SYMBOL, p, sig)
            positions = get_positions(TRADE_SYMBOL)
            for p in positions: maybe_trail_sl_atr(TRADE_SYMBOL, p, sig)

            _reconcile_trade_journal(TRADE_SYMBOL, get_positions(TRADE_SYMBOL))

            tf_map = {(interval_str or WAIT_TF_FALLBACK).lower(): trigger_tf}
            wait_until_any_new_candle(TRADE_SYMBOL, tf_map)

        except KeyboardInterrupt:
            break
        except Exception as e:
            time.sleep(10)

    mt5.shutdown()

if __name__ == "__main__":
    main()