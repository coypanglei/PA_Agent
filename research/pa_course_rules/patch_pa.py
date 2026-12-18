"""给引擎接上 pa_course（默认全部关闭）。可重复运行。"""
import pathlib, re
def nl_of(path):
    return "\r\n" if b"\r\n" in pathlib.Path(path).read_bytes() else "\n"
def patch(path, old, new):
    p = pathlib.Path(path); s = p.read_text(encoding="utf-8")
    if new in s:
        print("already", path); return
    assert s.count(old) == 1, f"anchor x{s.count(old)} in {path}: {old[:60]!r}"
    p.write_text(s.replace(old, new), encoding="utf-8", newline=""); print("patched", path)

f = "pa_engine/config.py"; nl = nl_of(f)
cls = nl.join([
    "class PaCourseParams(_M):",
    "    \"\"\"PA course entry rules (pa_engine/setups/pa_course.py). Everything off by default = previous behaviour.\"\"\"",
    "    # 1a extra locations: 50% retracement of the last swing leg, third push of a three-push wedge",
    "    fib50_zones: bool = False",
    "    wedge_zones: bool = False",
    "    loc_mode: Literal[\"zone\", \"bonus\"] = \"zone\"  # zone = extra zones for range_fade/failed_breakout; bonus = risk_mult only",
    "    loc_lookback: int = 60",
    "    loc_width_atr: float = 0.3",
    "    fib_min_leg_atr: float = 2.0",
    "    loc_near_atr: float = 0.3",
    "    loc_bonus_risk_mult: float = 1.5",
    "    filter_setups: list[str] = Field(default_factory=lambda: [\"range_fade\", \"failed_breakout\"])",
    "    # 1b stricter signal bar for counter-trend signals in a strong trend",
    "    strict_ct: bool = False",
    "    strict_slope_atr: float = 0.1",
    "    strict_side_frac: float = 0.7",
    "    strict_trend_bars: int = 0  # >0: also strong when the last N bars were all with-trend trend bars",
    "    strict_close_pos: float = 0.8",
    "    strict_body: float = 0.5",
    "    strict_range_mult: float = 0.0  # >0: signal bar range >= mult x mean range of the previous 3 bars",
    "    # 2a counter-trend reversal: only the second attempt (H2/L2)",
    "    second_entry: bool = False",
    "    second_setups: list[str] = Field(default_factory=lambda: [\"range_fade\", \"failed_breakout\"])",
    "    second_window: int = 12",
    "    second_min_gap: int = 2",
    "    second_near_atr: float = 1.0",
    "    second_stop_buffer_atr: float = 0.1",
    "    # 3a range_fade as a real limit order at the zone edge (replaces the stop-entry range_fade signals)",
    "    rf_zone_limit: bool = False",
    "    rl_approach_atr: float = 1.0",
    "    rl_sl_buffer_atr: float = 0.5",
    "    rl_valid_bars: int = 2",
    "    limit_through_ticks: int = 0  # SimBroker: pa limit orders fill only when price trades this many ticks through",
    "    # 3b skip big signal bars in the middle third of the recent range",
    "    midbar_filter: bool = False",
    "    midbar_atr: float = 1.5",
    "    midbar_lookback: int = 20",
    "", "", ""])
patch(f, "class Params(_M):", cls + "class Params(_M):")
s = pathlib.Path(f).read_text(encoding="utf-8")
m = re.search(r"^(\s+)risk: RiskParams = Field\(default_factory=RiskParams\)" + re.escape(nl), s, re.M)
assert m, "risk field not found"
line = m.group(0)
patch(f, line, line + m.group(1) + "pa_course: PaCourseParams = Field(default_factory=PaCourseParams)" + nl)

f = "pa_engine/setups/base.py"; nl = nl_of(f)
patch(f, "            z = zones_at(self.bars, self.f, i, self.p.zones)" + nl,
         "            z = zones_at(self.bars, self.f, i, self.p.zones)" + nl +
         "            pc = self.p.pa_course" + nl +
         "            if (pc.fib50_zones or pc.wedge_zones) and pc.loc_mode == \"zone\":" + nl +
         "                from pa_engine.setups.pa_course import extra_zones" + nl + nl +
         "                z = z + extra_zones(self.bars, self.f, i, self.p)" + nl)

f = "pa_engine/engine/core.py"; nl = nl_of(f)
patch(f, "        self._blackout_logged_day: int | None = None" + nl,
         "        self._blackout_logged_day: int | None = None" + nl +
         "        from pa_engine.setups.pa_course import PaCourseGate, pa_enabled" + nl + nl +
         "        self._pa = PaCourseGate(params) if pa_enabled(params) else None  # None = PA course rules off" + nl)
patch(f, "        for sig in scan(ctx, i):" + nl, "        for sig in self._scan(ctx, i):" + nl)
patch(f, "            seen.add(dedupe)" + nl,
         "            seen.add(dedupe)" + nl +
         "            if self._pa is not None:" + nl +
         "                why = self._pa.check(sig, bars, f, i)" + nl +
         "                if why:" + nl +
         "                    self.log.add(\"veto\", id=sig.id, setup=sig.setup, reason=why)" + nl +
         "                    continue" + nl)
patch(f, "    # ---- main step -----------------------------------------------------" + nl,
         nl.join([
             "    def _scan(self, ctx: Ctx, i: int) -> list[Signal]:",
             "        sigs = scan(ctx, i)",
             "        if self.p.pa_course.rf_zone_limit:",
             "            from pa_engine.setups.pa_course import zone_limit_signals",
             "",
             "            sigs = [s for s in sigs if s.setup != \"range_fade\"] + zone_limit_signals(ctx, i)",
             "        return sigs",
             "", ""]) + "    # ---- main step -----------------------------------------------------" + nl)

f = "pa_engine/exec/sim_broker.py"; nl = nl_of(f)
patch(f, "                elif sig.entry_type == \"limit\" and ask_l <= sig.entry:",
         "                elif sig.entry_type == \"limit\" and ask_l <= sig.entry - self._through(sig):")
patch(f, "                elif sig.entry_type == \"limit\" and sub.high >= sig.entry:",
         "                elif sig.entry_type == \"limit\" and sub.high >= sig.entry + self._through(sig):")
patch(f, "    # ---- simulation ------------------------------------------------------" + nl,
         "    def _through(self, sig: Signal) -> float:" + nl +
         "        \"\"\"Worst-case limit fill for PA-course limit orders: price must trade N ticks through (0 = touch).\"\"\"" + nl +
         "        n = self.p.pa_course.limit_through_ticks" + nl +
         "        return n * self.bars.tick if n and sig.meta.get(\"pa_limit\") else 0.0" + nl + nl +
         "    # ---- simulation ------------------------------------------------------" + nl)
