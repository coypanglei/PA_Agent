"""Run only offline isolated research tests, never repository pytest fixtures."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
TESTS=["pa_engine/price_action/selftest.py","pa_engine/price_action/selftest_structural.py","pa_engine/price_action/selftest_video_entries.py"]+["research/pa_rebuild_v2/"+name for name in ("test_price_action.py","test_source_extensions.py","test_validation.py","test_run_strategy.py","test_microgaps.py","test_management_hook.py","test_multiscale_context.py","test_managed_execution.py","test_reconstructed.py","test_round1_review.py","test_alignment_page.py","test_chart_cases.py","test_paired_diagnostics.py","test_opportunity.py","test_semantics_audit2.py","test_qualified.py","test_qualified_review.py","test_structural_fast.py","test_validate_qualified.py","test_rule_traceability.py","test_legacy_pa_overlay.py","test_legacy_semantic_overlay.py","test_setup_combinations.py","test_pa_definition_trials.py","test_structural_range_trials.py","test_event_subtype_trials.py","test_episode_subtype_trials.py","test_followed_candidate_trials.py","test_frozen_followed_trials.py","test_followed_candidate_trials.py","test_event_subtype_trials.py","test_episode_subtype_trials.py","test_structural_range_trials.py","test_pa_definition_trials.py","test_e19_legacy_adapter.py","test_e19_scan_wrapper.py","check_evidence.py")]

def main():
    results=[]
    for relative in TESTS:
        source=ROOT/relative
        result=subprocess.run([sys.executable,"-I","-B",str(source)],cwd=ROOT,capture_output=True,text=True,encoding="utf-8",errors="replace")
        record={"path":relative,"source_sha256":hashlib.sha256(source.read_bytes()).hexdigest(),"exit_code":result.returncode,"stdout":result.stdout,"stderr":result.stderr}
        results.append(record)
        print(("PASS " if result.returncode==0 else "FAIL ")+relative,flush=True)
    production={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/"pa_engine/price_action").glob("*.py")) if not p.name.startswith("selftest")}
    receipt={"interpreter":sys.executable,"isolated":True,"tests":results,"production_sha256":production,"passed":all(r["exit_code"]==0 for r in results),"scope":"Offline synthetic and evidence tests only, no profitability claim or actual video-label accuracy measurement"}
    (HERE/"checks_latest.json").write_text(json.dumps(receipt,indent=2,ensure_ascii=False),encoding="utf-8")
    return receipt["passed"]

if __name__=="__main__":raise SystemExit(0 if main() else 1)
