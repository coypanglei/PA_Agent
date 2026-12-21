"""Followed-breakout reclaim candidates against a zone frozen before the break."""
from types import SimpleNamespace as NS

import numpy as np
import pytest

from pa_engine.config import FailedBreakoutParams, Params, with_overrides
from pa_engine.features.compute import compute_features
from pa_engine.setups import library
from pa_engine.setups.base import Ctx
from tests.engine.helpers import T0, random_walk

OLD = NS(id="old", kind="unit", low=99.0, high=101.0, born_idx=0, sources=("old",))
NEW = NS(id="new", kind="unit", low=90.0, high=110.0, born_idx=1, sources=("new",))


def _ctx(close=(100.0, 102.0, 103.0, 100.0), open_=(100.0, 101.0, 102.0, 101.0)):
    # Short side: inside close, two closes above zone.high=101 (the second a bull body), reclaim.
    b = NS(close=np.array(close), open=np.array(open_), low=np.array([99.0, 101.0, 102.0, 99.0]),
           high=np.array([101.0, 103.0, 104.0, 102.0]), ts=T0 + 900_000 * np.arange(4), tick=0.01)
    sp = FailedBreakoutParams(sides=[-1], followed_max_bars=8)
    return NS(bars=b, f=NS(atr=np.ones(4)), p=NS(zones=None, setups=NS(failed_breakout=sp)), ledger=[])


@pytest.fixture
def made(monkeypatch):
    calls = []

    def fake(ctx, **kw):
        calls.append(kw)
        return NS(id=f"s{len(calls)}", zone_id=kw["zone_id"], side=kw["side"])

    monkeypatch.setattr(library, "make_signal", fake)
    return calls


def test_zone_comes_from_the_snapshot_before_the_break(monkeypatch, made):
    ctx = _ctx()
    monkeypatch.setattr(library, "zones_at", lambda b, f, i, zp: [OLD] if i == 0 else [NEW])
    out = library._followed_reclaims(ctx, 3, set())
    assert len(out) == 1 and made[0]["zone_id"] == "old"
    assert made[0]["stop"] == pytest.approx(104.0 + 0.1)
    row = ctx.ledger[0]
    assert row["reason"] == "candidate" and row["level"] == 101.0 and row["zone_known_ts"] == T0
    assert row["outside_closes"] == 2


def test_zone_side_already_signalled_by_the_original_is_skipped(monkeypatch, made):
    ctx = _ctx()
    monkeypatch.setattr(library, "zones_at", lambda *a: [OLD])
    assert library._followed_reclaims(ctx, 3, {("old", -1)}) == [] and ctx.ledger == []


def test_no_snapshot_is_taken_after_the_break(monkeypatch, made):
    ctx = _ctx()
    seen = []
    monkeypatch.setattr(library, "zones_at", lambda b, f, i, zp: seen.append(i) or [])
    library._followed_reclaims(ctx, 3, set())
    assert seen == [0]


@pytest.mark.parametrize("close,open_", [
    ((100.0, 102.0, 100.0, 100.0), (100.0, 101.0, 102.0, 101.0)),  # inside close ends the episode
    ((100.0, 100.0, 103.0, 100.0), (100.0, 101.0, 102.0, 101.0)),  # one outside close: original's domain
    ((100.0, 102.0, 103.0, 100.0), (100.0, 101.0, 104.0, 101.0)),  # no with-break body
])
def test_incomplete_episodes_emit_nothing(monkeypatch, made, close, open_):
    ctx = _ctx(close, open_)
    monkeypatch.setattr(library, "zones_at", lambda *a: [OLD])
    assert library._followed_reclaims(ctx, 3, set()) == [] and not made


def test_signals_ignore_bars_after_the_signal_bar():
    bars = random_walk(3000, seed=7)
    p = with_overrides(Params(version="t"), {"setups.failed_breakout.followed_max_bars": 8})
    f = compute_features(bars, p.features, p.regime)
    hits = []
    for i in range(400, len(bars.ts) - 1):
        for s in library.failed_breakout(Ctx(bars=bars, f=f, p=p), i):
            if "fb_followed" in s.meta:
                ev = s.meta["fb_followed"]
                assert ev["zone_known_ts"] < ev["start_ts"] < ev["follow_ts"] < ev["reclaim_ts"] == int(bars.ts[i])
                hits.append((i, s))
    assert hits
    for i, s in hits[:5]:
        cut = bars.slice(0, i + 1)
        again = library.failed_breakout(Ctx(bars=cut, f=compute_features(cut, p.features, p.regime), p=p), i)
        assert any(x.id == s.id and x.entry == s.entry and x.stop == s.stop for x in again)


def test_engine_logs_the_candidate_ledger_only_when_enabled():
    from pa_engine.backtest.runner import run_backtest

    bars = random_walk(3000, seed=7)
    start, end = int(bars.ts[400]), int(bars.ts[-1]) + bars.tf_ms
    off = run_backtest(Params(version="t"), bars, start_ms=start, end_ms=end, keep_events=True)
    assert not [e for e in off.events if e["kind"] == "fb_followed"]
    p = with_overrides(Params(version="t"), {"setups.failed_breakout.followed_max_bars": 8})
    on = run_backtest(p, bars, start_ms=start, end_ms=end, keep_events=True)
    rows = [e for e in on.events if e["kind"] == "fb_followed"]
    assert rows and {r["reason"] for r in rows} <= {
        "candidate", "reclaim_body_wrong_direction", "insufficient_pierce", "geometry_rejected"}
    assert all(r["zone_known_ts"] < r["start_ts"] < r["follow_ts"] < r["reclaim_ts"] == r["ts"] for r in rows)


def test_off_by_default():
    assert Params(version="t").setups.failed_breakout.followed_max_bars == 0
