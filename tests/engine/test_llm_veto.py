from pa_engine.backtest.runner import run_backtest
from pa_engine.config import Params, with_overrides
from pa_engine.llm.client import LlmCache
from pa_engine.llm.context import make_context_filter, parse_context
from pa_engine.llm.tp1 import make_tp1_decide, parse_tp1
from pa_engine.llm.veto import VetoCache, make_veto_filter, parse_verdict

from tests.engine.helpers import random_walk


def test_parse_verdict_is_strict():
    assert parse_verdict('ok {"verdict":"veto","reason":"inside_barbwire"}') == ("veto", "inside_barbwire")
    assert parse_verdict('{"verdict":"maybe","reason":"x"}') == ("allow", "other")
    assert parse_verdict("garbage") == ("allow", "parse_error")
    assert parse_context('{"day_type":"trend","bias":"long"}') == ("trend", "long")
    assert parse_tp1('{"action":"tighten","reason":"climax_at_tp1"}') == ("tighten", "climax_at_tp1")


def test_veto_live_fills_cache_and_cached_replays_identically(tmp_path):
    bars = random_walk(2500, seed=5)
    p = with_overrides(Params(version="t"), {"session.flat_at": None, "session.entry_start": "00:00", "session.entry_end": "23:59"})
    calls = []

    def fake(system, user):
        calls.append(user)
        return '{"verdict":"veto","reason":"poor_signal_bar"}' if len(calls) % 2 else '{"verdict":"allow","reason":"other"}'

    cache = VetoCache(tmp_path / "c.sqlite")
    live = make_veto_filter("live", "v1", completion=fake, model="fake", cache=cache)
    r_live = run_backtest(p, bars, start_ms=int(bars.ts[0]), end_ms=int(bars.ts[-1]) + 1, filters=[live])
    replay = make_veto_filter("cached", "v1", model="fake", cache=cache)
    r_replay = run_backtest(p, bars, start_ms=int(bars.ts[0]), end_ms=int(bars.ts[-1]) + 1, filters=[replay])
    base = run_backtest(p, bars, start_ms=int(bars.ts[0]), end_ms=int(bars.ts[-1]) + 1)
    assert calls and sum(r_live.vetoed.values()) > 0
    assert list(r_live.trades["signal_id"]) == list(r_replay.trades["signal_id"])
    assert replay.stats["miss"] == 0
    assert len(base.trades) > len(r_live.trades)


def test_context_blocks_range_setups_on_trend_days(tmp_path):
    bars = random_walk(2500, seed=7)
    p = with_overrides(Params(version="t"), {"session.flat_at": None, "session.entry_start": "00:00", "session.entry_end": "23:59"})
    cache = LlmCache(tmp_path / "c.sqlite")

    def always_trend(system, user):
        return '{"day_type":"trend","bias":"long"}'

    flt = make_context_filter("live", "v1", ["day_type"], completion=always_trend, model="fake", cache=cache)
    r = run_backtest(p, bars, start_ms=int(bars.ts[0]), end_ms=int(bars.ts[-1]) + 1, filters=[flt])
    assert sum(r.vetoed.values()) > 0
    assert any(k.startswith("llm:day_trend") for k in r.vetoed)


def test_tp1_tighten_locks_half_r(tmp_path):
    from pa_engine.core.types import Position, Signal

    exits = Params(version="t").exits
    cache = LlmCache(tmp_path / "t.sqlite")
    hook = make_tp1_decide("live", "v1", exits, completion=lambda s, u: '{"action":"tighten","reason":"climax_at_tp1"}',
                           model="fake", cache=cache)
    sig = Signal(id="s", setup="range_fade", side=1, entry_type="stop", entry=100.0, stop=99.0, tp1=101.0, tp_remote=103.0,
                 ts=0, expires_ts=1)
    pos = Position(id="p", signal=sig, side=1, fill_price=100.0, fill_idx=0, fill_ts=0, sl=99.0, init_sl=99.0,
                   legs=[], best=101.0, worst=99.5, tp1_done=True)
    sl = hook(pos)
    assert sl is not None and abs(sl - 100.5) < 1e-9
    assert hook.stats["tighten"] == 1
