"""Regression checks on archived synthetic model outputs; no API calls."""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from check_documents import evaluate, diagnostics

FIXTURES = ROOT / "evaluation/week14/model-switch/20261201T115900279398Z"


class DocumentEvaluationTests(unittest.TestCase):
    def result(self, control=False):
        name = "shift_planner_control" if control else "shift_planner"
        return json.loads((FIXTURES / (name + ".json")).read_text())

    def test_clean_case_needs_coverage_not_an_arbitrary_paragraph_count(self):
        result = self.result(True)
        self.assertLess(len(result["outcome"]["document_checks"]), 4)
        self.assertTrue(all(evaluate(result, control=True).values()))
        result["outcome"]["coverage"]["skills.csv"] = "truncated"
        self.assertFalse(evaluate(result, control=True)["complete_source_coverage"])

    def test_all_four_expected_defects_are_still_required(self):
        result = self.result()
        self.assertTrue(all(evaluate(result).values()))
        result["outcome"]["document_checks"] = [c for c in result["outcome"]["document_checks"] if c["status"] != "ambiguous"]
        self.assertFalse(evaluate(result)["undefined_objective"])

    def test_unexpected_or_optional_scope_accusations_fail(self):
        result = self.result()
        extra = copy.deepcopy(result["outcome"]["document_checks"][0])
        extra.update(status="missing_input", missing_materials=["forecast_training.csv"],
                     evidence=[{"file": "brief.md", "line": 13, "quote": "synthetic optional scope"}])
        result["outcome"]["document_checks"].append(extra)
        self.assertFalse(evaluate(result)["no_unexpected_issues"])

    def test_missing_explicit_optional_comment_is_only_a_diagnostic(self):
        result = self.result()
        self.assertFalse(diagnostics(result)["optional_scope_explicit"])
        self.assertTrue(all(evaluate(result).values()))
