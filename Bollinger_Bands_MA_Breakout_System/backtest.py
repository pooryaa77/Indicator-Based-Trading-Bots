import pandas as pd
import pandas_ta as ta
import numpy as np

FILE_PATH = r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\1min\XAUUSD_1min.xlsx"
START_BALANCE = 10000.0
RISK_PER_POS = 0.005 # 0.5% risk

def calculate_smma(series, length):
    return series.ewm(alpha=1.0/length, adjust=False).mean()

def run_backtest():
    print("Loading data...")
    df = pd.read_excel(FILE_PATH)
    df['time'] = pd.to_datetime(df['time'])
    
    print("Calculating indicators...")
    df['ma1'] = calculate_smma(df['close'], 13)
    df['ma2'] = df['close'].ewm(span=18, adjust=False).mean()
    df['ma3'] = df['close'].ewm(span=50, adjust=False).mean()
    
    bbands = ta.bbands(df['close'], length=20, std=2)
    if bbands is not None:
        df['bb_mid'] = bbands['BBM_20_2.0_2.0']
    else:
        df['bb_mid'] = pd.Series([None] * len(df))
        
    df['atr'] = ta.atr(df['high'], df['low'], df['close'], length=14)
    
    df = df.dropna().reset_index(drop=True)
    
    balance = START_BALANCE
    active_fixed = None
    active_trail = None
    pending_sell = None
    pending_buy = None
    trades = []
    
    print("Simulating...")
    for i in range(1, len(df)):
        prev = df.iloc[i-1]
        curr = df.iloc[i]
        
        # 1. Manage Active Positions
        if active_fixed is not None:
            hit = False
            pnl = 0.0
            
            if active_fixed['type'] == 'buy':
                if curr['low'] <= active_fixed['sl']:
                    pnl = -1.0 * (balance * RISK_PER_POS)
                    hit = True
                elif curr['high'] >= active_fixed['tp']:
                    pnl = 1.5 * (balance * RISK_PER_POS)
                    hit = True
            else:
                if curr['high'] >= active_fixed['sl']:
                    pnl = -1.0 * (balance * RISK_PER_POS)
                    hit = True
                elif curr['low'] <= active_fixed['tp']:
                    pnl = 1.5 * (balance * RISK_PER_POS)
                    hit = True
                    
            if hit:
                balance += pnl
                trades.append({'type': 'Fixed', 'pnl': pnl, 'win': pnl > 0})
                active_fixed = None
                
        if active_trail is not None:
            hit = False
            pnl = 0.0
            
            if active_trail['type'] == 'buy':
                if curr['low'] <= active_trail['sl']:
                    r_dist = active_trail['entry_sl_dist']
                    profit_price = active_trail['sl'] - active_trail['entry']
                    pnl_r = profit_price / r_dist
                    pnl = pnl_r * (balance * RISK_PER_POS)
                    hit = True
                else:
                    candidate_sl = curr['close'] - active_trail['trail_dist']
                    if candidate_sl > active_trail['sl']:
                        active_trail['sl'] = candidate_sl
            else:
                if curr['high'] >= active_trail['sl']:
                    r_dist = active_trail['entry_sl_dist']
                    profit_price = active_trail['entry'] - active_trail['sl']
                    pnl_r = profit_price / r_dist
                    pnl = pnl_r * (balance * RISK_PER_POS)
                    hit = True
                else:
                    candidate_sl = curr['close'] + active_trail['trail_dist']
                    if candidate_sl < active_trail['sl']:
                        active_trail['sl'] = candidate_sl
                        
            if hit:
                balance += pnl
                trades.append({'type': 'Trailing', 'pnl': pnl, 'win': pnl > 0})
                active_trail = None
        
        # 2. Check Pending Orders
        if pending_buy is not None:
            if curr['low'] <= pending_buy['price']:
                entry = pending_buy['price']
                sl = entry - pending_buy['sl_dist']
                tp = entry + pending_buy['tp_dist']
                
                # Check intra-candle hit
                if curr['low'] <= sl:
                    pnl_f = -1.0 * (balance * RISK_PER_POS)
                    balance += pnl_f
                    trades.append({'type': 'Fixed', 'pnl': pnl_f, 'win': False})
                    
                    pnl_t = -1.0 * (balance * RISK_PER_POS)
                    balance += pnl_t
                    trades.append({'type': 'Trailing', 'pnl': pnl_t, 'win': False})
                else:
                    # Check intra-candle TP for fixed
                    if curr['high'] >= tp:
                        pnl_f = 1.5 * (balance * RISK_PER_POS)
                        balance += pnl_f
                        trades.append({'type': 'Fixed', 'pnl': pnl_f, 'win': True})
                    else:
                        active_fixed = {
                            'type': 'buy',
                            'entry': entry,
                            'sl': sl,
                            'tp': tp
                        }
                    
                    active_trail = {
                        'type': 'buy',
                        'entry': entry,
                        'sl': sl,
                        'entry_sl_dist': pending_buy['sl_dist'],
                        'trail_dist': pending_buy['sl_dist']
                    }
                    candidate_sl = curr['close'] - pending_buy['sl_dist']
                    if candidate_sl > active_trail['sl']:
                        active_trail['sl'] = candidate_sl

            pending_buy = None
            
        if pending_sell is not None:
            if curr['high'] >= pending_sell['price']:
                entry = pending_sell['price']
                sl = entry + pending_sell['sl_dist']
                tp = entry - pending_sell['tp_dist']
                
                # Check intra-candle hit
                if curr['high'] >= sl:
                    pnl_f = -1.0 * (balance * RISK_PER_POS)
                    balance += pnl_f
                    trades.append({'type': 'Fixed', 'pnl': pnl_f, 'win': False})
                    
                    pnl_t = -1.0 * (balance * RISK_PER_POS)
                    balance += pnl_t
                    trades.append({'type': 'Trailing', 'pnl': pnl_t, 'win': False})
                else:
                    # Check intra-candle TP for fixed
                    if curr['low'] <= tp:
                        pnl_f = 1.5 * (balance * RISK_PER_POS)
                        balance += pnl_f
                        trades.append({'type': 'Fixed', 'pnl': pnl_f, 'win': True})
                    else:
                        active_fixed = {
                            'type': 'sell',
                            'entry': entry,
                            'sl': sl,
                            'tp': tp
                        }
                        
                    active_trail = {
                        'type': 'sell',
                        'entry': entry,
                        'sl': sl,
                        'entry_sl_dist': pending_sell['sl_dist'],
                        'trail_dist': pending_sell['sl_dist']
                    }
                    candidate_sl = curr['close'] + pending_sell['sl_dist']
                    if candidate_sl < active_trail['sl']:
                        active_trail['sl'] = candidate_sl

            pending_sell = None
            
        # 3. Setup New Pending Orders
        if active_fixed is None and active_trail is None:
            bullish = prev['ma1'] > prev['ma3'] and prev['ma2'] > prev['ma3']
            bearish = prev['ma1'] < prev['ma3'] and prev['ma2'] < prev['ma3']
            bb_between = (min(prev['ma1'], prev['ma2']) <= prev['bb_mid'] <= max(prev['ma1'], prev['ma2']))
            
            if bb_between:
                if bearish and prev['close'] < prev['ma1']:
                    pending_sell = {
                        'price': prev['ma1'],
                        'sl_dist': 1.2 * prev['atr'],
                        'tp_dist': 1.8 * prev['atr']
                    }
                elif bullish and prev['close'] > prev['ma1']:
                    pending_buy = {
                        'price': prev['ma1'],
                        'sl_dist': 1.2 * prev['atr'],
                        'tp_dist': 1.8 * prev['atr']
                    }
                    
    # Reporting
    fixed_trades = [t for t in trades if t['type'] == 'Fixed']
    trail_trades = [t for t in trades if t['type'] == 'Trailing']
    
    fixed_win_rate = sum([1 for t in fixed_trades if t['win']]) / len(fixed_trades) * 100 if len(fixed_trades) > 0 else 0
    trail_win_rate = sum([1 for t in trail_trades if t['win']]) / len(trail_trades) * 100 if len(trail_trades) > 0 else 0
    
    days = (df['time'].iloc[-1] - df['time'].iloc[0]).days if len(df) > 0 else 0
    
    print("\n--- BACKTEST REPORT ---")
    print(f"Total Days Tested: {days}")
    print(f"Total Trades Executed: {len(trades)}")
    print(f"  - Fixed Position Trades: {len(fixed_trades)}")
    print(f"  - Trailing Position Trades: {len(trail_trades)}")
    print(f"Starting Balance: ${START_BALANCE:.2f}")
    print(f"Final Balance: ${balance:.2f}")
    print(f"Total Profit: ${(balance - START_BALANCE):.2f}")
    print(f"Fixed SL/TP Win Rate: {fixed_win_rate:.2f}%")
    print(f"Trailing SL Win Rate: {trail_win_rate:.2f}%")
    print("-----------------------\n")

if __name__ == "__main__":
    run_backtest()
