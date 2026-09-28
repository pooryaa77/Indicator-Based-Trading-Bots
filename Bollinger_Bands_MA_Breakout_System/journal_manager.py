import pandas as pd
import os
from datetime import datetime

JOURNAL_FILE = os.path.join(os.path.dirname(__file__), "trade_journal.csv")

def init_journal():
    if not os.path.exists(JOURNAL_FILE):
        df = pd.DataFrame(columns=[
            "Time_Opened", "Ticket", "Type", "Mode", "Volume", "Entry_Price", 
            "SL", "TP", "Time_Closed", "Profit", "Close_Reason"
        ])
        df.to_csv(JOURNAL_FILE, index=False)

def log_open_position(ticket, order_type, mode, volume, entry_price, sl, tp):
    init_journal()
    df = pd.read_csv(JOURNAL_FILE)
    
    new_row = {
        "Time_Opened": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "Ticket": ticket,
        "Type": "Buy" if order_type == 0 else "Sell",
        "Mode": mode, # "Fixed" or "Trailing"
        "Volume": volume,
        "Entry_Price": entry_price,
        "SL": sl,
        "TP": tp,
        "Time_Closed": "",
        "Profit": 0.0,
        "Close_Reason": ""
    }
    
    df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)
    df.to_csv(JOURNAL_FILE, index=False)

def log_close_position(ticket, profit, close_reason="Closed"):
    init_journal()
    df = pd.read_csv(JOURNAL_FILE)
    
    # Force object/string type to avoid float64 dtype errors on empty columns
    df["Time_Closed"] = df["Time_Closed"].astype("object")
    df["Close_Reason"] = df["Close_Reason"].astype("object")
    
    mask = df["Ticket"] == ticket
    if mask.any():
        df.loc[mask, "Time_Closed"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        df.loc[mask, "Profit"] = profit
        df.loc[mask, "Close_Reason"] = close_reason
        df.to_csv(JOURNAL_FILE, index=False)

def get_open_tickets():
    init_journal()
    df = pd.read_csv(JOURNAL_FILE)
    # Tickets that have empty Time_Closed or NA
    open_df = df[df["Time_Closed"].isna() | (df["Time_Closed"] == "")]
    return open_df["Ticket"].tolist()
