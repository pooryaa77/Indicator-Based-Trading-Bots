# mt5_connector.py
import MetaTrader5 as mt5
import pandas as pd
import config
from datetime import datetime, timezone

def connect():
    print(f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] Connecting to MT5...")
    if not mt5.initialize(
        path=config.MT5_PATH,
        login=config.MT5_LOGIN,
        password=config.MT5_PASSWORD,
        server=config.MT5_SERVER
    ):
        print("initialize() failed, error code =", mt5.last_error())
        quit()
    print("Successfully connected to MT5.")

def get_historical_data(symbol, timeframe, n_candles):
    tf_mapping = {
        "1m": mt5.TIMEFRAME_M1, "5m": mt5.TIMEFRAME_M5, "15m": mt5.TIMEFRAME_M15,
        "1h": mt5.TIMEFRAME_H1, "4h": mt5.TIMEFRAME_H4, "1d": mt5.TIMEFRAME_D1
    }
    mt5_tf = tf_mapping.get(timeframe.lower())
    rates = mt5.copy_rates_from_pos(symbol, mt5_tf, 0, n_candles)
    if rates is None:
        return None
    df = pd.DataFrame(rates)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    return df

def normalize_volume(symbol, vol):
    info = mt5.symbol_info(symbol)
    vmin, vmax, vstep = info.volume_min, info.volume_max, info.volume_step
    vol = max(vmin, min(vol, vmax))
    steps = int((vol - vmin) / vstep)
    return round(vmin + steps * vstep, 2)

def calculate_risk_volume(symbol, sl_distance_points, risk_percent):
    acc = mt5.account_info()
    info = mt5.symbol_info(symbol)
    
    risk_money = float(acc.balance) * (risk_percent / 100.0)
    tick_value = info.trade_tick_value
    tick_size = info.trade_tick_size
    
    # Loss for 1 standard lot
    loss_1lot = sl_distance_points * (tick_value / tick_size)
    if loss_1lot <= 0: return info.volume_min
    
    raw_vol = risk_money / loss_1lot
    return normalize_volume(symbol, raw_vol)

def place_trade(symbol, order_type, volume, price, sl, tp, comment):
    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": float(volume),
        "type": order_type,
        "price": price,
        "sl": float(sl),
        "tp": float(tp),
        "deviation": config.DEVIATION_POINTS,
        "magic": config.MAGIC_NUMBER,
        "comment": comment,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    result = mt5.order_send(req)
    if result.retcode != mt5.TRADE_RETCODE_DONE:
        print(f"Order failed: {result.comment} (Code: {result.retcode})")
        return None
    return result.order

def modify_sl(symbol, ticket, new_sl):
    req = {
        "action": mt5.TRADE_ACTION_SLTP,
        "symbol": symbol,
        "position": ticket,
        "sl": float(new_sl),
        "magic": config.MAGIC_NUMBER
    }
    result = mt5.order_send(req)
    return result.retcode == mt5.TRADE_RETCODE_DONE

def get_closed_trade_profit(ticket):
    deals = mt5.history_deals_get(position=ticket)
    if deals is None or len(deals) == 0:
        return 0.0
    net = sum(d.profit + d.swap + d.commission for d in deals)
    return net