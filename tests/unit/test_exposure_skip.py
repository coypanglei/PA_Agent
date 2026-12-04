from pa_agent.mt5_bridge.exposure import PaExposureSnapshot, should_skip_headless_analysis


def test_should_skip_headless_position(monkeypatch):
    class _Cfg:
        enabled = True
        symbol = "XAUUSD"
        magic_number = 1
        terminal_path = ""

    monkeypatch.setattr(
        "pa_agent.mt5_bridge.exposure.snapshot_pa_exposure",
        lambda *a, **k: PaExposureSnapshot(
            True, positions=1, pending_orders=0, open_plans=1
        ),
    )
    assert should_skip_headless_analysis(_Cfg()).has_exposure is True


def test_should_not_skip_pending_only(monkeypatch):
    class _Cfg:
        enabled = True
        symbol = "XAUUSD"
        magic_number = 1
        terminal_path = ""

    monkeypatch.setattr(
        "pa_agent.mt5_bridge.exposure.snapshot_pa_exposure",
        lambda *a, **k: PaExposureSnapshot(
            True, positions=0, pending_orders=1, open_plans=0
        ),
    )
    assert should_skip_headless_analysis(_Cfg()).has_exposure is False


def test_should_not_skip_pending_with_plan_file(monkeypatch):
    """Limit order + plan json is not a filled position — keep analyzing."""
    class _Cfg:
        enabled = True
        symbol = "XAUUSD"
        magic_number = 1
        terminal_path = ""

    monkeypatch.setattr(
        "pa_agent.mt5_bridge.exposure.snapshot_pa_exposure",
        lambda *a, **k: PaExposureSnapshot(
            True, positions=0, pending_orders=1, open_plans=1
        ),
    )
    assert should_skip_headless_analysis(_Cfg()).has_exposure is False