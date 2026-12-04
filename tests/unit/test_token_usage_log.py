from pa_agent.records.token_usage_log import format_usage_summary


def test_format_usage_summary():
    line = format_usage_summary(
        {
            "prompt_tokens": 100,
            "cached_prompt_tokens": 40,
            "completion_tokens": 10,
            "total_tokens": 110,
        }
    )
    assert "prompt=100" in line
    assert "cached=40" in line
    assert "40.0%" in line
    assert "completion=10" in line
    assert "total=110" in line


def test_format_usage_summary_empty():
    assert "无数据" in format_usage_summary({})