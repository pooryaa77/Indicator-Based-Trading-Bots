import os
import pandas as pd
import numpy as np

# ==========================================
# CONFIGURATION
# ==========================================
INITIAL_BALANCE = 10000.0
RISK_PERCENT_PER_TICKET = 1  # 0.5% risk per ticket (1% total)

# Strategy Parameters
SL_ATR_MULT = 1.2
TP_ATR_MULT = 1.8
TRAIL_ATR_MULT = 1.4

KALMAN_ADAPT_LEN = 20
KALMAN_K_R = 1.0
KALMAN_K_Q = 0.1

MA_LENGTH = 9
MA_TYPE = "SMA"  # "SMA" or "WMA"

# Data Paths (Fixed extension to standard .xlsx)
DATA_PATHS = {
    "1d": r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\1d\XAUUSD_1d.xlsx",
    "4h": r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\4h\XAUUSD_4h.xlsx",
    "1h": r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\1h\XAUUSD_1h.xlsx",
    "15min": r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\15min\XAUUSD_15min.xlsx",
    "5min": r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\5min\XAUUSD_5min.xlsx",
    "1min": r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\1min\XAUUSD_1min.xlsx"
}

# ==========================================
# INDICATOR MATH
# ==========================================
def calc_atr(df, length):
    high_low = df['high'] - df['low']
    high_close = np.abs(df['high'] - df['close'].shift(1))
    low_close = np.abs(df['low'] - df['close'].shift(1))
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    return tr.ewm(alpha=1.0/length, adjust=False).mean()

def calc_wma(series, length):
    weights = np.arange(1, length + 1)
    return series.rolling(length).apply(lambda prices: np.dot(prices, weights) / weights.sum(), raw=True)

def apply_indicators(df):
    if MA_TYPE.upper() == "WMA":
        df['MA'] = calc_wma(df['close'], MA_LENGTH)
    else:
        df['MA'] = df['close'].rolling(window=MA_LENGTH).mean()

    df['ATR'] = calc_atr(df, KALMAN_ADAPT_LEN)

    kalman_est = np.full(len(df), np.nan)
    P = 1.0
    epsilon = 0.01 * 10  # Fallback epsilon for XAUUSD
    
    closes = df['close'].values
    atrs = df['ATR'].values

    for i in range(len(df)):
        vol = atrs[i]
        if np.isnan(vol):
            continue
            
        vol = max(vol, epsilon)
        R = (KALMAN_K_R * vol)**2
        Q = (KALMAN_K_Q * vol)**2
        S = closes[i]

        if np.isnan(kalman_est[i-1]) or i == 0:
            kalman_est[i] = S
            continue
            
        pred = kalman_est[i-1]
        P_pred = P + Q
        K = P_pred / (P_pred + R)
        kalman_est[i] = pred + K * (S - pred)
        P = (1 - K) * P_pred
        
    df['Kalman'] = kalman_est
    df['Kalman_Green'] = df['Kalman'] > df['Kalman'].shift(1)
    df['Kalman_Red'] = df['Kalman'] < df['Kalman'].shift(1)
    
    return df

# ==========================================
# BACKTEST ENGINE
# ==========================================
def run_backtest(df, timeframe_name):
    balance = INITIAL_BALANCE
    open_trades = []
    trade_history = []
    
    # Contract specification assumptions for XAUUSD to calculate realistic lot size
    contract_size = 100 
    
    for row in df.itertuples():
        # --- 1. Manage Open Trades ---
        remaining_trades = []
        for trade in open_trades:
            closed = False
            exit_price = 0
            profit = 0
            
            # BUY POSITIONS
            if trade['side'] == 'BUY':
                # Pessimistic logic: Check SL first using the Low
                if row.low <= trade['sl']:
                    exit_price = trade['sl']
                    closed = True
                # Check Hard TP (Only for Ticket 1)
                elif trade['type'] == 'T1' and row.high >= trade['tp']:
                    exit_price = trade['tp']
                    closed = True
                else:
                    # Update Trailing SL (Only for Ticket 2) using Candle Close
                    if trade['type'] == 'T2':
                        new_sl = row.close - (row.ATR * TRAIL_ATR_MULT)
                        if new_sl > trade['sl']:
                            trade['sl'] = new_sl

            # SELL POSITIONS
            elif trade['side'] == 'SELL':
                if row.high >= trade['sl']:
                    exit_price = trade['sl']
                    closed = True
                elif trade['type'] == 'T1' and row.low <= trade['tp']:
                    exit_price = trade['tp']
                    closed = True
                else:
                    # Update Trailing SL
                    if trade['type'] == 'T2':
                        new_sl = row.close + (row.ATR * TRAIL_ATR_MULT)
                        if new_sl < trade['sl']:
                            trade['sl'] = new_sl

            if closed:
                # Calculate PnL
                price_diff = exit_price - trade['entry_price'] if trade['side'] == 'BUY' else trade['entry_price'] - exit_price
                profit = (price_diff * trade['volume'] * contract_size)
                balance += profit
                
                trade_history.append({
                    "entry_time": trade['entry_time'],
                    "exit_time": row.time,
                    "side": trade['side'],
                    "type": trade['type'],
                    "profit": profit,
                    "win": profit > 0
                })
            else:
                remaining_trades.append(trade)
                
        open_trades = remaining_trades

        # --- 2. Check for New Entries ---
        # Ensure we have data for crossover check
        if pd.isna(row.MA) or pd.isna(row.Kalman) or row.Index < 2:
            continue
            
        prev_row = df.iloc[row.Index - 1]
        
        # Crossover logic
        buy_signal = (prev_row['MA'] <= prev_row['Kalman']) and (row.MA > row.Kalman) and row.Kalman_Green
        sell_signal = (prev_row['MA'] >= prev_row['Kalman']) and (row.MA < row.Kalman) and row.Kalman_Red

        if (buy_signal or sell_signal) and len(open_trades) == 0:
            current_atr = row.ATR
            sl_dist = current_atr * SL_ATR_MULT
            tp_dist = current_atr * TP_ATR_MULT
            
            # Calculate Risk Volume (Risking % of CURRENT balance)
            risk_money = balance * (RISK_PERCENT_PER_TICKET / 100.0)
            loss_1lot = sl_dist * contract_size
            volume = max(0.01, round(risk_money / loss_1lot, 2)) if loss_1lot > 0 else 0.01
            
            side = 'BUY' if buy_signal else 'SELL'
            sl = row.close - sl_dist if side == 'BUY' else row.close + sl_dist
            tp_hard = row.close + tp_dist if side == 'BUY' else row.close - tp_dist
            
            # Open Ticket 1 (Hard TP)
            open_trades.append({
                "side": side,
                "type": "T1",
                "entry_time": row.time,
                "entry_price": row.close,
                "volume": volume,
                "sl": sl,
                "tp": tp_hard
            })
            
            # Open Ticket 2 (Runner)
            open_trades.append({
                "side": side,
                "type": "T2",
                "entry_time": row.time,
                "entry_price": row.close,
                "volume": volume,
                "sl": sl,
                "tp": None  # No Hard TP
            })

    # Compile Results
    wins = sum(1 for t in trade_history if t['win'])
    total_trades = len(trade_history)
    win_rate = (wins / total_trades * 100) if total_trades > 0 else 0
    total_profit = balance - INITIAL_BALANCE
    
    # Calculate exact duration in days
    start_time = df['time'].iloc[0]
    end_time = df['time'].iloc[-1]
    days_tested = (end_time - start_time).total_seconds() / 86400.0
    
    return {
        "Timeframe": timeframe_name,
        "Days Tested": round(days_tested, 1),
        "Total Trades": total_trades,
        "Wins": wins,
        "Win Rate (%)": round(win_rate, 2),
        "Starting Balance": INITIAL_BALANCE,
        "Ending Balance": round(balance, 2),
        "Net Profit ($)": round(total_profit, 2)
    }

# ==========================================
# MAIN EXECUTION
# ==========================================
if __name__ == "__main__":
    print(f"{'='*65}")
    print(f"KALMAN BOT BACKTEST REPORT (XAUUSD)")
    print(f"Initial Balance: ${INITIAL_BALANCE} | Risk: 1% Total (0.5% x 2 Tickets)")
    print(f"{'='*65}")
    
    reports = []
    
    for tf, path in DATA_PATHS.items():
        # Adjust file extension if the file actually ends in .xslx instead of .xlsx
        if not os.path.exists(path) and os.path.exists(path.replace(".xlsx", ".xslx")):
            path = path.replace(".xlsx", ".xslx")
            
        if not os.path.exists(path):
            print(f"[!] Could not find data file for {tf} at {path}")
            continue
            
        try:
            print(f"Processing {tf} timeframe...")
            df = pd.read_excel(path)
            
            # Standardize column names based on your image
            df.columns = [c.strip().lower() for c in df.columns]
            
            # Ensure the 'time' column is treated as datetime for the days_tested math
            df['time'] = pd.to_datetime(df['time'])
            
            # Calculate Indicators
            df = apply_indicators(df)
            
            # Run simulation
            res = run_backtest(df, tf)
            reports.append(res)
        except Exception as e:
            print(f"[!] Error processing {tf}: {e}")

    # Display clean table
    if reports:
        report_df = pd.DataFrame(reports)
        print("\n" + "="*80)
        print(report_df.to_string(index=False))
        print("="*80)