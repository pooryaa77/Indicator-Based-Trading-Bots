import MetaTrader5 as mt5
import pandas as pd
import numpy as np
from pykalman import KalmanFilter
import time
from datetime import datetime
import os

# --- CONNECTION & TERMINAL CONFIG ---
MT5_PATH = r"C:\Alpari MT5_A\terminal64.exe"
MT5_LOGIN = int(os.getenv("MT5_LOGIN", "0"))  
MT5_PASSWORD = os.getenv("MT5_PASSWORD", "")
MT5_SERVER = "Alpari-MT5-Demo"

# --- GLOBAL CONFIGURATION ---
# This dictionary controls every symbol and timeframe the bot monitors.
CONFIG = {
    "SYMBOLS": ["EURUSD", "XAUUSD"],
    "TIMEFRAMES": [
        {"tf": mt5.TIMEFRAME_M5,  "name": "M5",  "magic": 202605},
        {"tf": mt5.TIMEFRAME_M15, "name": "M15", "magic": 202615},
        {"tf": mt5.TIMEFRAME_H1,  "name": "H1",  "magic": 202660}
    ]
}

RISK_PERCENT = 0.01          
ATR_PERIOD = 14
HURST_WINDOW = 100           
EXCEL_LOG_FILE = "trade_log.xlsx"

# --- LOGGING ENGINE ---
def log_to_excel(data, ticket_to_update=None):
    """Logs entries and updates exits in the Excel file."""
    try:
        if not os.path.exists(EXCEL_LOG_FILE):
            df = pd.DataFrame(columns=["Ticket", "Symbol", "Timeframe", "Action", "Entry_Time", "Entry_Reason", "Exit_Time", "Exit_Reason", "Profit_Loss"])
            df.to_excel(EXCEL_LOG_FILE, index=False)
        
        df = pd.read_excel(EXCEL_LOG_FILE)
        
        if ticket_to_update:
            idx = df.index[df['Ticket'] == ticket_to_update].tolist()
            if idx:
                for key, value in data.items():
                    df.at[idx[0], key] = value
        else:
            df = pd.concat([df, pd.DataFrame([data])], ignore_index=True)
        
        df.to_excel(EXCEL_LOG_FILE, index=False)
    except Exception as e:
        print(f"Excel Logging Error: {e}")

# --- MATHEMATICAL FILTERS ---
def get_hurst_exponent(series):
    """Determines if the market is trending (>0.5) or mean-reverting (<0.5)."""
    lags = range(2, 20)
    tau = [np.sqrt(np.std(np.subtract(series[lag:], series[:-lag]))) for lag in lags]
    poly = np.polyfit(np.log(lags), np.log(tau), 1)
    return poly[0] * 2.0

def apply_kalman_filter(prices):
    """Smoothing filter that adapts to price volatility."""
    kf = KalmanFilter(transition_matrices=[1], observation_matrices=[1],
                      initial_state_mean=prices[0], initial_state_covariance=1,
                      observation_covariance=1, transition_covariance=0.01)
    state_means, _ = kf.filter(prices)
    return state_means.flatten()

# --- EXECUTION FUNCTIONS ---
def execute_trade(symbol, action, lots, sl, tp, magic, reason, tf_name):
    mt5.symbol_select(symbol, True)
    tick = mt5.symbol_info_tick(symbol)
    price = tick.ask if action == "buy" else tick.bid
    
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": lots,
        "type": mt5.ORDER_TYPE_BUY if action == "buy" else mt5.ORDER_TYPE_SELL,
        "price": price, "sl": sl, "tp": tp, "magic": magic,
        "comment": f"Trend_{tf_name}", "type_time": mt5.ORDER_TIME_GTC, "type_filling": mt5.ORDER_FILLING_IOC,
    }
    result = mt5.order_send(request)
    if result.retcode == mt5.TRADE_RETCODE_DONE:
        log_to_excel({
            "Ticket": result.order, "Symbol": symbol, "Timeframe": tf_name,
            "Action": action.upper(), "Entry_Time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "Entry_Reason": reason
        })
    return result

def close_position(p, symbol, reason):
    tick = mt5.symbol_info_tick(symbol)
    price = tick.bid if p.type == 0 else tick.ask
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol, "volume": p.volume,
        "type": mt5.ORDER_TYPE_SELL if p.type == 0 else mt5.ORDER_TYPE_BUY,
        "position": p.ticket, "price": price, "magic": p.magic,
        "type_time": mt5.ORDER_TIME_GTC, "type_filling": mt5.ORDER_FILLING_IOC,
    }
    result = mt5.order_send(request)
    if result.retcode == mt5.TRADE_RETCODE_DONE:
        log_to_excel({
            "Exit_Time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "Exit_Reason": reason, "Profit_Loss": p.profit # Log the profit from the position object
        }, ticket_to_update=p.ticket)
    return result

# --- STRATEGY ENGINE ---
def run_logic():
    for symbol in CONFIG["SYMBOLS"]:
        for tf_obj in CONFIG["TIMEFRAMES"]:
            # 1. DATA ACQUISITION
            # Fetch 300 bars. Index 0 is the current, developing 'intra-bar' candle.
            rates = mt5.copy_rates_from_pos(symbol, tf_obj["tf"], 0, 300)
            if rates is None: continue
            df = pd.DataFrame(rates)
            
            close_prices = df['close'].values
            current_price = close_prices[-1] 
            
            # 2. INDICATOR CALCULATION (Updated every 60s)
            kalman_line = apply_kalman_filter(close_prices)
            current_kalman = kalman_line[-1]
            hurst = get_hurst_exponent(close_prices[-HURST_WINDOW:])
            sma_f = df['close'].rolling(10).mean().iloc[-1]
            sma_s = df['close'].rolling(50).mean().iloc[-1]
            
            # ATR for Risk Sizing
            df['tr'] = np.maximum(df['high']-df['low'], np.maximum(abs(df['high']-df['close'].shift(1)), abs(df['low']-df['close'].shift(1))))
            atr = df['tr'].rolling(ATR_PERIOD).mean().iloc[-1]

            # 3. POSITION MANAGEMENT
            # Filter positions by Symbol AND Timeframe (Magic Number)
            positions = mt5.positions_get(symbol=symbol, magic=tf_obj["magic"])
            
            if not positions:
                # ENTRY LOGIC: Only enters if Hurst shows a strong trend (>0.55)
                if hurst > 0.55:
                    risk_amt = mt5.account_info().balance * RISK_PERCENT
                    
                    if current_price > current_kalman and sma_f > sma_s:
                        sl = current_price - (atr * 2)
                        tp = current_price + (atr * 5)
                        # Calc Lots
                        info = mt5.symbol_info(symbol)
                        lots = round(risk_amt / (abs(current_price - sl) * (info.trade_tick_value / info.trade_tick_size)), 2)
                        if lots > 0:
                            execute_trade(symbol, "buy", lots, sl, tp, tf_obj["magic"], f"Hurst:{hurst:.2f}", tf_obj["name"])
                    
                    elif current_price < current_kalman and sma_f < sma_s:
                        sl = current_price + (atr * 2)
                        tp = current_price - (atr * 5)
                        info = mt5.symbol_info(symbol)
                        lots = round(risk_amt / (abs(current_price - sl) * (info.trade_tick_value / info.trade_tick_size)), 2)
                        if lots > 0:
                            execute_trade(symbol, "sell", lots, sl, tp, tf_obj["magic"], f"Hurst:{hurst:.2f}", tf_obj["name"])
            else:
                # EXIT LOGIC: Intra-bar check against the Kalman line
                for p in positions:
                    exit_reason = ""
                    if p.type == 0 and current_price < current_kalman: exit_reason = "Price Cross < Kalman"
                    elif p.type == 1 and current_price > current_kalman: exit_reason = "Price Cross > Kalman"
                    elif hurst < 0.45: exit_reason = f"Regime Shift (Hurst:{hurst:.2f})"
                    
                    if exit_reason:
                        close_position(p, symbol, exit_reason)
                        print(f"[{tf_obj['name']}] Exit {symbol}: {exit_reason}")

# --- MAIN EXECUTION ---
if mt5.initialize(path=MT5_PATH, login=MT5_LOGIN, password=MT5_PASSWORD, server=MT5_SERVER):
    print(f"--- Systematic Trend Bot Started ---")
    print(f"Monitoring: {CONFIG['SYMBOLS']} | TFs: M5, M15, H1")
    print(f"Connected to Account: {MT5_LOGIN}")
    
    try:
        while True:
            # The heart of the bot: Runs through all symbols/TFs every 60 seconds
            run_logic()
            time.sleep(60) 
    except KeyboardInterrupt:
        print("Bot stopped by user.")
    finally:
        mt5.shutdown()
else:
    print("Failed to initialize MT5. Check your path and credentials.")