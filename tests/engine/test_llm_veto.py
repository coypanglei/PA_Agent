from pa_engine.backtest.runner import run_backtest
from pa_engine.config import Params, with_overrides
from pa_engine.llm.veto import VetoCache, make_veto_filter, parse_verdict

from tests.engine.helpers import random_walk


def test_parse_verdict_is_strict():
    assert parse_verdict('ok {"verdict":"veto","reason":"inside_barbwire"}') == ("veto", "inside_barbwire")
    assert parse_verdict('{"verdict":"maybe","reason":"x"}') == ("allow", "other")
    assert parse_verdict("garbage") == ("allow", "parse_error")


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
