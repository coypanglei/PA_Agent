from pa_agent.ai.deepseek_client import resolve_codebuddy_local_model, _effective_api_model
from pa_agent.config.settings import AIProviderSettings


def test_resolve_codebuddy_local_model():
    assert resolve_codebuddy_local_model("codebuddy/deepseek-v4.1-flash") == (
        "buddy/deepseek-v4.1-flash"
    )
    assert resolve_codebuddy_local_model("workbuddy/x") == "workbuddy/x"


def test_effective_api_model_local_gateway():
    s = AIProviderSettings(
        model="codebuddy/deepseek-v4.1-flash",
        base_url="http://127.0.0.1:8326/v1",
        api_key="k",
    )
    assert _effective_api_model(s) == "buddy/deepseek-v4.1-flash"