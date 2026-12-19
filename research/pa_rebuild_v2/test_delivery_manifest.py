"""Read-only integrity check for the generated delivery inventory."""
import hashlib
import json
from pathlib import Path
import unittest

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]

class ManifestTests(unittest.TestCase):
    def test_inventory_hashes_and_explicit_noncompletion(self):
        manifest=json.loads((HERE/"delivery_manifest.json").read_text(encoding="utf-8"))
        self.assertFalse(manifest["objective_complete"])
        self.assertFalse(manifest["live_deployment"])
        paths=[r["path"] for r in manifest["files"]]
        self.assertEqual(len(paths),len(set(paths)))
        self.assertIn("research/pa_rebuild_v2/legacy_pa_pilot_2024q1_final2/segment_summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_pilot_2024q1_final2/pa_veto_ledger.jsonl", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rule_matrix_final2/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rule_matrix_final6_010/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rule_matrix_final6_010/legacy_v064_plus_range_midpoint_target_pa_rule_decision_ledger.jsonl", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rule_matrix_final6_010/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rule_matrix_final6_010/legacy_v064_plus_range_midpoint_target_pa_rule_decision_ledger.jsonl", paths)
        self.assertIn("research/pa_rebuild_v2/LEGACY_PA_RULE_FAMILIES.md", paths)
        self.assertIn("research/pa_rebuild_v2/PA_RULE_FAMILIES.md", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rule_matrix_final2/legacy_v064_plus_structure_target_pa_rule_decision_ledger.jsonl", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rule_matrix_final2/legacy_v064_plus_space_gate_pa_rule_decision_ledger.jsonl", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rule_matrix_final2/legacy_v064_plus_phase_risk_pa_rule_decision_ledger.jsonl", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rule_split_early/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rule_split_late/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/E19_NATIVE_LEGACY_TEST.md", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_e19_native_full_010/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_e19_native_full_010/legacy_v064_plus_e19_second_entry_native_pa_rule_decision_ledger.jsonl", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_e19_native_early/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_e19_native_late/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_e19_native_cap020/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_e19_strict_early/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_e19_strict_late/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_e19_strict_cap020/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_e19_strict_full_010/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_e19_second_entry_pilot_2024q1_fast/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_e19_strict_pilot_2024q1_current/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_e19_native_pilot_2024q1/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/PA_SEMANTIC_FIX_COMPARISON.md", paths)
        self.assertIn("research/pa_rebuild_v2/pa_semantic_full_current/results.json", paths)
        self.assertIn("research/pa_rebuild_v2/pa_semantic_pilot_2024q1/results.json", paths)
        self.assertIn("research/pa_rebuild_v2/LEGACY_SEMANTIC_ENGINE.md", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_semantic_full_010/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rules_midpoint_cap010/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rules_midpoint_cap020/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rule_midpoint_early/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rule_midpoint_late/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rule_midpoint_early/legacy_v064_plus_range_midpoint_target_pa_rule_decision_ledger.jsonl", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rule_midpoint_late/legacy_v064_plus_range_midpoint_target_pa_rule_decision_ledger.jsonl", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rules_midpoint_cap010/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rules_midpoint_cap020/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rule_matrix_final2/legacy_v064_plus_structure_target_pa_rule_decision_ledger.jsonl", paths)
        self.assertIn("research/pa_rebuild_v2/legacy_pa_rule_matrix_final2/legacy_v064_plus_space_gate_pa_rule_decision_ledger.jsonl", paths)
        self.assertIn("research/pa_rebuild_v2/SETUP_COMBINATIONS.md", paths)
        self.assertIn("research/pa_rebuild_v2/setup_combinations_full_010/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/setup_combinations_verification.json", paths)
        self.assertIn("research/pa_rebuild_v2/PA_DEFINITION_VALIDATION_SUMMARY.md", paths)
        self.assertIn("research/pa_rebuild_v2/frozen_followed_full/summary.json", paths)
        self.assertIn("research/pa_rebuild_v2/frozen_followed_risk_attribution.json", paths)
        for r in manifest["files"]:
            path=ROOT/r["path"]
            self.assertTrue(path.is_file(),r["path"])
            self.assertNotIn("settings.json",r["path"])
            self.assertEqual(path.stat().st_size,r["bytes"])
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),r["sha256"],r["path"])

if __name__=="__main__":unittest.main()
