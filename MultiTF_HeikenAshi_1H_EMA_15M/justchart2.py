





#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
autotrade.py — Cross-Only Orchestrator for justchart.py

Fixes:
- DOES NOT close positions on side="neutral".
- Acts ONLY on fresh EMA crosses (trigger="long_cross"/"short_cross") when the cross agrees with HTF filter.
- Ignores bars with trigger="none" (HOLD).
- Optional: Skip trading when is_range_zone=True (controlled via SKIP_IN_RANGE).

Assumptions:
- justchart.py writes {SYMBOL}_signal.json with fields:
    {
      "symbol": "...",
      "interval": "15m",
      "generated_at": "...",
      "side": "neutral|long|short",
      "sl": float,
      "tp": 0.0,
      "reason": "Filter=..., State=..., Trigger=...",
      "is_range_zone": bool,
      "trigger": "none|long_cross|short_cross",
      "state_side": "long|short",
      "filter_side": "long|short",
      "debug": "..."
    }

- SL only. Exit/flip occurs on opposite cross agreed by filter.

Requires:
  pip install MetaTrader5

If you have mt5_bootstrap.py, you can set USE_BOOTSTRAP=True and adjust FORCE_PATH.
"""

import os, sys, json, time
from datetime import datetime, timezone
import subprocess
import MetaTrader5 as mt5

# =================
# CONFIG
# =================
SYMBOL            = "XAUUSD"
BASE_DIR          = os.path.dirname(os.path.abspath(__file__))
JUSTCHART_PATH    = os.path.join(BASE_DIR, "justchart.py")
SIGNAL_JSON       = os.path.join(BASE_DIR, f"{SYMBOL}_signal.json")

# Trade settings
VOLUME            = 0.10            # lot size
DEVIATION         = 25              # max slippage (points)
MAGIC             = 902187          # magic number for this strategy
ALLOWED_SPREAD_PT = 350             # guard: max spread in *points* (adjust for your broker)
SKIP_IN_RANGE     = False           # if True, don't trade when is_range_zone=True

# Retry / timing
SLEEP_ON_ERROR_SEC = 5.0

# Optional MT5 bootstrap
USE_BOOTSTRAP     = False
FORCE_PATH        = None  # e.g., r"C:\MT5_A\terminal64.exe"

# Map intervals to MT5 constants + seconds
TF_MAP = {
    "1m":  (mt5.TIMEFRAME_M1,   60),
    "5m":  (mt5.TIMEFRAME_M5,   300),
    "15m": (mt5.TIMEFRAME_M15,  900),
    "1h":  (mt5.TIMEFRAME_H1,   3600),
    "2h":  (mt5.TIMEFRAME_H2,   7200),
    "4h":  (mt5.TIMEFRAME_H4,   14400),
    "1d":  (mt5.TIMEFRAME_D1,   86400),
}


# =================
# Helpers
# =================
def log(msg: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    print(f"[{now}] {msg}", flush=True)


def run_justchart() -> int:
    """Run justchart.py once; return process exit code."""
    py = sys.executable
    cmd = [py, JUSTCHART_PATH]
    log(f"Running: {' '.join(cmd)}")
    try:
        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        log("ERROR: justchart.py timeout")
        return 1
    stdout = cp.stdout.strip()
    stderr = cp.stderr.strip()
    log("justchart.py exit=%d" % cp.returncode)
    if stdout:
        print("----- stdout -----")
        print(stdout)
        print("------------------")
    if stderr:
        print("----- stderr -----")
        print(stderr)
        print("------------------")
    return cp.returncode


def load_signal() -> dict | None:
    """Load last signal JSON."""
    try:
        with open(SIGNAL_JSON, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        log(f"ERROR: cannot read signal json: {e}")
        return None


def mt5_connect() -> bool:
    if USE_BOOTSTRAP:
        # Optional: bind to a specific terminal if you have a bootstrap util
        try:
            import mt5_bootstrap
            mt5_bootstrap.mt5_bootstrap(symbol=SYMBOL, force_path=FORCE_PATH)
        except Exception as e:
            log(f"WARN: bootstrap failed or not found: {e}")
    if mt5.initialize():
        info = mt5.account_info()
        if info:
            log(f"MT5 connected: login={info.login} server={info.server}")
        return True
    log(f"ERROR: MT5 initialize failed: {mt5.last_error()}")
    return False


def symbol_prepare(symbol: str) -> str | None:
    info = mt5.symbol_info(symbol)
    if info is None:
        syms = mt5.symbols_get()
        broker_sym = next((s.name for s in syms or [] if s.name.upper().startswith(symbol.upper())), None)
        if not broker_sym:
            log(f"ERROR: symbol {symbol} not found on broker.")
            return None
        symbol = broker_sym
    if not mt5.symbol_select(symbol, True):
        log(f"ERROR: mt5.symbol_select failed for {symbol}")
        return None
    return symbol


def symbol_spread_points(symbol: str) -> int:
    info = mt5.symbol_info(symbol)
    if not info:
        return 10**9
    return int(info.spread)  # in points


def get_open_position(symbol: str):
    """Return first open position dict for symbol (this EA), or None."""
    positions = mt5.positions_get(symbol=symbol)
    if not positions:
        return None
    # Prefer our magic, else first
    for p in positions:
        if p.magic == MAGIC:
            return p._asdict()
    return positions[0]._asdict()


def open_market(symbol: str, side: str, sl_price: float | None) -> bool:
    """
    Place a market order with SL (no TP).
    side: "long" or "short"
    """
    info = mt5.symbol_info(symbol)
    if not info:
        log("ERROR: symbol info unavailable")
        return False
    if not info.trade_mode in (mt5.SYMBOL_TRADE_MODE_FULL, mt5.SYMBOL_TRADE_MODE_LONGONLY, mt5.SYMBOL_TRADE_MODE_SHORTONLY):
        log(f"ERROR: symbol not tradable. trade_mode={info.trade_mode}")
        return False

    # Spread guard
    spr = symbol_spread_points(symbol)
    if spr > ALLOWED_SPREAD_PT:
        log(f"Spread too high ({spr} pt > {ALLOWED_SPREAD_PT} pt). Skip.")
        return False

    # Compose request
    tick = mt5.symbol_info_tick(symbol)
    if not tick:
        log("ERROR: no tick data")
        return False

    if side == "long":
        price = tick.ask
        order_type = mt5.ORDER_TYPE_BUY
    else:
        price = tick.bid
        order_type = mt5.ORDER_TYPE_SELL

    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": VOLUME,
        "type": order_type,
        "price": price,
        "deviation": DEVIATION,
        "magic": MAGIC,
        "comment": "cross-only orchestrator",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }

    if sl_price and sl_price > 0:
        request["sl"] = sl_price

    result = mt5.order_send(request)
    if result and result.retcode == mt5.TRADE_RETCODE_DONE:
        log(f"OPEN {side.upper()} sent OK, ticket={result.order} price={price:.2f} sl={sl_price}")
        return True
    else:
        log(f"ERROR: open {side} failed ret={getattr(result,'retcode',None)} {result}")
        return False


def close_position(pos: dict) -> bool:
    """Close position via opposite deal."""
    if not pos:
        return True
    symbol = pos["symbol"]
    volume = pos["volume"]
    type_ = pos["type"]  # 0=buy, 1=sell
    ticket = pos["ticket"]

    tick = mt5.symbol_info_tick(symbol)
    if not tick:
        log("ERROR: no tick for close")
        return False

    if type_ == mt5.POSITION_TYPE_BUY:
        price = tick.bid
        order_type = mt5.ORDER_TYPE_SELL
    else:
        price = tick.ask
        order_type = mt5.ORDER_TYPE_BUY

    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": volume,
        "type": order_type,
        "position": ticket,
        "price": price,
        "deviation": DEVIATION,
        "magic": MAGIC,
        "comment": "close-by cross-only orchestrator",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    r = mt5.order_send(req)
    if r and r.retcode == mt5.TRADE_RETCODE_DONE:
        log(f"Position {ticket} close order sent successfully.")
        return True
    else:
        log(f"ERROR: close pos {ticket} failed ret={getattr(r,'retcode',None)} {r}")
        return False


def wait_for_next_closed_candle(symbol: str, interval_str: str) -> None:
    """Sleep until next candle is closed for the given interval."""
    tf_const, tf_secs = TF_MAP[interval_str]
    rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, 2)
    if rates is None or len(rates) < 1:
        time.sleep(10)
        return
    last_closed_ts = int(rates[-1]["time"])
    next_close_dt = datetime.fromtimestamp(last_closed_ts + tf_secs, tz=timezone.utc)
    log(f"Waiting for next candle (after {next_close_dt.isoformat()})...")
    # Sleep in chunks to be responsive to Ctrl+C
    while datetime.now(timezone.utc) < next_close_dt:
        time.sleep(1.0)


# =================
# Main loop
# =================
def main():
    log(f"Orchestrator (cross-only) starting for {SYMBOL}")

    if not mt5_connect():
        sys.exit(1)

    trade_symbol = symbol_prepare(SYMBOL)
    if not trade_symbol:
        sys.exit(1)
    log(f"Using symbol: {trade_symbol}")

    try:
        while True:
            # 1) Generate/refresh signal
            rc = run_justchart()
            if rc != 0:
                log("Signal generator failed. Retrying after short sleep.")
                time.sleep(SLEEP_ON_ERROR_SEC)
                continue

            sig = load_signal()
            if not sig:
                time.sleep(SLEEP_ON_ERROR_SEC)
                continue

            # 2) Interpret signal (CROSS-ONLY)
            trigger      = sig.get("trigger", "none")
            filter_side  = sig.get("filter_side", "long")
            is_range     = bool(sig.get("is_range_zone", False))
            sl_price     = float(sig.get("sl", 0.0))
            interval_str = sig.get("interval", "15m")

            # Guard: ensure interval is known for waiting
            if interval_str not in TF_MAP:
                interval_str = "15m"

            # Optional: skip if range
            if SKIP_IN_RANGE and is_range:
                log("Range zone detected -> HOLD (skip trading this bar).")
                wait_for_next_closed_candle(trade_symbol, interval_str)
                continue

            # Key rule: DO NOTHING on neutral/no-trigger bars
            if trigger == "none":
                # Never close because of neutral — just hold.
                pos = get_open_position(trade_symbol)
                side_now = "long" if (pos and pos["type"] == mt5.POSITION_TYPE_BUY) else ("short" if pos else "flat")
                log(f"State Check: Trigger=none -> HOLD. Current={side_now}, Filter={filter_side}, Range={is_range}, SL={sl_price}, Reason={sig.get('reason','')}")
                wait_for_next_closed_candle(trade_symbol, interval_str)
                continue

            # Cross arrived — only trade if it agrees with filter
            desired = "long" if trigger == "long_cross" else "short"
            if desired != filter_side:
                log(f"Cross {trigger} disagrees with filter={filter_side} -> IGNORE")
                wait_for_next_closed_candle(trade_symbol, interval_str)
                continue

            # 3) Manage position
            pos = get_open_position(trade_symbol)
            if pos is None:
                # Open new
                if open_market(trade_symbol, desired, sl_price if sl_price > 0 else None):
                    wait_for_next_closed_candle(trade_symbol, interval_str)
                    continue
                else:
                    time.sleep(SLEEP_ON_ERROR_SEC)
                    continue

            # If we already have a position, flip only if opposite
            currently_long = (pos["type"] == mt5.POSITION_TYPE_BUY)
            if (currently_long and desired == "short") or ((not currently_long) and desired == "long"):
                # Flip
                log(f"Opposite cross agreed with filter -> FLIP to {desired.upper()}")
                if close_position(pos):
                    open_market(trade_symbol, desired, sl_price if sl_price > 0 else None)
                wait_for_next_closed_candle(trade_symbol, interval_str)
                continue
            else:
                # Already aligned — hold
                log(f"Already aligned with {desired.upper()} after cross -> HOLD")
                wait_for_next_closed_candle(trade_symbol, interval_str)
                continue

    except KeyboardInterrupt:
        log("Orchestrator stopped by user.")
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
