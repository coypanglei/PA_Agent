"""Inventory only isolated PA research source, docs and verification receipts."""
import hashlib
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]

def build():
    paths=list((ROOT/"pa_engine/price_action").glob("*.py"))+list((ROOT/"pa_engine/price_action").glob("*.md"))
    paths+=list(HERE.glob("*.md"))+list(HERE.glob("*.py"))
    paths+=list((HERE/"episode_reviews").glob("E??.md"))
    paths+=[HERE/n for n in ("rule_traceability.json","video_transcripts_manifest.json","note_alignment.json","checks_latest.json","qualified_verification.json","setup_combinations_verification.json","screenshot_alignment.html")]
    paths+=list((HERE/"qualified_full").glob("*.json"))
    for folder in ("legacy_pa_pilot_2024q1_final2","legacy_pa_split_first2500","legacy_pa_split_second2500","legacy_pa_rule_split_early","legacy_pa_rule_split_late","legacy_pa_atr_round2","legacy_pa_full_history","legacy_rule_families_pilot5000_cash","legacy_rule_families_full_20261218","legacy_pa_rule_matrix_final2","legacy_pa_rules_midpoint_cap010","legacy_pa_rules_midpoint_cap020","legacy_pa_rule_midpoint_early","legacy_pa_rule_midpoint_late","legacy_pa_rule_matrix_final6_010","legacy_e19_second_entry_pilot_2024q1_fast","legacy_e19_strict_pilot_2024q1_current","legacy_e19_native_pilot_2024q1","legacy_e19_native_full_010","legacy_e19_strict_full_010","legacy_e19_native_early","legacy_e19_native_late","legacy_e19_native_cap020","legacy_e19_strict_early","legacy_e19_strict_late","legacy_e19_strict_cap020","pa_semantic_pilot_2024q1","pa_semantic_full_current","legacy_semantic_pilot_2024q1_v2","legacy_semantic_full_010","setup_combinations_full_010","setup_combinations_early_010","setup_combinations_late_010","setup_combinations_stress_020"):
        paths+=list((HERE/folder).glob("*"))
    for folder in ["pa_definition_trials_full_010","pa_definition_trials_early_010","pa_definition_trials_late_010","structural_range_full_010","structural_range_round2_full_frozen","structural_range_round2_early","structural_range_round2_late","structural_range_round2_stress","event_subtype_full","event_subtype_early","event_subtype_late","event_subtype_stress","episode_subtype_full","followed_candidates_full","followed_candidates_early","followed_candidates_late","followed_candidates_stress","candidate_filter_ablation_full","filter_leave_one_out_full","frozen_followed_full","frozen_followed_early","frozen_followed_late","frozen_followed_stress"]:
        paths+=list((HERE/folder).glob("*"))
    paths+=list(HERE.glob("*verification.json"))+[HERE/"frozen_followed_risk_attribution.json"]
    items=[]
    for path in sorted(set(paths)):
        if not path.is_file():raise ValueError("Missing deliverable "+str(path))
        payload=path.read_bytes()
        items.append(dict(path=path.relative_to(ROOT).as_posix(),bytes=len(payload),sha256=hashlib.sha256(payload).hexdigest()))
    result=dict(scope="Isolated research deliverables. Does not include secrets, application settings, raw market data or local videos.",objective_complete=False,live_deployment=False,git_commit_created=False,files=items)
    out=HERE/"delivery_manifest.json"
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print("Inventoried",len(items),"files",sum(x["bytes"] for x in items),"bytes")
    return result

if __name__=="__main__":build()
