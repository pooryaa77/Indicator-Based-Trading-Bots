# indicators.py
import pandas as pd
import numpy as np

def calc_atr(df, length):
    """Calculates True Range and applies Wilder's Smoothing (RMA) to match PineScript ta.atr"""
    high_low = df['high'] - df['low']
    high_close = np.abs(df['high'] - df['close'].shift(1))
    low_close = np.abs(df['low'] - df['close'].shift(1))
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    
    # Wilder's Smoothing (RMA)
    atr = tr.ewm(alpha=1.0/length, adjust=False).mean()
    return atr

def calc_wma(series, length):
    """Calculates Weighted Moving Average"""
    weights = np.arange(1, length + 1)
    return series.rolling(length).apply(lambda prices: np.dot(prices, weights) / weights.sum(), raw=True)

def calc_sma(series, length):
    """Calculates Simple Moving Average"""
    return series.rolling(window=length).mean()

def apply_indicators(df, kalman_len, k_R, k_Q, ma_length, ma_type, tick_size):
    """Calculates ATR, Moving Average, and the Adaptive Kalman Filter"""
    
    # 1. Calculate MA
    if ma_type.upper() == "WMA":
        df['MA'] = calc_wma(df['close'], ma_length)
    else:
        df['MA'] = calc_sma(df['close'], ma_length)

    # 2. Calculate Volatility (ATR)
    df['ATR'] = calc_atr(df, kalman_len)

    # 3. Adaptive Kalman Filter
    kalman_est = np.full(len(df), np.nan)
    P = 1.0
    epsilon = tick_size * 10
    
    closes = df['close'].values
    atrs = df['ATR'].values

    for i in range(len(df)):
        vol = atrs[i]
        if np.isnan(vol):
            continue
            
        vol = max(vol, epsilon)
        R = (k_R * vol)**2
        Q = (k_Q * vol)**2
        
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
    
    # Determine Kalman Trend (Green if rising, Red if falling)
    df['Kalman_Green'] = df['Kalman'] > df['Kalman'].shift(1)
    df['Kalman_Red'] = df['Kalman'] < df['Kalman'].shift(1)
    
    return df