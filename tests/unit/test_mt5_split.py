from types import SimpleNamespace

from pa_agent.mt5_bridge.sizing import split_volume_two_legs


def test_split_volume_two_legs_respects_min() -> None:
    sym = SimpleNamespace(volume_step=0.01, volume_min=0.01, volume_max=100.0)
    split = split_volume_two_legs(0.02, 0.5, sym)
    assert split == (0.01, 0.01)


def test_split_volume_fails_when_total_too_small() -> None:
    sym = SimpleNamespace(volume_step=0.01, volume_min=0.01, volume_max=100.0)
    assert split_volume_two_legs(0.01, 0.5, sym) is None
