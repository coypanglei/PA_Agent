from dataclasses import dataclass
import pandas as pd

SIGNAL_COLUMNS = ['signal_id','bar','time','setup','side','entry','stop','target','expiry_bar','background','evidence','rule_ids','status','status_reason','fill_bar','initial_risk']
TRADE_COLUMNS = ['signal_id','setup','side','entry_bar','exit_bar','entry_time','exit_time','entry_price','exit_price','stop','target','units','initial_risk','planned_risk_cash','net_pnl','r_multiple','equity','exit_reason','evidence','rule_ids']
STATE_COLUMNS = ['bar','time','background','direction','candidate','candidate_count','breakout_bar','breakout_level','evidence','rule_ids']
@dataclass
class PAResult:
    trades: pd.DataFrame
    signals: pd.DataFrame
    states: pd.DataFrame
    features: pd.DataFrame
    summary: dict
    journal: pd.DataFrame
