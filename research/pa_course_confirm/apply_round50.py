"""给引擎加一个默认关闭的 $50 整数位加仓开关（risk.round50_*）。默认 round50_risk_mult=1.0 时代码直接 return，行为不变。"""
import pathlib
def patch(path, old, new):
    p = pathlib.Path(path); s = p.read_text(encoding="utf-8")
    if new in s:
        print("already patched", path); return
    assert s.count(old) == 1, f"anchor not unique in {path}: {s.count(old)}"
    p.write_text(s.replace(old, new), encoding="utf-8", newline="")
    print("patched", path)

nl = "\r\n" if b"\r\n" in pathlib.Path("pa_engine/config.py").read_bytes() else "\n"
patch("pa_engine/config.py",
      '    risk_basis: Literal["r", "money"] = "r"' + nl,
      '    risk_basis: Literal["r", "money"] = "r"' + nl +
      '    # Opt-in (PA course idea): scale an order\'s risk when its signal extreme is near a round-number level' + nl +
      '    # (multiple of round50_step). 1.0 (default) = off, identical to previous behaviour. Backtest (SimBroker) only;' + nl +
      '    # the live Mt5Broker ignores it. Still counted in max_total_risk_pct via risk_units.' + nl +
      '    round50_risk_mult: float = 1.0' + nl +
      '    round50_step: float = 50.0' + nl +
      '    round50_max_atr: float | None = 0.2  # near = distance <= this x ATR(14) of the signal bar' + nl +
      '    round50_max_usd: float | None = None  # or distance <= this many price units' + nl)

nl = "\r\n" if b"\r\n" in pathlib.Path("pa_engine/engine/core.py").read_bytes() else "\n"
patch("pa_engine/engine/core.py",
      "            if not self._admit(sig):" + nl + "                continue" + nl + "            if self.broker.place(sig):" + nl + "                placed.append(sig)" + nl,
      "            self._tag_round50(sig, bars, f, i)" + nl +
      "            if not self._admit(sig):" + nl + "                continue" + nl + "            if self.broker.place(sig):" + nl + "                placed.append(sig)" + nl) if False else None
s = pathlib.Path("pa_engine/engine/core.py").read_text(encoding="utf-8")
anchor = "            if not self._admit(sig):" + nl + "                continue" + nl
print("admit anchors:", s.count(anchor))
