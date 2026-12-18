"""Trade result classification stays independent of the MT5 runtime."""
import pytest

from pa_engine.exec.send_result import classify_trade_result, is_definitive_rejection


@pytest.mark.parametrize("retcode", [
    10004, 10006, 10007, 10013, 10014, 10015, 10016, 10017,
    10018, 10019, 10020, 10021, 10022, 10024, 10026, 10027, 10030,
    10032, 10033, 10034, 10035, 10038, 10040, 10042, 10043, 10044,
])
def test_explicit_rejections(retcode):
    assert classify_trade_result(retcode) == "rejected"
    assert is_definitive_rejection(retcode)


@pytest.mark.parametrize("retcode,expected", [
    (10008, "accepted"),
    (10009, "completed"),
    (None, "unknown"),
    (10011, "unknown"),
    (10012, "unknown"),
    (10028, "unknown"),
    (10031, "unknown"),
    (10023, "unknown"),
    (99999, "unknown"),
])
def test_other_results(retcode, expected):
    assert classify_trade_result(retcode) == expected
    assert not is_definitive_rejection(retcode)


@pytest.mark.parametrize("filling_mode,expected", [
    (0, "partial_terminal"),
    (1, "partial_terminal"),
    (2, "partial_pending"),
    (None, "partial_terminal"),
    (99, "partial_terminal"),
])
def test_partial_depends_on_filling_mode(filling_mode, expected):
    assert classify_trade_result(10010, filling_mode=filling_mode) == expected
    assert not is_definitive_rejection(10010)
