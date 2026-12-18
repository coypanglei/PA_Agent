"""Wire params.llm into engine filters and the TP1 hook."""
from __future__ import annotations

from dataclasses import dataclass, field

from pa_engine.config import Params
from pa_engine.llm.client import Completion, LlmCache
from pa_engine.llm.context import make_context_filter
from pa_engine.llm.tp1 import make_tp1_decide
from pa_engine.llm.veto import make_veto_filter


@dataclass
class LlmBundle:
    filters: list = field(default_factory=list)
    tp1_hook: object | None = None
    cache: LlmCache | None = None
    stats: dict = field(default_factory=dict)


def build_llm(params: Params, *, completion: Completion | None = None, model: str = "",
              cache: LlmCache | None = None) -> LlmBundle:
    enabled = (params.llm.veto, params.llm.context, params.llm.tp1) != ("off", "off", "off")
    if cache is None and enabled:
        cache = LlmCache()
    # Cached replay must use the same model key the live fill wrote under.
    if not model and (params.llm.veto, params.llm.context, params.llm.tp1) != ("off", "off", "off"):
        import os
        model = os.environ.get("PA_ENGINE_LLM_MODEL", "buddy/deepseek-v4.1-flash")
    kw = {"completion": completion, "model": model, "cache": cache}
    filters = []
    ctx = make_context_filter(params.llm.context, params.llm.prompt_version, params.llm.use,
                              tz_hours=params.session.tz_offset_hours, **kw)
    if ctx is not None:
        filters.append(ctx)
    veto = make_veto_filter(params.llm.veto, params.llm.prompt_version, **kw)
    if veto is not None:
        filters.append(veto)
    tp1 = make_tp1_decide(params.llm.tp1, params.llm.prompt_version, params.exits, **kw)
    from pa_engine.setups.downtrend_wide import build_downtrend_wide
    dw = build_downtrend_wide(params)
    if dw is not None:
        filters.append(dw)
    from pa_engine.setups.regime_registry import build_filter
    big = build_filter(params)
    if big is not None:
        filters.append(big)
    from pa_engine.setups.htf_filter import build_htf_filter
    # The downtrend module already implements the weekly gate (block shorts, widen
    # long stops below the threshold), so adding the plain gate would double-gate.
    htf = None if dw is not None else build_htf_filter(params)
    if htf is not None:
        filters.append(htf)
    from pa_engine.setups.vol_state import build_vol_filter
    volf = build_vol_filter(params)
    if volf is not None:
        filters.append(volf)
    from pa_engine.setups.vr_state import build_vr_filter
    vrf = build_vr_filter(params)
    if vrf is not None:
        filters.append(vrf)
    from pa_engine.setups.pa_tradability import build_pa_tradability
    pag = build_pa_tradability(params)
    if pag is not None:
        filters.append(pag)
    from pa_engine.setups.pa_range_gate import build_pa_range_gate
    prg = build_pa_range_gate(params)
    if prg is not None:
        filters.append(prg)
    from pa_engine.setups.pa_atr_floor import build_atr_floor
    af = build_atr_floor(params)
    if af is not None:
        filters.append(af)
    from pa_engine.setups.regime_switch import build_regime_switch
    rs = build_regime_switch(params)
    if rs is not None:
        filters.append(rs)
    from pa_engine.setups.h1_align import build_h1_align
    h1a = build_h1_align(params)
    if h1a is not None:
        filters.append(h1a)
    from pa_engine.setups.spread_gate import build_spread_gate
    sg = build_spread_gate(params)
    if sg is not None:
        filters.append(sg)
    from pa_engine.setups.session_state import build_session_filter
    sessf = build_session_filter(params)
    if sessf is not None:
        filters.append(sessf)
    from pa_engine.setups.bos_state import build_bos_filter
    bosf = build_bos_filter(params)
    if bosf is not None:
        filters.append(bosf)
    from pa_engine.setups.kelly_gate import build_kelly_gate
    kg = build_kelly_gate(params)
    if kg is not None:
        filters.append(kg)
    from pa_engine.setups.pattern_gate import build_pattern_gate
    pg = build_pattern_gate(params)
    if pg is not None:
        filters.append(pg)
    stats = {}
    for name, obj in (("context", ctx), ("veto", veto), ("tp1", tp1)):
        if obj is not None and hasattr(obj, "stats"):
            stats[name] = obj.stats
    if big is not None:
        stats["big_cycle"] = big.per_setup
    return LlmBundle(filters=filters, tp1_hook=tp1, cache=cache, stats=stats)


def build_filters(params: Params, **kw) -> list:
    """Back-compat: signal filters only (veto + day context)."""
    return build_llm(params, **kw).filters
