"""第二步：core.py 打标 + sim_broker.py 按倍数定手数。默认关闭时 _tag_round50 直接 return，risk_mult 不存在 -> 乘 1.0。"""
import pathlib
def patch(path, old, new):
    p = pathlib.Path(path); s = p.read_text(encoding="utf-8")
    if new in s:
        print("already patched", path); return
    assert s.count(old) == 1, f"anchor not unique in {path}: {s.count(old)}"
    p.write_text(s.replace(old, new), encoding="utf-8", newline="")
    print("patched", path)
def nl_of(path):
    return "\r\n" if b"\r\n" in pathlib.Path(path).read_bytes() else "\n"

f = "pa_engine/engine/core.py"; nl = nl_of(f)
patch(f, "            ):" + nl + "                continue" + nl + "            if not self._admit(sig):",
         "            ):" + nl + "                continue" + nl + "            self._tag_round50(sig, bars, f, i)" + nl + "            if not self._admit(sig):")
helper = nl.join([
    "    # ---- opt-in round-number risk scaling (risk.round50_*) ----------------------",
    "    def _tag_round50(self, sig: Signal, bars: BarFrame, f: Features, i: int) -> None:",
    "        \"\"\"Mark ``sig.meta['risk_mult']`` when the signal extreme (low of bars i-2..i for longs, high for shorts)",
    "        is within round50_max_atr x ATR or round50_max_usd of a multiple of round50_step. No-op when the mult is 1.\"\"\"",
    "        rp = self.p.risk",
    "        mult = float(rp.round50_risk_mult)",
    "        if mult == 1.0 or rp.round50_step <= 0:",
    "            return",
    "        lo = max(0, i - 2)",
    "        ext = float(bars.low[lo:i + 1].min()) if sig.side == 1 else float(bars.high[lo:i + 1].max())",
    "        step = float(rp.round50_step)",
    "        dist = abs(ext - round(ext / step) * step)",
    "        atr = float(f.atr[i])",
    "        near_atr = rp.round50_max_atr is not None and atr > 0 and dist <= float(rp.round50_max_atr) * atr",
    "        near_usd = rp.round50_max_usd is not None and dist <= float(rp.round50_max_usd)",
    "        if near_atr or near_usd:",
    "            sig.meta[\"risk_mult\"] = mult",
    "            sig.meta[\"round50_dist\"] = round(dist, 4)",
    "", ""])
patch(f, "    # ---- main step -----------------------------------------------------" + nl,
         helper + "    # ---- main step -----------------------------------------------------" + nl)

f = "pa_engine/exec/sim_broker.py"; nl = nl_of(f)
patch(f, "lots, partial, why = size_lots(self.spec, equity=base, risk_pct=rp.risk_pct, stop_distance=sig.risk,",
         "# risk_mult only exists when risk.round50_risk_mult is enabled; otherwise x1.0 (unchanged)." + nl +
         "        mult = float(sig.meta.get(\"risk_mult\", 1.0))" + nl +
         "        lots, partial, why = size_lots(self.spec, equity=base, risk_pct=rp.risk_pct * mult, stop_distance=sig.risk,")
