from types import SimpleNamespace

from pa_agent.mt5_bridge.sizing import lots_for_risk, normalize_volume


def test_lots_for_risk_scales_with_stop_distance() -> None:
    sym = SimpleNamespace(
        volume_step=0.01,
        volume_min=0.01,
        volume_max=100.0,
        trade_tick_size=0.01,
        trade_tick_value=1.0,
    )
    wide = lots_for_risk(symbol_info=sym, entry=2650.0, stop=2640.0, equity=10000.0, risk_percent=1.0)
    tight = lots_for_risk(symbol_info=sym, entry=2650.0, stop=2648.0, equity=10000.0, risk_percent=1.0)
    assert wide is not None and tight is not None
    assert tight > wide


def test_normalize_volume_respects_step() -> None:
    sym = SimpleNamespace(volume_step=0.01, volume_min=0.01, volume_max=10.0)
    assert normalize_volume(0.014, sym) == 0.01
