from unittest.mock import Mock

import pytest

from pa_engine.config import Params, with_overrides
from pa_engine.core.types import Leg, Position
from pa_engine.exec.rules import ratchet_sl_scaled
from pa_engine.features.compute import compute_features
from pa_engine.llm.bundle import build_llm
from tests.engine.helpers import random_walk
from tests.engine.test_mt5_cancel import signal
from tests.engine.test_mt5_sync_safety import setup_broker


def test_llm_off_does_not_open_cache(monkeypatch):
    factory = Mock(side_effect=AssertionError("LLM disabled must not open SQLite"))
    monkeypatch.setattr("pa_engine.llm.bundle.LlmCache", factory)
    bundle = build_llm(Params(version="test"))
    assert bundle.cache is None
    factory.assert_not_called()


@pytest.mark.parametrize("side", [1, -1])
def test_live_ratchet_uses_latest_closed_features(tmp_path, side):
    b = setup_broker(tmp_path)
    b.p = with_overrides(b.p, {"exits.trail_gap_atr_scale":100})
    bars = random_walk(400)
    f = compute_features(bars, b.p.features, b.p.regime)
    sig = signal(side=side)
    pos = Position(id="p", signal=sig, side=side, fill_price=101.0, fill_idx=0,
                   fill_ts=0, sl=90 if side==1 else 112, init_sl=99 if side==1 else 103,
                   legs=[Leg(frac=1.0, tp=107)], tp1_done=True, best=106 if side==1 else 96)
    assert b._ratchet(pos) is None
    b.set_features(bars, f)
    assert b._ratchet(pos) == ratchet_sl_scaled(pos, b.p.exits, f, len(bars)-1)
