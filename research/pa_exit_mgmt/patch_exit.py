"""Apply the opt-in exit-management switches (defaults off). Run from the PA_Agent root. Idempotent."""
import pathlib, shutil, sys
R = pathlib.Path.cwd()
B = R / "research/pa_exit_mgmt/backup"; B.mkdir(parents=True, exist_ok=True)

def patch(rel, pairs):
    f = R / rel; s = f.read_text(encoding="utf-8")
    if "exit_mgmt" in s or "be_confirm_close" in s:
        print("already", rel); return
    bk = B / (pathlib.Path(rel).name + ".before_exit")
    if not bk.exists(): shutil.copy2(f, bk)
    for a, b in pairs:
        assert s.count(a) == 1, (rel, a[:60], s.count(a)); s = s.replace(a, b)
    f.write_text(s, encoding="utf-8"); print("patched", rel)

patch("pa_engine/config.py", [(
"    max_bars_in_trade: int = 0\n",
"    max_bars_in_trade: int = 0\n"
"    # Opt-in exit experiments (pa_engine/exec/exit_mgmt.py), backtest only. Defaults = previous behaviour.\n"
"    be_confirm_close: bool = False  # after TP1, move to BE(+be_offset_r) only once a bar closes beyond it\n"
"    time_stop_bars: int = 0  # >0: before TP1, close at bar close after N bars if MFE < time_stop_min_r\n"
"    time_stop_min_r: float = 0.5\n"
"    fbt_overrides: dict[str, float | bool | str | None] = Field(default_factory=dict)  # exits for fbt_setups in fbt_regimes\n"
"    fbt_setups: list[str] = Field(default_factory=lambda: [\"failed_breakout\"])\n"
"    fbt_regimes: list[str] = Field(default_factory=lambda: [\"transition\"])\n")])

patch("pa_engine/exec/sim_broker.py", [
("from pa_engine.exec.rules import build_legs, ratchet_sl\n",
 "from pa_engine.exec.rules import build_legs, ratchet_sl\nfrom pa_engine.exec.exit_mgmt import eff_exits, runner_target\n"),
("            ex = self.p.exits\n            # Stage targets",
 "            ex = eff_exits(self.p.exits, sig)  # == self.p.exits unless exits.fbt_overrides applies\n            # Stage targets"),
("            legs = build_legs(sig.entry, sig.side, abs(sig.entry - sig.stop), sig.tp_remote, ex)\n",
 "            legs = build_legs(sig.entry, sig.side, abs(sig.entry - sig.stop), runner_target(self.p.exits, sig), ex)\n"),
("        new_sl = ratchet_sl(pos, self.p.exits)\n",
 "        new_sl = ratchet_sl(pos, eff_exits(self.p.exits, pos.signal))\n")])

patch("pa_engine/engine/core.py", [
("from pa_engine.exec.rules import breakeven_sl, trailing_sl\n",
 "from pa_engine.exec.rules import breakeven_sl, trailing_sl\nfrom pa_engine.exec.exit_mgmt import confirmed_be, eff_exits, time_stop_due\n"),
("            return self.tp1_hook(pos)\n        return breakeven_sl(pos, self.p.exits)\n",
 "            return self.tp1_hook(pos)\n        ex = eff_exits(self.p.exits, pos.signal)\n"
 "        if ex.be_confirm_close and ex.be_after_tp1:\n            pos.signal.meta[\"be_pending\"] = True\n            return None\n"
 "        return breakeven_sl(pos, ex)\n"),
("        for pos in list(self.broker.positions()):\n            if ex.max_bars_in_trade",
 "        for pos in list(self.broker.positions()):\n            ex = eff_exits(self.p.exits, pos.signal)  # == self.p.exits unless exits.fbt_overrides applies\n"
 "            if time_stop_due(pos, ex, (close_ts - pos.fill_ts) // bars.tf_ms):\n"
 "                self.broker.close_position(pos.id, \"time_stop\")\n                continue\n"
 "            if ex.be_confirm_close:\n                be = confirmed_be(pos, ex, close)\n"
 "                if be is not None:\n                    self.broker.modify_sl(pos.id, be)\n"
 "            if ex.max_bars_in_trade")])
src = R / "research/pa_exit_mgmt/exit_mgmt.py"; dst = R / "pa_engine/exec/exit_mgmt.py"
if not dst.exists(): shutil.copy2(src, dst); print("added pa_engine/exec/exit_mgmt.py")
