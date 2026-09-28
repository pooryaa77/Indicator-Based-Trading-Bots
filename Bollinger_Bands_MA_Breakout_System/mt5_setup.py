#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import time
import subprocess
import platform
import MetaTrader5 as mt5

# --- MT5 HARDCODED CREDENTIALS ---
MT5_PATH = r"C:\MetaTrader 5_G\terminal64.exe"
MT5_LOGIN = int(os.getenv("MT5_LOGIN", "0"))          # Replace with your account login
MT5_PASSWORD = os.getenv("MT5_PASSWORD", "")      # Replace with your account password
MT5_SERVER = "MetaQuotes-Demo" # Replace with your broker's server name

def connect_mt5(symbol: str, attempts: int = 4, wait_sec: float = 2.5) -> bool:
    """
    Initializes MT5 connection and ensures the target symbol is visible.
    """
    os.environ["MT5_PATH"] = MT5_PATH

    if not os.path.exists(MT5_PATH):
        print(f"[ERROR] MT5 path does not exist: {MT5_PATH}")
        return False

    # Auto-start MT5 if not running
    try:
        subprocess.Popen([MT5_PATH, "/portable"], close_fds=(platform.system() != "Windows"))
        time.sleep(2.0)
    except Exception as e:
        print(f"[WARN] Could not auto-start MT5 process: {e}")

    last_err = None

    for i in range(1, attempts + 1):
        print(f"[INFO] Connecting to MT5... Attempt {i}/{attempts}")
        
        ok = mt5.initialize(
            path=MT5_PATH,
            login=MT5_LOGIN,
            password=MT5_PASSWORD,
            server=MT5_SERVER
        )
        
        if ok:
            acc = mt5.account_info()
            if acc:
                print(f"[SUCCESS] Connected! Login={acc.login}, Server={acc.server}, Balance={acc.balance}")
            
            # Ensure Symbol is visible
            sym = mt5.symbol_info(symbol)
            if sym is None or not sym.visible:
                if not mt5.symbol_select(symbol, True):
                    print(f"[ERROR] Failed to select symbol {symbol} in Market Watch.")
                    return False
            return True
            
        last_err = mt5.last_error()
        print(f"[WARN] Initialization failed: {last_err}")
        mt5.shutdown()
        time.sleep(wait_sec)

    print(f"[FATAL] Could not connect to MT5 after {attempts} attempts. Last error: {last_err}")
    return False

if __name__ == "__main__":
    # Quick test execution
    if connect_mt5("XAUUSD"):
        mt5.shutdown()
