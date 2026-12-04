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
    cache = cache or LlmCache()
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
    stats = {}
    for name, obj in (("context", ctx), ("veto", veto), ("tp1", tp1)):
        if obj is not None and hasattr(obj, "stats"):
            stats[name] = obj.stats
    return LlmBundle(filters=filters, tp1_hook=tp1, cache=cache, stats=stats)


def build_filters(params: Params, **kw) -> list:
    """Back-compat: signal filters only (veto + day context)."""
    return build_llm(params, **kw).filters
