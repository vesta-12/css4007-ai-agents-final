import copy
import json
import re
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import bondscope
from case_tools import CaseRun
from document_review import collect_sources, validate_report, review_documents, constraint_findings, output_format, validate_audit, stage_format, primary_sources
from review_service import ReviewService
from inbox_server import material_preview


class DocumentReviewTests(unittest.TestCase):
    def test_citation_schema_allows_only_actual_single_line_ids(self):
        passages = {"brief.md:1": {"file": "brief.md", "line": 1, "quote": "one"},
                    "brief.md:3": {"file": "brief.md", "line": 3, "quote": "three"},
                    "a+b.md:2": {"file": "a+b.md", "line": 2, "quote": "two"}}
        schema = output_format(passages, ["brief.md", "a+b.md"])["json_schema"]["schema"]
        citations = schema["properties"]["checks"]["items"]["properties"]["evidence"]
        pattern = citations["items"]["pattern"]
        for ref in passages:
            self.assertIsNotNone(re.fullmatch(pattern, ref))
        for ref in ("brief.md:1-3", "brief.md:1,3", "brief.md:2", "brief.md:999", "briefXmd:1", "ab.md:2"):
            self.assertIsNone(re.fullmatch(pattern, ref), ref)
        self.assertEqual(citations["minItems"], 1)
        self.assertEqual(citations["maxItems"], 20)
        self.assertEqual(schema["properties"]["unique_constraints"]["maxItems"], 0)

    def test_large_citation_schema_does_not_use_oversized_enums(self):
        passages = {f"brief.md:{i}": {"file": "brief.md", "line": i, "quote": "fixture"} for i in range(1, 2001)}
        schema = output_format(passages, ["brief.md"])["json_schema"]["schema"]
        ref = schema["properties"]["checks"]["items"]["properties"]["evidence"]["items"]
        self.assertNotIn("enum", ref)
        self.assertIsNotNone(re.fullmatch(ref["pattern"], "brief.md:2000"))
        self.assertIsNone(re.fullmatch(ref["pattern"], "brief.md:2001"))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        shutil.copytree(ROOT / "cases", self.root / "cases")
        self.patcher = patch.object(bondscope, "ROOT", self.root)
        self.patcher.start()
        self.run = CaseRun("shift_planner")
        self.passages, self.coverage = collect_sources(self.run)
        self.documents = [n for n in self.run.raw if n.endswith(".md")]
        self.check = {"category": "requirement", "requirement": "Формат сдачи", "status": "contradiction",
                      "analysis": "Бриф разрешает CSV, критерии требуют дашборд.",
                      "evidence": [self.ref("brief.md", "Сдать только"), self.ref("rubric.md", "интерактивный")],
                      "missing_materials": [], "action": "Согласовать единый формат.",
                      "question": "Обязателен ли дашборд?", "proposed_wording": "", "target_file": None}

    def tearDown(self):
        self.patcher.stop()
        self.temp.cleanup()

    def ref(self, file, text):
        return next(k for k, v in self.passages.items() if v["file"] == file and text in v["quote"])

    def validate(self, check):
        return validate_report(json.dumps({"checks": [check], "unique_constraints": []}), self.passages, self.run.raw, self.documents)

    def response(self, check):
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(
            refusal=None, content=json.dumps({"checks": [] if check["status"] == "supported" else [check],
                "supported_controls": [check] if check["status"] == "supported" else [], "unique_constraints": []})))])

    def model_response(self, check):
        def create(**kwargs):
            if kwargs["response_format"]["json_schema"]["name"] != "review_adjudication":
                return self.response(check)
            candidates = json.loads(kwargs["messages"][-2]["content"])["candidates"]
            decisions = [{"candidate_id": c["candidate_id"], "decision": "keep" if i == 0 else "duplicate",
                          "reason": "Подтверждено источниками." if i == 0 else "Повтор того же замечания.",
                          "evidence": [check["evidence"][0]], "duplicate_of": None if i == 0 else candidates[0]["candidate_id"]}
                         for i, c in enumerate(candidates)]
            return SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(
                refusal=None, content=json.dumps({"decisions": decisions})))])
        return create

    def test_quotes_reconstructed_from_actual_sources(self):
        item = self.validate(self.check)[0]
        self.assertEqual(item["evidence"][0], self.passages[self.check["evidence"][0]])
        self.assertTrue(item["references_validated"])
        self.assertEqual(item["assessment"], "model_review")
        self.assertFalse(item["applied"])

    def test_invented_reference_or_one_sided_contradiction_rejected(self):
        for refs in (["brief.md:999"], self.check["evidence"][:1], []):
            with self.subTest(refs=refs), self.assertRaises(ValueError):
                self.validate({**self.check, "evidence": refs})

    def test_existing_file_cannot_be_reported_missing(self):
        for missing in (["assignments.csv"], ["../secret.csv"]):
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                self.validate({**self.check, "status": "missing_input", "missing_materials": missing})
        self.validate({**self.check, "status": "missing_input", "missing_materials": ["availability.csv"]})

    def test_proposed_edit_requires_cited_document(self):
        withheld = self.validate({**self.check, "proposed_wording": "Новая формулировка", "target_file": "data_dictionary.md"})[0]
        self.assertEqual(withheld["proposed_wording"], "")
        self.assertTrue(withheld["proposal_warning"])
        item = self.validate({**self.check, "proposed_wording": "Новая формулировка", "target_file": "brief.md"})[0]
        self.assertFalse(item["applied"])

    def test_supported_control_has_no_edit_or_missing_material(self):
        item = {**self.check, "status": "supported", "action": "", "question": ""}
        self.validate(item)
        with self.assertRaises(ValueError):
            self.validate({**item, "missing_materials": ["invented.csv"]})

    def test_runtime_recovery_and_source_integrity(self):
        client = Mock()
        create = self.model_response(self.check)
        calls = []
        def with_invalid_first(**kwargs):
            calls.append(kwargs)
            return self.response({**self.check, "evidence": ["fake:1"]}) if len(calls) == 1 else create(**kwargs)
        client.chat.completions.create.side_effect = with_invalid_first
        result = review_documents(client, "mock", self.run)
        self.assertEqual(result["model_calls"], 5)
        self.assertEqual(result["outcome"]["status"], "needs_input")
        self.assertFalse(result["outcome"]["export_eligible"])
        for name, raw in self.run.raw.items():
            self.assertEqual((self.run.folder / name).read_bytes(), raw)

    def test_audit_cannot_silently_drop_candidates_or_merge_into_dismissal(self):
        evidence = [self.passages[r] for r in self.check["evidence"]]
        candidates = [dict(self.check, candidate_id=f"C00{i}", review_stage="examples", evidence=evidence) for i in (1, 2)]
        decisions = [{"candidate_id": "C001", "decision": "keep", "reason": "Подтверждено.",
                      "evidence": self.check["evidence"], "duplicate_of": None},
                     {"candidate_id": "C002", "decision": "duplicate", "reason": "Повтор.",
                      "evidence": self.check["evidence"], "duplicate_of": "C001"}]
        kept, trace = validate_audit(json.dumps({"decisions": decisions}), self.passages, candidates)
        self.assertEqual(len(kept), 1)
        self.assertEqual(len(trace), 2)
        for broken in (decisions[:1], [decisions[0], decisions[0]],
                       [dict(decisions[0], decision="dismiss"), decisions[1]],
                       [dict(decisions[0], evidence=["absent.md:1"]), decisions[1]]):
            with self.assertRaises(ValueError):
                validate_audit(json.dumps({"decisions": broken}), self.passages, candidates)

    def test_empty_reviews_are_partial_not_readiness_approval(self):
        client = Mock()
        client.chat.completions.create.return_value = SimpleNamespace(choices=[SimpleNamespace(
            finish_reason="stop", message=SimpleNamespace(refusal=None, content=json.dumps({"checks": [], "supported_controls": [], "unique_constraints": []})))])
        result = review_documents(client, "mock", self.run)
        self.assertEqual(result["model_calls"], 3)
        self.assertEqual(result["outcome"]["status"], "partial")
        self.assertFalse(result["outcome"]["publication_ready"])

    def test_stages_are_independent_and_audit_retains_full_trace(self):
        client = Mock()
        client.chat.completions.create.side_effect = self.model_response(self.check)
        result = review_documents(client, "mock", self.run)
        self.assertEqual(result["model_calls"], 4)
        self.assertEqual(len(result["outcome"]["review_stages"]), 3)
        self.assertEqual(len(result["outcome"]["candidate_checks"]), 3)
        self.assertEqual(len(result["outcome"]["audit_decisions"]), 3)
        self.assertEqual(len(result["outcome"]["document_checks"]), 1)
        calls = client.chat.completions.create.call_args_list
        self.assertEqual(len({call.kwargs["messages"][-1]["content"] for call in calls[:3]}), 3)
        for call in calls[:3]:
            self.assertFalse(any(m["role"] == "assistant" for m in call.kwargs["messages"]))

    def test_focused_sources_do_not_remove_external_policy_from_consistency_review(self):
        (self.run.folder / "external_policy.md").write_text("Дополнительные ограничения организатора.\n")
        run = CaseRun("shift_planner")
        passages, _ = collect_sources(run)
        self.assertNotIn("external_policy.md:1", primary_sources(passages))
        client = Mock()
        client.chat.completions.create.side_effect = self.model_response(self.check)
        result = review_documents(client, "mock", run)
        inputs = [json.loads(c.kwargs["messages"][1]["content"])["passages"] for c in client.chat.completions.create.call_args_list[:3]]
        self.assertNotIn("external_policy.md:1", inputs[0])
        self.assertIn("external_policy.md:1", inputs[2])
        self.assertEqual(result["outcome"]["coverage"]["external_policy.md"], "read")

    def test_stage_schema_separates_issues_from_limited_supported_controls(self):
        schema = stage_format(self.passages, self.documents)["json_schema"]["schema"]
        self.assertNotIn("supported", schema["properties"]["checks"]["items"]["properties"]["status"]["enum"])
        self.assertEqual(schema["properties"]["supported_controls"]["maxItems"], 2)
        self.assertEqual(schema["properties"]["supported_controls"]["items"]["properties"]["status"]["enum"], ["supported"])

    def test_context_limit_marks_partial_not_clean(self):
        client = Mock()
        client.chat.completions.create.side_effect = self.model_response({**self.check, "status": "supported", "action": ""})
        # Truncation is explicit even when the model returns a reassuring check.
        with patch("document_review.MAX_LINES", 9):
            result = review_documents(client, "mock", self.run)
        self.assertEqual(result["outcome"]["status"], "partial")
        self.assertIn("truncated", result["outcome"]["coverage"].values())

    def test_model_refusal_and_source_change_are_not_success(self):
        client = Mock()
        response = self.response(self.check)
        response.choices[0].finish_reason = "length"
        client.chat.completions.create.return_value = response
        with self.assertRaises(ValueError):
            review_documents(client, "mock", self.run)
        (self.run.folder / "brief.md").write_text("changed")
        with self.assertRaises(ValueError):
            collect_sources(self.run)

    def test_declared_uniqueness_checked_by_runtime(self):
        raw = json.dumps({"unique_constraints": [{"file": "checkins.csv", "columns": ["volunteer_id", "shift_id"],
            "evidence": [self.ref("data_dictionary.md", "ровно одна")]}]})
        issues = constraint_findings(raw, self.run, self.passages)
        self.assertEqual(len(issues), 1)
        mixed = json.loads(raw)
        mixed["unique_constraints"][0]["evidence"].append("checkins.csv:1")
        self.assertEqual(len(constraint_findings(json.dumps(mixed), self.run, self.passages)), 1)
        self.assertEqual(issues[0]["duplicate_key_count"], 1)
        self.assertEqual(issues[0]["assessment"], "model_constraint_runtime_check")
        self.assertTrue({("checkins.csv", 3), ("checkins.csv", 4)}.issubset({(e["file"], e["line"]) for e in issues[0]["evidence"]}))
        clean = CaseRun("shift_planner_control")
        passages, _ = collect_sources(clean)
        self.assertEqual(constraint_findings(raw, clean, passages), [])

    def test_invalid_constraint_columns_or_authority_rejected(self):
        for declaration in ({"file": "checkins.csv", "columns": ["invented"], "evidence": ["data_dictionary.md:5"]},
                            {"file": "checkins.csv", "columns": ["volunteer_id"], "evidence": ["checkins.csv:1"]}):
            with self.assertRaises(ValueError):
                constraint_findings(json.dumps({"unique_constraints": [declaration]}), self.run, self.passages)

    def test_csv_preview_preserves_exact_row_citations(self):
        preview = material_preview("checkins.csv", "shift_planner")
        row = next(r for r in preview["evidence"] if r["line"] == 4)
        self.assertEqual(row, self.passages["checkins.csv:4"])
        self.assertEqual(preview["table"][3]["line"], 4)

    def test_document_service_finishes_without_export(self):
        client = Mock()
        client.__enter__ = Mock(return_value=client)
        client.__exit__ = Mock(return_value=False)
        client.chat.completions.create.side_effect = self.model_response(self.check)
        service = ReviewService(lambda: client, "mock")
        run_id = service.start("shift_planner", False, "documents")
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            job = service.get(run_id)
            if job["state"] != "running":
                break
            time.sleep(.01)
        self.assertEqual(job["state"], "finished", job)
        self.assertEqual(job["mode"], "documents")
        self.assertEqual(job["result"]["outcome"]["scope"], "cross_document_review")
        self.assertFalse(job["result"]["outcome"]["export_eligible"])
        self.assertEqual(job["result"]["drafts"], [])

    def test_document_mode_cannot_grant_repair_permission(self):
        service = ReviewService(Mock(), "mock")
        with self.assertRaises(ValueError):
            service.start("shift_planner", True, "documents")


if __name__ == "__main__":
    unittest.main()
