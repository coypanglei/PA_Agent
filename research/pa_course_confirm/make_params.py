"""PA 课程两条线索的完整引擎确认：生成参数副本（不改 v038.json）。"""
import json, pathlib, sys
P = pathlib.Path("config/engine/params")
base = json.loads((P / "v038.json").read_text(encoding="utf-8"))
SPECS = {
    "v038_tp1_2r": ({"tp1_r": 2.0}, {}, "v038 copy; only exits.tp1_r=2.0"),
    "v038_tp1_1p5r": ({"tp1_r": 1.5}, {}, "v038 copy; only exits.tp1_r=1.5"),
    "v038_tp1f30": ({"tp1_frac": 0.3}, {}, "v038 copy; only exits.tp1_frac=0.3"),
    "v038_round50": ({}, {"round50_risk_mult": 1.5, "round50_step": 50.0, "round50_max_atr": 0.2, "round50_max_usd": None}, "v038 copy; risk x1.5 when signal extreme within 0.2 ATR of a $50 level"),
    "v038_round50_usd2": ({}, {"round50_risk_mult": 1.5, "round50_step": 50.0, "round50_max_atr": None, "round50_max_usd": 2.0}, "v038 copy; risk x1.5 when signal extreme within $2 of a $50 level"),
    "v038_round50_tp1f30": ({"tp1_frac": 0.3}, {"round50_risk_mult": 1.5, "round50_step": 50.0, "round50_max_atr": 0.2, "round50_max_usd": None}, "v038 copy; round50 x1.5 (0.2 ATR) + tp1_frac=0.3"),
    "v038_round50_tp1_2r": ({"tp1_r": 2.0}, {"round50_risk_mult": 1.5, "round50_step": 50.0, "round50_max_atr": 0.2, "round50_max_usd": None}, "v038 copy; round50 x1.5 (0.2 ATR) + tp1_r=2.0"),
}
which = sys.argv[1:] or list(SPECS)
for name in which:
    exits, risk, note = SPECS[name]
    d = json.loads(json.dumps(base))
    d["version"], d["parent"], d["note"] = name, "v038", note
    d.setdefault("exits", {}).update(exits)
    d.setdefault("risk", {}).update(risk)
    out = P / f"{name}.json"
    if out.exists():
        print("exists, skip", out); continue
    out.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote", out)

