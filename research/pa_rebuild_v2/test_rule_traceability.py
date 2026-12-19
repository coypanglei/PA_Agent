"""Offline integrity checks for rule_traceability.json. Run with python -I."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(__file__).with_name("rule_traceability.json")
VALID_STATUS = {"exact_limited", "proxy", "observation_only", "unimplemented"}

class TraceabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(DATA.read_text(encoding="utf-8"))

    def test_exactly_33_unique_episodes(self):
        eps = self.data["episodes"]
        ids = [e["episode"] for e in eps]
        self.assertEqual(len(eps), 33)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), {f"E{i:02d}" for i in range(1, 34)})

    def test_reviews_and_raw_source_ranges(self):
        for e in self.data["episodes"]:
            with self.subTest(episode=e["episode"]):
                review = ROOT / e["review_file"]
                self.assertTrue(review.is_file(), str(review))
                self.assertGreaterEqual(len(e["primary_concepts"]), 1)
                self.assertLessEqual(len(e["primary_concepts"]), 3)
                for ref in e["source_references"]:
                    self.assertTrue((ROOT / ref["review"]).is_file())
                    transcript = ROOT / ref["transcript"]
                    self.assertTrue(transcript.is_file(), str(transcript))
                    bounds = ref["source_lines"]
                    if bounds is None:
                        self.assertTrue(ref.get("reason"))
                        self.assertIsNone(ref["sample_time_seconds"])
                        continue
                    self.assertEqual(len(bounds), 2)
                    self.assertGreaterEqual(bounds[0], 1)
                    raw_rows = [json.loads(line) for line in transcript.read_text(encoding="utf-8").splitlines()]
                    line_count = len(raw_rows)
                    for row in raw_rows:
                        self.assertIsNot(row.get("audio_verified"), True)
                    review_text = review.read_text(encoding="utf-8")
                    a, b = bounds
                    pattern = rf"(?:#L{a}-L{b}|L{a}–{b}|(?:原始行|行)\s*{a}–{b})"
                    self.assertRegex(review_text, pattern)
                    self.assertLessEqual(bounds[0], bounds[1])
                    self.assertLessEqual(bounds[1], line_count)
                    self.assertEqual(ref["sample_time_seconds"], [bounds[0]-1, bounds[1]-1])
                    for pos in (bounds[0]-1, bounds[1]-1):
                        row = raw_rows[pos]
                        actual = row.get("sample_time", row.get("time"))
                        if isinstance(actual, (int, float)):
                            self.assertEqual(actual, pos)

    def test_implementation_files_and_tests_exist(self):
        for e in self.data["episodes"]:
            self.assertTrue((ROOT / e["review_file"]).is_file())
            for item in e["implementations"]:
                self.assertIn(item["status"], VALID_STATUS)
                for rel in item["production_files"] + item["tests"]:
                    path = ROOT / rel
                    self.assertTrue(path.is_file(), f"{e['episode']}: {rel}")
                if item["status"] == "unimplemented":
                    self.assertEqual(item["production_files"], [])
                    self.assertTrue(item["note"])

    def test_uncertainty_flags_never_claim_audio_or_ohlc_verified(self):
        self.assertTrue(self.data["evidence_basis"]["limitations"])
        for e in self.data["episodes"]:
            u = e["uncertainty"]
            self.assertIs(u["audio_verified"], False)
            self.assertIs(u["precise_chart_ohlc"], False)
            self.assertIs(u["author_probability_non_empirical"], True)

if __name__ == "__main__":
    unittest.main(verbosity=2)
