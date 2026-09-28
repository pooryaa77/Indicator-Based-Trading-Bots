#!/usr/bin/env python3
import pandas as pd
import numpy as np
from datetime import datetime, timezone

# --- Backtesting Imports ---
from backtesting import Backtest, Strategy
from backtesting.lib import crossover

# --- MT5 Imports ---
import MetaTrader5 as mt5
try:
    # Assumes mt5_bootstrap.py is in the same directory
    from mt5_bootstrap import mt5_bootstrap
except ImportError:
    print("Error: Could not find mt5_bootstrap.py.")
    print("Please make sure it is in the same folder as this script.")
    exit()

# =========
# 1. HEIKEN ASHI FUNCTION
# (Copied directly from your justchart.py)
# =========
def calculate_smoothed_ha(df, len1=10, len2=10):
    """
    Calculates the Smoothed Heiken Ashi candles.
    Assumes df has lowercase columns: 'open', 'high', 'low', 'close'.
    """
    data = df.copy()

    # Step 1: First smoothing (EMA of regular OHLC)
    o = data['open'].ewm(span=len1, adjust=False).mean()
    c = data['close'].ewm(span=len1, adjust=False).mean()
    h = data['high'].ewm(span=len1, adjust=False).mean()
    l = data['low'].ewm(span=len1, adjust=False).mean()

    # Step 2: Calculate initial Heiken Ashi values
    haclose = (o + h + l + c) / 4
    haopen = pd.Series(index=data.index, dtype='float64')

    for i in range(len(data)):
        if i == 0:
            haopen.iloc[i] = (o.iloc[i] + c.iloc[i]) / 2
        else:
            haopen.iloc[i] = (haopen.iloc[i-1] + haclose.iloc[i-1]) / 2

    hahigh = pd.concat([h, haopen, haclose], axis=1).max(axis=1)
    halow = pd.concat([l, haopen, haclose], axis=1).min(axis=1)

    # Step 3: Second smoothing (EMA of HA values)
    o2 = haopen.ewm(span=len2, adjust=False).mean()
    c2 = haclose.ewm(span=len2, adjust=False).mean()
    h2 = hahigh.ewm(span=len2, adjust=False).mean()
    l2 = halow.ewm(span=len2, adjust=False).mean()

    # Step 4: Determine color
    # 1 = bullish (lime), 0 = bearish (red)
    col = np.where(o2 > c2, 1, 0) 

    smoothed_ha_df = pd.DataFrame({
        'ha_open': o2,
        'ha_high': h2,
        'ha_low': l2,
        'ha_close': c2,
        'color': col # Use 1 for lime, 0 for red
    })

    return smoothed_ha_df

# =========
# 2. TRADING STRATEGY CLASS
# This is the NEW "State-Based" logic
# =========
class HAStrategy(Strategy):
    
    # These parameters can be tuned
    ha_len1 = 10
    ha_len2 = 10

    def init(self):
        # 1. Initialize the Heiken Ashi indicator
        self.ha_color = self.I(
            lambda: ha_indicator(self.data.df), 
            name="HA_Color"
        )

    def next(self):
        # `next()` is called for every candle
        
        # We need at least one bar to get the last color
        if len(self.ha_color) < 1:
            return

        # 1. Get the signal (the color of the LAST closed candle)
        # 1 = lime (bullish), 0 = red (bearish)
        last_color = self.ha_color[-1] 
        
        # Set a fixed lot size (like in your autotrade.py)
        my_trade_size = 0.10 # This matches VOLUME_LOTS

        # 2. Apply the new STATE-BASED logic
        
        # State 1: Heiken is BULLISH (lime)
        if last_color == 0: 
            # We MUST be in a long position.
            
            if self.position.is_short:
                # FLIP: Close the short, open a long
                self.position.close() 
                self.buy(size=my_trade_size)
            elif not self.position:
                # NEW: No position open, so open a long
                self.buy(size=my_trade_size)
            # else: (self.position.is_long) -> Do nothing. We are in the correct state.

        # State 2: Heiken is BEARISH (red)
        elif last_color == 1: 
            # We MUST be in a short position.
            
            if self.position.is_long:
                # FLIP: Close the long, open a short
                self.position.close()
                self.sell(size=my_trade_size)
            elif not self.position:
                # NEW: No position open, so open a short
                self.sell(size=my_trade_size)
            # else: (self.position.is_short) -> Do nothing. We are in the correct state.

# =========
# 3. HELPER FUNCTIONS
# =========
def ha_indicator(data_df):
    """
    Wrapper function to calculate HA and return just the color series
    required by backtesting.py.
    """
    # The library provides data with Capitalized columns
    df_lower = data_df.rename(columns=str.lower)
    ha_df = calculate_smoothed_ha(df_lower, len1=10, len2=10)
    return ha_df['color']

def get_mt5_data(symbol: str, timeframe_str: str, start_dt: datetime, end_dt: datetime) -> pd.DataFrame:
    """
    Fetches historical data directly from MT5 for backtesting.
    """
    print(f"[{datetime.now(timezone.utc).isoformat()}] Connecting to MT5...")
    # 1. Connect to MT5 (using your bootstrap file)
    # This uses the MT5_PATH set in your autotrade.py or environment
    try:
        mt5_bootstrap(symbol)
    except RuntimeError as e:
        print(f"Failed to connect to MT5. Is the terminal running? Is MT5_PATH set?")
        print(f"Error: {e}")
        return pd.DataFrame() # Return empty df

    print(f"[{datetime.now(timezone.utc).isoformat()}] Connection successful.")
    
    # 2. Map timeframe string to MT5 constant
    tf_map = {
        "M1": mt5.TIMEFRAME_M1,
        "M5": mt5.TIMEFRAME_M5,
        "M15": mt5.TIMEFRAME_M15,
        "M30": mt5.TIMEFRAME_M30,
        "H1": mt5.TIMEFRAME_H1,
        "H4": mt5.TIMEFRAME_H4,
        "D1": mt5.TIMEFRAME_D1,
    }
    tf_const = tf_map.get(timeframe_str.upper())
    if tf_const is None:
        print(f"Error: Timeframe '{timeframe_str}' not supported by this script.")
        mt5.shutdown()
        return pd.DataFrame()

    # 3. Fetch data
    print(f"[{datetime.now(timezone.utc).isoformat()}] Fetching {symbol} {timeframe_str} data from {start_dt} to {end_dt}...")
    rates = mt5.copy_rates_range(symbol, tf_const, start_dt, end_dt)
    
    # 4. Shutdown connection
    mt5.shutdown()
    print(f"[{datetime.now(timezone.utc).isoformat()}] MT5 connection closed.")
    
    if rates is None or len(rates) == 0:
        print(f"Error: No data retrieved from MT5 for {symbol} in that range.")
        return pd.DataFrame()

    # 5. Format into DataFrame
    data = pd.DataFrame(rates)
    # Ensure time is UTC-aware for backtesting.py
    data['time'] = pd.to_datetime(data['time'], unit='s', utc=True)
    data = data.set_index('time')
    
    # Rename columns to what backtesting.py expects
    data = data.rename(columns={
        'open': 'Open',
        'high': 'High',
        'low': 'Low',
        'close': 'Close',
        'tick_volume': 'Volume'
    })
    
    # Filter for necessary columns and drop any missing data
    data = data[['Open', 'High', 'Low', 'Close', 'Volume']].dropna()
    
    print(f"[{datetime.now(timezone.utc).isoformat()}] Loaded {len(data)} bars.")
    return data

# =========
# 4. LOAD DATA AND RUN THE BACKTEST
# =========
if __name__ == "__main__":
    
    # --- Configuration ---
    SYMBOL = "XAUUSD"
    TIMEFRAME = "H1" # Must match a key in tf_map (e.g., "M15", "H1", "D1")
    
    # Define your backtest period
    START_DATE = datetime(2023, 1, 1, tzinfo=timezone.utc)
    END_DATE = datetime(2023, 12, 31, tzinfo=timezone.utc)
    
    # --- End Configuration ---
    
    # 1. Fetch data directly from MT5
    data = get_mt5_data(SYMBOL, TIMEFRAME, START_DATE, END_DATE)

    if data.empty:
        print("No data loaded. Exiting.")
        exit()

    print(f"Running backtest on {len(data)} bars from {data.index[0]} to {data.index[-1]}...")

    # 2. Configure the backtest
    bt = Backtest(
        data,
        HAStrategy,
        cash=10000,       # Starting cash
        commission=.002,  # Example 0.2% commission
        exclusive_orders=True,
        margin=0.01       # IMPORTANT: Set leverage (e.g., 0.01 for 100:1)
    )

    # 3. Run the backtest
    stats = bt.run()

    # 4. Print and plot results
    print(stats)
    bt.plot()