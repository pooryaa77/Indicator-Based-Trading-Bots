#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
backtester.py — Kalman Filter + SMA Crossover Strategy Backtester
==================================================================

Reads historical XAUUSD OHLCV data from .xlsx files and simulates the
exact same strategy logic used in strategy.py:

  Signal rules
  ─────────────
  • Kalman rising  (green) → only BUY entries allowed
  • Kalman falling (red)   → only SELL entries allowed
  • BUY  trigger : SMA crosses Kalman from below (prev SMA < prev K, now SMA ≥ K)
  • SELL trigger : SMA crosses Kalman from above (prev SMA > prev K, now SMA ≤ K)

  Position structure (2 per signal)
  ────────────────────────────────────
  Position A  : SL = SL_ATR_MULT × ATR  |  TP = TP1_ATR_MULT × ATR  (fixed)
  Position B  : SL = SL_ATR_MULT × ATR  |  trailing SL = TRAIL_ATR_MULT × ATR
                (SL only tightens bar by bar)

  Exit conditions simulated on each subsequent bar's H/L:
    • Position A : closes when price tags TP or SL
    • Position B : closes when price tags the tightened trailing SL or initial SL

  Risk % per position is NOT used in the backtester — every trade risks 1 unit
  (i.e. SL distance = 1 unit of risk) so R:R ratios are meaningful and
  total profit is expressed in ATR-units (then converted to approximate USD
  using a fixed tick-value for XAUUSD: $1 per 0.01 price = $0.10/point).

Output
──────
  • Console summary table for every timeframe
  • backtester_results.xlsx  — per-trade log + per-TF summary sheet

Edit the CONFIG section below to change any parameter.
"""

# =============================================================================
# CONFIG — mirror of config.py values
# =============================================================================

DATA_FILES = {
    "1d" : r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\1d\XAUUSD_1d.xlsx",
    "4h" : r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\4h\XAUUSD_4h.xlsx",
    "1h" : r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\1h\XAUUSD_1h.xlsx",
    "15m": r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\15min\XAUUSD_15min.xlsx",
    "5m" : r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\5min\XAUUSD_5min.xlsx",
    "1m" : r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\1min\XAUUSD_1min.xlsx",
}

# Kalman filter
KALMAN_ADAPT_LEN = 20
KALMAN_VOL_TYPE  = "ATR"   # "ATR" or "StdDev"
KALMAN_R_MULT    = 1.0
KALMAN_Q_MULT    = 0.1

# Indicators
SMA_PERIOD = 9
ATR_PERIOD = 14

# Risk multiples
SL_ATR_MULT    = 1.4
TP1_ATR_MULT   = 1.8
TRAIL_ATR_MULT = 1.4

# Lot / risk — for P&L in USD we assume 1 standard lot XAUUSD
# 1 lot XAUUSD = 100 oz; 1 point = $0.01 → 1 lot × 1 point = $1.00
# So profit in points = profit in USD at 1 lot.
LOT_SIZE     = 1.0     # standard lot
POINT_VALUE  = 1.0     # USD per point per lot (XAUUSD standard)

# Output
OUTPUT_FILE  = "backtester_results.xlsx"

# =============================================================================
# IMPORTS
# =============================================================================

import os, sys, math, warnings
from datetime import datetime

import numpy  as np
import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import (Font, PatternFill, Alignment,
                              Border, Side, numbers)
from openpyxl.utils import get_column_letter

warnings.filterwarnings("ignore")

# =============================================================================
# INDICATORS
# =============================================================================

def calc_atr(high, low, close, period):
    n  = len(close)
    tr = np.empty(n)
    tr[0] = high[0] - low[0]
    for i in range(1, n):
        tr[i] = max(high[i]-low[i],
                    abs(high[i]-close[i-1]),
                    abs(low[i] -close[i-1]))
    atr = np.full(n, np.nan)
    if n < period:
        return atr
    atr[period-1] = tr[:period].mean()
    alpha = 1.0 / period
    for i in range(period, n):
        atr[i] = atr[i-1] * (1.0 - alpha) + tr[i] * alpha
    return atr


def calc_stdev(close, period):
    n = len(close)
    out = np.full(n, np.nan)
    for i in range(period-1, n):
        out[i] = np.std(close[i-period+1:i+1], ddof=1)
    return out


def calc_kalman(close, high, low, adapt_len, vol_type, k_R, k_Q):
    n   = len(close)
    vol = calc_atr(high, low, close, adapt_len) if vol_type == "ATR" \
          else calc_stdev(close, adapt_len)

    eps = 1e-10
    est = np.full(n, np.nan)
    P   = 1.0
    kalman_est = None

    for i in range(n):
        v = vol[i]
        if math.isnan(v):
            continue
        if kalman_est is None:
            kalman_est = close[i]

        v = max(v, eps)
        R = (k_R * v) ** 2
        Q = (k_Q * v) ** 2

        pred   = kalman_est
        P_pred = P + Q
        K      = P_pred / (P_pred + R)
        kalman_est = pred + K * (close[i] - pred)
        P      = (1 - K) * P_pred
        est[i] = kalman_est

    return est


def calc_sma(close, period):
    n   = len(close)
    out = np.full(n, np.nan)
    for i in range(period-1, n):
        out[i] = close[i-period+1:i+1].mean()
    return out


# =============================================================================
# DATA LOADER
# =============================================================================

def load_data(path: str) -> pd.DataFrame:
    """
    Load OHLCV from xlsx.  Expected columns (case-insensitive):
        time | open | high | low | close | tick_volume | spread | real_volume
    Returns DataFrame sorted ascending by time with a clean DatetimeIndex.
    """
    df = pd.read_excel(path, engine="openpyxl")
    df.columns = [c.strip().lower() for c in df.columns]

    # Flexible column name matching
    rename = {}
    for c in df.columns:
        if c in ("time", "date", "datetime", "timestamp"):
            rename[c] = "time"
        elif c in ("open", "o"):
            rename[c] = "open"
        elif c in ("high", "h"):
            rename[c] = "high"
        elif c in ("low", "l"):
            rename[c] = "low"
        elif c in ("close", "c"):
            rename[c] = "close"
    df = df.rename(columns=rename)

    required = {"time", "open", "high", "low", "close"}
    missing  = required - set(df.columns)
    if missing:
        raise ValueError(f"Missing columns {missing} in {path}")

    df["time"] = pd.to_datetime(df["time"])
    df = df.sort_values("time").reset_index(drop=True)
    df = df[["time", "open", "high", "low", "close"]].dropna()
    return df


# =============================================================================
# BACKTESTER CORE
# =============================================================================

def run_backtest(df: pd.DataFrame, tf_label: str) -> tuple[list[dict], dict]:
    """
    Simulate the strategy on `df` and return:
        trades  : list of trade dicts
        summary : dict of aggregate stats
    """
    close = df["close"].to_numpy(dtype=float)
    high  = df["high"].to_numpy(dtype=float)
    low   = df["low"].to_numpy(dtype=float)
    n     = len(close)

    # ── Compute indicators ───────────────────────────────────────────────────
    kalman = calc_kalman(close, high, low,
                         KALMAN_ADAPT_LEN, KALMAN_VOL_TYPE,
                         KALMAN_R_MULT, KALMAN_Q_MULT)
    sma    = calc_sma(close, SMA_PERIOD)
    atr    = calc_atr(high, low, close, ATR_PERIOD)

    # Minimum warm-up bars
    warmup = max(KALMAN_ADAPT_LEN, SMA_PERIOD, ATR_PERIOD) + 3

    trades = []          # completed trade records
    open_positions = []  # list of dicts for active simulated positions

    for i in range(warmup, n):
        # ── 1. Manage open positions first (check exit on bar i's H/L) ──────
        still_open = []
        for pos in open_positions:
            pos = _update_position(pos, high[i], low[i], close[i],
                                   atr[i], df["time"].iloc[i])
            if pos["status"] == "closed":
                trades.append(pos)
            else:
                still_open.append(pos)
        open_positions = still_open

        # ── 2. Check entry signal on bar i (using bars i-1 and i-2 as the
        #       two most-recently CLOSED bars, matching live strategy) ────────
        k_now   = kalman[i-1]
        k_prev  = kalman[i-2]
        s_now   = sma[i-1]
        s_prev  = sma[i-2]
        atr_now = atr[i-1]

        if any(math.isnan(x) for x in [k_now, k_prev, s_now, s_prev, atr_now]):
            continue
        if atr_now <= 0:
            continue

        kalman_rising  = k_now > k_prev
        kalman_falling = k_now < k_prev
        cross_above    = (s_prev < k_prev) and (s_now >= k_now)
        cross_below    = (s_prev > k_prev) and (s_now <= k_now)

        signal = None
        if cross_above and kalman_rising:
            signal = "buy"
        elif cross_below and kalman_falling:
            signal = "sell"

        if signal is None:
            continue

        # Don't open if we already have an open position in the same direction
        sides_open = {p["side"] for p in open_positions}
        if signal in sides_open:
            continue

        # Entry at the OPEN of the NEXT bar (bar i) — realistic fill
        entry_price = df["open"].iloc[i]
        entry_time  = df["time"].iloc[i]

        sl_dist  = SL_ATR_MULT  * atr_now
        tp1_dist = TP1_ATR_MULT * atr_now

        if signal == "buy":
            sl_A  = entry_price - sl_dist
            tp_A  = entry_price + tp1_dist
            sl_B  = entry_price - sl_dist   # initial trailing SL
        else:
            sl_A  = entry_price + sl_dist
            tp_A  = entry_price - tp1_dist
            sl_B  = entry_price + sl_dist

        base = dict(
            tf=tf_label, side=signal,
            entry_price=entry_price, entry_time=entry_time,
            atr=atr_now, sl_dist=sl_dist,
            status="open",
        )

        open_positions.append({**base,
            "label": "A",
            "sl": sl_A, "tp": tp_A,
            "trailing": False,
        })
        open_positions.append({**base,
            "label": "B",
            "sl": sl_B, "tp": None,
            "trailing": True,
        })

    # Force-close any still-open positions at the last bar's close price
    last_close = close[-1]
    last_time  = df["time"].iloc[-1]
    for pos in open_positions:
        pos = _force_close(pos, last_close, last_time)
        trades.append(pos)

    # ── Summary ──────────────────────────────────────────────────────────────
    summary = _compute_summary(trades, df)
    return trades, summary


def _update_position(pos: dict, bar_high: float, bar_low: float,
                     bar_close: float, bar_atr: float,
                     bar_time) -> dict:
    """
    Simulate one bar's price action against an open position.
    For Position B, tighten the trailing SL first, then check exits.
    """
    side     = pos["side"]
    sl       = pos["sl"]
    tp       = pos["tp"]       # None for trailing positions
    trailing = pos["trailing"]

    # ── Tighten trailing SL for Position B ───────────────────────────────────
    if trailing and not math.isnan(bar_atr) and bar_atr > 0:
        trail_dist = TRAIL_ATR_MULT * bar_atr
        if side == "buy":
            new_trail_sl = bar_close - trail_dist
            if new_trail_sl > sl:          # only tighten
                sl = new_trail_sl
                pos = {**pos, "sl": sl}
        else:
            new_trail_sl = bar_close + trail_dist
            if new_trail_sl < sl:
                sl = new_trail_sl
                pos = {**pos, "sl": sl}

    # ── Check TP hit (Position A only) ───────────────────────────────────────
    if tp is not None:
        if side == "buy"  and bar_high >= tp:
            return _close_trade(pos, exit_price=tp,   exit_time=bar_time, reason="TP")
        if side == "sell" and bar_low  <= tp:
            return _close_trade(pos, exit_price=tp,   exit_time=bar_time, reason="TP")

    # ── Check SL hit ─────────────────────────────────────────────────────────
    if side == "buy"  and bar_low  <= sl:
        return _close_trade(pos, exit_price=sl, exit_time=bar_time, reason="SL")
    if side == "sell" and bar_high >= sl:
        return _close_trade(pos, exit_price=sl, exit_time=bar_time, reason="SL")

    return pos


def _close_trade(pos: dict, exit_price: float,
                 exit_time, reason: str) -> dict:
    entry  = pos["entry_price"]
    side   = pos["side"]
    sl_dist = pos["sl_dist"]     # original SL distance = 1 unit of risk

    raw_pnl = (exit_price - entry) if side == "buy" else (entry - exit_price)
    pnl_pts = raw_pnl * LOT_SIZE * POINT_VALUE   # in USD at 1 lot

    rr = raw_pnl / sl_dist if sl_dist > 0 else 0.0

    return {**pos,
            "status":     "closed",
            "exit_price": exit_price,
            "exit_time":  exit_time,
            "exit_reason": reason,
            "pnl_pts":    round(pnl_pts, 2),
            "rr":         round(rr, 3),
            "win":        pnl_pts > 0,
            }


def _force_close(pos: dict, last_close: float, last_time) -> dict:
    return _close_trade(pos, exit_price=last_close,
                        exit_time=last_time, reason="EOD")


def _compute_summary(trades: list[dict], df: pd.DataFrame) -> dict:
    if not trades:
        return dict(
            n_trades=0, wins=0, losses=0, win_rate=0.0,
            total_pnl=0.0, avg_rr=0.0,
            days_tested=0,
        )

    n       = len(trades)
    wins    = sum(1 for t in trades if t["win"])
    losses  = n - wins
    total   = sum(t["pnl_pts"] for t in trades)
    avg_rr  = sum(t["rr"]      for t in trades) / n if n else 0.0

    date_min = df["time"].min()
    date_max = df["time"].max()
    days     = (date_max - date_min).days

    return dict(
        n_trades   = n,
        wins       = wins,
        losses     = losses,
        win_rate   = round(wins / n * 100, 1) if n else 0.0,
        total_pnl  = round(total, 2),
        avg_rr     = round(avg_rr, 3),
        days_tested= days,
        date_from  = date_min.strftime("%Y-%m-%d"),
        date_to    = date_max.strftime("%Y-%m-%d"),
    )


# =============================================================================
# EXCEL REPORT BUILDER
# =============================================================================

# Colour palette
CLR_HEADER_DARK  = "1F3864"   # dark navy
CLR_HEADER_MID   = "2E75B6"   # medium blue
CLR_HEADER_LIGHT = "BDD7EE"   # light blue
CLR_WIN          = "E2EFDA"   # light green
CLR_LOSS         = "FCE4D6"   # light red/salmon
CLR_ACCENT       = "FFF2CC"   # yellow accent for summary values
CLR_ROW_ALT      = "F2F7FB"   # alternating row

THIN = Side(border_style="thin", color="AAAAAA")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

def _hdr_cell(ws, row, col, value, bg=CLR_HEADER_DARK, fg="FFFFFF",
              bold=True, sz=10, wrap=False, align="center"):
    cell = ws.cell(row=row, column=col, value=value)
    cell.font      = Font(bold=bold, color=fg, size=sz, name="Calibri")
    cell.fill      = PatternFill("solid", start_color=bg)
    cell.border    = BORDER
    cell.alignment = Alignment(horizontal=align, vertical="center",
                                wrap_text=wrap)
    return cell


def _data_cell(ws, row, col, value, bg=None, bold=False,
               num_fmt=None, align="center"):
    cell = ws.cell(row=row, column=col, value=value)
    cell.font      = Font(bold=bold, size=9, name="Calibri")
    cell.border    = BORDER
    cell.alignment = Alignment(horizontal=align, vertical="center")
    if bg:
        cell.fill = PatternFill("solid", start_color=bg)
    if num_fmt:
        cell.number_format = num_fmt
    return cell


def build_excel_report(all_trades: dict[str, list[dict]],
                       all_summaries: dict[str, dict],
                       output_path: str) -> None:

    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)   # remove default sheet

    # ── Sheet 1: Summary across all TFs ──────────────────────────────────────
    ws_sum = wb.create_sheet("📊 Summary")
    _build_summary_sheet(ws_sum, all_summaries)

    # ── One sheet per timeframe: trade log ────────────────────────────────────
    for tf, trades in all_trades.items():
        safe_name = f"{tf} Trades"
        ws = wb.create_sheet(safe_name)
        _build_trades_sheet(ws, trades, tf)

    wb.save(output_path)
    print(f"\n[report] Saved → {output_path}")


def _build_summary_sheet(ws, all_summaries: dict[str, dict]):
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.tabColor = "1F3864"

    # Title
    ws.merge_cells("A1:I1")
    title = ws["A1"]
    title.value     = "XAUUSD — Kalman + SMA Crossover Strategy  |  Backtest Summary"
    title.font      = Font(bold=True, size=14, color="FFFFFF", name="Calibri")
    title.fill      = PatternFill("solid", start_color=CLR_HEADER_DARK)
    title.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    # Sub-title
    ws.merge_cells("A2:I2")
    sub = ws["A2"]
    sub.value     = (f"Generated {datetime.now().strftime('%Y-%m-%d %H:%M')}  |  "
                     f"SL={SL_ATR_MULT}×ATR  TP={TP1_ATR_MULT}×ATR  Trail={TRAIL_ATR_MULT}×ATR  "
                     f"SMA={SMA_PERIOD}  Kalman adapt={KALMAN_ADAPT_LEN}")
    sub.font      = Font(italic=True, size=9, color="FFFFFF", name="Calibri")
    sub.fill      = PatternFill("solid", start_color=CLR_HEADER_MID)
    sub.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 16

    headers = [
        "Timeframe", "Period From", "Period To", "Days Tested",
        "Total Trades", "Wins", "Losses", "Win Rate (%)",
        "Total P&L (pts)", "Avg R:R",
    ]
    col_widths = [14, 14, 14, 13, 14, 8, 8, 14, 16, 12]

    for col, (h, w) in enumerate(zip(headers, col_widths), start=1):
        _hdr_cell(ws, 4, col, h, bg=CLR_HEADER_MID, sz=9)
        ws.column_dimensions[get_column_letter(col)].width = w

    ws.row_dimensions[4].height = 20

    tf_order = ["1d", "4h", "1h", "15m", "5m", "1m"]
    row = 5
    for tf in tf_order:
        s = all_summaries.get(tf)
        if s is None:
            continue
        bg = CLR_ROW_ALT if row % 2 == 0 else "FFFFFF"

        _data_cell(ws, row, 1,  tf.upper(),         bg=bg, bold=True)
        _data_cell(ws, row, 2,  s.get("date_from",""), bg=bg)
        _data_cell(ws, row, 3,  s.get("date_to",""),   bg=bg)
        _data_cell(ws, row, 4,  s["days_tested"],    bg=bg)
        _data_cell(ws, row, 5,  s["n_trades"],       bg=bg)
        _data_cell(ws, row, 6,  s["wins"],           bg=bg)
        _data_cell(ws, row, 7,  s["losses"],         bg=bg)

        wr = s["win_rate"]
        wr_bg = CLR_WIN if wr >= 50 else CLR_LOSS
        _data_cell(ws, row, 8, f"{wr:.1f}%", bg=wr_bg, bold=True)

        pnl = s["total_pnl"]
        pnl_bg = CLR_WIN if pnl >= 0 else CLR_LOSS
        _data_cell(ws, row, 9, round(pnl, 2), bg=pnl_bg, bold=True,
                   num_fmt="#,##0.00")

        rr = s["avg_rr"]
        rr_bg = CLR_WIN if rr >= 1.0 else (CLR_ACCENT if rr >= 0 else CLR_LOSS)
        _data_cell(ws, row, 10, round(rr, 3), bg=rr_bg, bold=True,
                   num_fmt="0.000")

        ws.row_dimensions[row].height = 18
        row += 1

    # Freeze header row
    ws.freeze_panes = "A5"


def _build_trades_sheet(ws, trades: list[dict], tf: str):
    ws.sheet_view.showGridLines = False

    # Title
    ws.merge_cells("A1:L1")
    t = ws["A1"]
    t.value     = f"Trade Log — {tf.upper()} Timeframe"
    t.font      = Font(bold=True, size=12, color="FFFFFF", name="Calibri")
    t.fill      = PatternFill("solid", start_color=CLR_HEADER_DARK)
    t.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 22

    headers = [
        "#", "Pos", "Side", "Entry Time", "Exit Time",
        "Entry Price", "Exit Price", "SL", "TP",
        "Exit Reason", "P&L (pts)", "R:R",
    ]
    col_widths = [5, 5, 7, 20, 20, 13, 13, 13, 13, 12, 12, 8]

    for col, (h, w) in enumerate(zip(headers, col_widths), start=1):
        _hdr_cell(ws, 2, col, h, bg=CLR_HEADER_MID, sz=9)
        ws.column_dimensions[get_column_letter(col)].width = w
    ws.row_dimensions[2].height = 18

    if not trades:
        ws.merge_cells("A3:L3")
        ws["A3"].value     = "No trades generated for this timeframe."
        ws["A3"].font      = Font(italic=True, color="888888", name="Calibri")
        ws["A3"].alignment = Alignment(horizontal="center")
        return

    for idx, t in enumerate(trades, start=1):
        r   = idx + 2
        win = t.get("win", False)
        bg  = CLR_WIN if win else CLR_LOSS

        ent_str = t["entry_time"].strftime("%Y-%m-%d %H:%M") \
                  if hasattr(t["entry_time"], "strftime") else str(t["entry_time"])
        ext_str = t["exit_time"].strftime("%Y-%m-%d %H:%M") \
                  if hasattr(t["exit_time"], "strftime") else str(t["exit_time"])

        sl_price = t["sl"]
        tp_price = t.get("tp") or 0.0

        vals = [
            idx,
            t.get("label",""),
            t["side"].upper(),
            ent_str,
            ext_str,
            round(t["entry_price"],  3),
            round(t["exit_price"],   3),
            round(sl_price, 3),
            round(tp_price, 3) if tp_price else "—",
            t.get("exit_reason",""),
            round(t["pnl_pts"], 2),
            round(t["rr"], 3),
        ]
        for col, val in enumerate(vals, start=1):
            cell_bg = bg
            # Slightly different shade for P&L and R:R columns
            if col == 11:
                cell_bg = CLR_WIN if t["pnl_pts"] >= 0 else CLR_LOSS
            if col == 12:
                cell_bg = CLR_WIN if t["rr"] >= 1 else (CLR_ACCENT if t["rr"] >= 0 else CLR_LOSS)

            bold = col in (3, 11, 12)
            nfmt = "#,##0.00" if col in (6, 7, 8, 9, 11) else \
                   "0.000"    if col == 12 else None
            _data_cell(ws, r, col, val, bg=cell_bg, bold=bold, num_fmt=nfmt)

        ws.row_dimensions[r].height = 15

    ws.freeze_panes = "A3"


# =============================================================================
# MAIN
# =============================================================================

def main():
    sep = "─" * 70
    print(sep)
    print("  Kalman + SMA Crossover Strategy — Backtester")
    print(f"  SL={SL_ATR_MULT}×ATR  |  TP(A)={TP1_ATR_MULT}×ATR  |  Trail(B)={TRAIL_ATR_MULT}×ATR")
    print(f"  SMA={SMA_PERIOD}  |  Kalman adapt={KALMAN_ADAPT_LEN} ({KALMAN_VOL_TYPE})")
    print(sep)

    all_trades    : dict[str, list[dict]] = {}
    all_summaries : dict[str, dict]       = {}

    for tf, path in DATA_FILES.items():
        print(f"\n[{tf}] Loading data from:\n    {path}")
        if not os.path.exists(path):
            print(f"[{tf}] ⚠  File not found — skipping.")
            continue

        try:
            df = load_data(path)
        except Exception as e:
            print(f"[{tf}] ⚠  Load error: {e}")
            continue

        print(f"[{tf}] Loaded {len(df):,} bars  "
              f"({df['time'].min().date()} → {df['time'].max().date()})")
        print(f"[{tf}] Running backtest …", end=" ", flush=True)

        trades, summary = run_backtest(df, tf)

        print(f"done  ({len(trades)} trades)")
        all_trades[tf]    = trades
        all_summaries[tf] = summary

    # ── Console summary table ─────────────────────────────────────────────────
    print(f"\n{sep}")
    print(f"  {'TF':<6} {'Days':>6} {'Trades':>7} {'Wins':>5} {'Losses':>7} "
          f"{'WinRate':>9} {'TotalPnL':>11} {'Avg R:R':>8}")
    print(sep)

    for tf in ["1d","4h","1h","15m","5m","1m"]:
        s = all_summaries.get(tf)
        if s is None:
            continue
        print(
            f"  {tf.upper():<6} "
            f"{s['days_tested']:>6,} "
            f"{s['n_trades']:>7} "
            f"{s['wins']:>5} "
            f"{s['losses']:>7} "
            f"{s['win_rate']:>8.1f}% "
            f"{s['total_pnl']:>+11.2f} "
            f"{s['avg_rr']:>8.3f}"
        )
    print(sep)
    print(f"\n  P&L is in price-points at 1 standard lot (1 pt ≈ $1 for XAUUSD).")
    print(f"  Position A = fixed TP  |  Position B = trailing SL\n")

    # ── Excel report ──────────────────────────────────────────────────────────
    output_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               OUTPUT_FILE)
    if all_trades:
        build_excel_report(all_trades, all_summaries, output_path)
        print(f"  Excel report → {output_path}\n")
    else:
        print("  No data loaded — no Excel report written.\n")


if __name__ == "__main__":
    main()
