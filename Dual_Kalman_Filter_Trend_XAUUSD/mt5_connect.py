#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mt5_connect.py — MetaTrader 5 connection bootstrap.

Usage:
    from mt5_connect import mt5_connect, mt5_disconnect

Configure your terminal path, credentials, and server in config.py.
"""

import os
import time
import subprocess
import platform
import MetaTrader5 as mt5

from config import (
    MT5_TERMINAL_PATH,
    MT5_LOGIN,
    MT5_PASSWORD,
    MT5_SERVER,
    SYMBOL,
)


def _exists(p: str) -> bool:
    try:
        return bool(p) and os.path.exists(p)
    except Exception:
        return False


def mt5_connect(
    symbol: str | None = None,
    attempts: int = 4,
    wait_sec: float = 2.5,
    force_path: str | None = None,
    allow_fallback_attach: bool = True,
) -> None:
    """
    Bind this process to a specific MT5 terminal and verify the symbol is available.

    Priority for terminal path:
      1) force_path argument
      2) MT5_TERMINAL_PATH from config.py (or MT5_PATH env var as override)
      3) Optional fallback: attach to whichever terminal is already active

    Credentials come from config.py (MT5_LOGIN, MT5_PASSWORD, MT5_SERVER).
    They can be overridden at runtime via env vars MT5_LOGIN / MT5_PASSWORD / MT5_SERVER.
    """
    target_symbol = symbol or SYMBOL

    # Resolve terminal path
    path = (
        force_path
        or os.getenv("MT5_PATH")          # runtime override via env
        or MT5_TERMINAL_PATH              # config.py value
    )

    # Resolve credentials (env takes precedence over config)
    login_str = str(os.getenv("MT5_LOGIN") or MT5_LOGIN or "")
    password  = str(os.getenv("MT5_PASSWORD") or MT5_PASSWORD or "")
    server    = str(os.getenv("MT5_SERVER") or MT5_SERVER or "")

    if path and not _exists(path):
        raise RuntimeError(f"[mt5_connect] MT5 terminal path does not exist: {path!r}")

    def _initialize(use_path: bool) -> tuple[bool, tuple | None]:
        kwargs: dict = {}
        if use_path and path:
            kwargs["path"] = path
        if login_str:
            kwargs["login"] = int(login_str)
        if password:
            kwargs["password"] = password
        if server:
            kwargs["server"] = server
        ok = mt5.initialize(**kwargs)
        return ok, (None if ok else mt5.last_error())

    # Try to auto-start the terminal (harmless if already running)
    if path:
        try:
            subprocess.Popen(
                [path, "/portable"],
                close_fds=(platform.system() != "Windows"),
            )
            print(f"[mt5_connect] Launched terminal: {path}")
            time.sleep(1.5)
        except Exception as exc:
            print(f"[mt5_connect] Could not launch terminal (may already be running): {exc}")

    last_err = None

    # ── Attempt 1: initialize WITH path ──────────────────────────────────────
    for attempt in range(1, attempts + 1):
        ok, err = _initialize(use_path=True)
        if ok:
            _post_connect(target_symbol, tag="with path")
            return
        last_err = err
        print(
            f"[mt5_connect] Attempt {attempt}/{attempts} failed "
            f"(with path): {err}  path={path}"
        )
        try:
            mt5.shutdown()
        except Exception:
            pass
        time.sleep(wait_sec)

    # ── Attempt 2: fallback — attach to any active terminal ──────────────────
    if allow_fallback_attach:
        print("[mt5_connect] Trying fallback: attach to active terminal (no path)…")
        for attempt in range(1, 3):
            ok, err = _initialize(use_path=False)
            if ok:
                _post_connect(target_symbol, tag="fallback attach")
                return
            last_err = err
            print(f"[mt5_connect] Fallback attempt {attempt}/2 failed: {err}")
            try:
                mt5.shutdown()
            except Exception:
                pass
            time.sleep(wait_sec)

    raise RuntimeError(
        f"[mt5_connect] All initialize attempts failed. "
        f"Last error: {last_err}  (path={path})"
    )


def _post_connect(symbol: str, tag: str = "") -> None:
    """Log account info and ensure the trading symbol is visible."""
    acc = mt5.account_info()
    if acc:
        print(
            f"[mt5_connect] Connected ({tag}): "
            f"login={acc.login}  server={acc.server}  "
            f"balance={acc.balance:.2f} {acc.currency}"
        )
    else:
        print(f"[mt5_connect] Connected ({tag}) — no account_info (may still work).")

    sym = mt5.symbol_info(symbol)
    if sym is None or not sym.visible:
        if not mt5.symbol_select(symbol, True):
            raise RuntimeError(f"[mt5_connect] Failed to select symbol '{symbol}'")
        print(f"[mt5_connect] Symbol '{symbol}' selected/enabled in MarketWatch.")
    else:
        print(f"[mt5_connect] Symbol '{symbol}' is available.")


def mt5_disconnect() -> None:
    """Gracefully shut down the MT5 connection."""
    mt5.shutdown()
    print("[mt5_connect] MT5 connection closed.")
