"""PA 课程三条入场规则：生成参数副本 config/engine/params/v038_pa_*.json（v038.json 原样复制 + 一处改动）。"""
import json, pathlib
P = pathlib.Path("config/engine/params")
base = json.loads((P / "v038.json").read_text(encoding="utf-8"))
STRICT = {"strict_ct": True, "strict_slope_atr": 0.1, "strict_close_pos": 0.75, "strict_body": 0.5}
MID = {"midbar_filter": True, "midbar_atr": 2.0}
SPECS = {
    "v038_pa_1a_fib_bonus": ({"pa_course": {"fib50_zones": True, "loc_mode": "bonus"}}, "1a: 50% pullback level -> risk x1.5"),
    "v038_pa_1a_both_zone": ({"pa_course": {"fib50_zones": True, "wedge_zones": True, "loc_mode": "zone"}}, "1a: fib50 + wedge as extra zones"),
    "v038_pa_1b_strict": ({"pa_course": STRICT}, "1b: counter-trend in strong trend needs close_pos>=0.75, body>=0.5"),
    "v038_pa_2a_second_fb": ({"pa_course": {"second_entry": True, "second_window": 12, "second_near_atr": 1.0, "second_setups": ["failed_breakout"]}}, "2a: failed_breakout only on the 2nd reversal (H2/L2)"),
    "v038_pa_2a_second_both": ({"pa_course": {"second_entry": True, "second_window": 16, "second_near_atr": 1.0}}, "2a: rf+fb only on the 2nd reversal"),
    "v038_pa_2b_tp_add": ({"setups": {"trend_pullback": {"enabled": True, "min_count": 1, "ema_touch_atr": 0.6}}}, "2b: + trend_pullback H1/L1"),
    "v038_pa_3a_limit": ({"pa_course": {"rf_zone_limit": True, "rl_approach_atr": 0.5, "rl_sl_buffer_atr": 0.8, "limit_through_ticks": 10}}, "3a: range_fade as zone-edge limit, worst-case fill"),
    "v038_pa_3b_midbar2": ({"pa_course": MID}, "3b: skip signal bars > 2 ATR in the middle third of the 20-bar range"),
    "v038_pa_combo": ({"pa_course": {**STRICT, **MID}}, "1b + 3b"),
    "v038_pa_combo_round50_tp1f30": ({"pa_course": {**STRICT, **MID}, "exits": {"tp1_frac": 0.3},
                                       "risk": {"round50_risk_mult": 1.5, "round50_step": 50.0, "round50_max_atr": 0.2, "round50_max_usd": None}},
                                      "1b + 3b + round50 x1.5 + tp1_frac 0.3"),
}
def merge(d, u):
    for k, v in u.items():
        if isinstance(v, dict) and isinstance(d.get(k), dict):
            merge(d[k], v)
        else:
            d[k] = v
for name, (ch, note) in SPECS.items():
    out = P / f"{name}.json"
    if out.exists():
        print("exists", out); continue
    d = json.loads(json.dumps(base)); merge(d, ch)
    d["version"], d["parent"], d["note"] = name, "v038", "v038 copy; " + note
    out.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"); print("wrote", out)
