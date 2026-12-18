from pa_agent.ai import prompt_assembler, prompt_contracts


def test_original_contract_exports() -> None:
    names = (
        "_KLINE_INDICATOR_NOTE",
        "_LANGUAGE_ZH_RULE",
        "_PA_TERMINOLOGY_ZH",
        "_STAGE2_API_TASK_RULE",
        "_OPENCLAW_AGENT_NO_TOOLS_RULE",
        "_THINKING_CONTENT_OUTPUT_RULE",
        "_STAGE1_TAIL_REMINDER",
        "_INCREMENTAL_OUTPUT_HARD_RULES",
        "_MARKET_FEATURES_AUTHORITY_NOTE",
        "_STAGE2_TAIL_REMINDER_CORE",
        "_STAGE2_TAIL_REMINDER_NEXT_CYCLE_RULE",
        "_STAGE2_TAIL_REMINDER_FOOTER",
        "_stage2_tail_reminder",
        "_STAGE2_TAIL_REMINDER",
        "_STAGE1_OUTPUT_REMINDER",
        "_STAGE2_OUTPUT_CONTRACT",
        "_RR_MIN_PLACEHOLDER",
        "_RR_MAX_TP1_PLACEHOLDER",
        "_fmt_rr",
        "render_stage2_output_contract",
        "_stage1_output_reminder_for_mode",
        "_NEXT_BAR_PREDICTION_INSTRUCTION",
        "_NEXT_BAR_DISABLED_NOTE",
        "_PREDICTIONS_BOTH_DISABLED_NOTE",
        "_build_stage2_prediction_blocks",
        "_build_next_cycle_prediction_instruction",
        "_NEXT_CYCLE_PREDICTION_INSTRUCTION",
    )
    for name in names:
        assert getattr(prompt_assembler, name) is getattr(prompt_contracts, name), name
