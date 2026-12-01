import json
import hashlib
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import bondscope
from case_tools import CaseRun, read_table
from review_result import structured_result
from review_service import ReviewService
from inbox_server import Inbox
from test_case_tools import tool_response


class AdaptiveTestClient:
    """Deterministic tool selection for integration tests, not an LLM evaluator."""
    def __init__(self):
        self.chat = SimpleNamespace(completions=self)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def create(self, **kwargs):
        case = kwargs["tools"][0]["function"]["parameters"]["properties"]["case_id"]["enum"][0]
        observations = [json.loads(m["content"]) for m in kwargs["messages"] if m["role"] == "tool"]
        if not observations:
            return tool_response("list_materials", {"case_id": case})
        last = observations[-1]
        if "findings" in last:
            permitted = [f for f in last["findings"] if f["repairable"]]
            if permitted:
                f = permitted[0]
                return tool_response("repair_table", {"case_id": case, "finding_id": f["finding_id"], "rule": f["rule"]})
            final = SimpleNamespace(tool_calls=None, refusal=None,
                content=json.dumps({"summary": "Проверка завершена, нерешённые вопросы сохранены.", "result_steps": [last["step"]]}))
            return SimpleNamespace(choices=[SimpleNamespace(message=final, finish_reason="stop")])
        mapping = next(o["reconciliation"] for o in observations if "reconciliation" in o)
        return tool_response("inspect_table", {"case_id": case,
            "table_ids": [mapping["target"], mapping["source"]], "key": mapping["key"]})


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        shutil.copytree(ROOT / "cases", self.root / "cases")
        self.patcher = patch.object(bondscope, "ROOT", self.root)
        self.patcher.start()
        self.service = ReviewService(AdaptiveTestClient, "test-client")

    def tearDown(self):
        self.patcher.stop()
        self.temp.cleanup()

    def completed(self, case="volunteer_complex"):
        run_id = self.service.start(case, True)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            job = self.service.get(run_id)
            if job["state"] != "running":
                self.assertEqual(job["state"], "finished", job)
                return job
            time.sleep(.01)
        self.fail("Test worker did not finish")

    def test_complex_case_exact_repairs_and_distinct_recommendations(self):
        job = self.completed()
        outcome = job["result"]["outcome"]
        self.assertEqual(outcome["status"], "needs_input")
        self.assertFalse(outcome["publication_ready"])
        self.assertEqual((outcome["changed_cells"], outcome["unresolved_count"]), (3, 11))
        self.assertEqual({r["reason"] for r in outcome["recommendations"]}, {
            "missing_or_ambiguous_confirmation", "conflicting_existing_value", "ambiguous_source_key",
            "trim_blocked_by_policy_or_key_ambiguity", "blocked_by_key_normalization", "invalid_source_value", "incomplete_target_key", "duplicate_target_key"})
        draft = outcome["drafts"][0]
        expected = (ROOT / "evaluation/volunteer_complex/expected_assignments.csv").read_bytes()
        self.assertEqual((self.root / draft["path"]).read_bytes(), expected)
        self.assertEqual((self.root / "cases/volunteer_complex/assignments.csv").read_bytes(),
                         (ROOT / "cases/volunteer_complex/assignments.csv").read_bytes())
        conflict = next(r for r in outcome["recommendations"] if r["reason"] == "conflicting_existing_value")
        self.assertEqual((conflict["before"], conflict["source_value"]), ("1", "0"))
        self.assertTrue(conflict["source"]["line"])
        self.assertTrue({"discovering", "checking", "repairing", "finished"}.issubset({e["stage"] for e in job["events"]}))

    def test_baseline_has_its_own_scope(self):
        run = CaseRun("attendance_demo")
        result = run.run_baseline("train.csv", "validation.csv", "attended", "accuracy")
        run.trace.append({"tool": "run_baseline", "result": result})
        outcome = structured_result(run, "model_finished")
        self.assertEqual(outcome["scope"], "declared_baseline")
        self.assertEqual(outcome["status"], "checked")
        self.assertEqual(outcome["baseline"]["accuracy"], .75)
        self.assertFalse(outcome["publication_ready"])
        self.assertFalse(outcome["export_eligible"])

    def test_approval_required_and_rejection_revokes_download(self):
        job = self.completed()
        d = job["result"]["outcome"]["drafts"][0]
        args = (job["run_id"], d["draft_id"], d["sha256"])
        with self.assertRaises(ValueError):
            self.service.export(*args)
        self.service.decide(*args, "approved")
        name, raw = self.service.export(*args)
        self.assertEqual(name, "assignments-reviewed.csv")
        self.assertEqual(len(read_table(raw)["rows"]), 24)
        self.service.decide(*args, "rejected")
        with self.assertRaises(ValueError):
            self.service.export(*args)

    def test_wrong_hash_old_revision_and_tampered_draft_are_blocked(self):
        job = self.completed()
        d = job["result"]["outcome"]["drafts"][0]
        with self.assertRaises(ValueError):
            self.service.decide(job["run_id"], d["draft_id"], "0" * 64, "approved")
        old = job["result"]["drafts"][0]
        with self.assertRaises(ValueError):
            self.service.decide(job["run_id"], old["draft_id"], old["sha256"], "approved")
        self.service.decide(job["run_id"], d["draft_id"], d["sha256"], "approved")
        (self.root / d["path"]).write_text("wrong\n")
        with self.assertRaises(ValueError):
            self.service.export(job["run_id"], d["draft_id"], d["sha256"])

    def test_changed_source_invalidates_approval(self):
        job = self.completed()
        d = job["result"]["outcome"]["drafts"][0]
        self.service.decide(job["run_id"], d["draft_id"], d["sha256"], "approved")
        (self.root / "cases/volunteer_complex/brief.md").write_text("Changed scope\n")
        with self.assertRaises(ValueError):
            self.service.export(job["run_id"], d["draft_id"], d["sha256"])

    def test_partial_or_stale_inspection_never_enables_export(self):
        run = CaseRun("volunteer_shifts")
        inspected = run.inspect_table(["assignments.csv", "checkins.csv"], ["volunteer_id", "shift_id"])
        run.trace.append({"tool": "inspect_table", "result": inspected})
        f = next(f for f in inspected["findings"] if f["repairable"])
        run.repair_table(f["finding_id"], f["rule"])
        o = structured_result(run, "model_finished")
        self.assertEqual(o["status"], "partial")
        self.assertFalse(o["export_eligible"])
        self.assertIsNone(o["unresolved_count"])
        self.assertFalse(structured_result(run, "tool_limit")["export_eligible"])

    def test_worker_errors_and_exclusive_execution(self):
        release = threading.Event()
        class BlockingClient(AdaptiveTestClient):
            def create(self, **kwargs):
                release.wait(3)
                raise RuntimeError("private failure detail")
        service = ReviewService(BlockingClient, "test")
        run_id = service.start("volunteer_complex")
        with self.assertRaises(ValueError):
            service.start("bondscope")
        release.set()
        for _ in range(100):
            job = service.get(run_id)
            if job["state"] == "failed":
                break
            time.sleep(.01)
        self.assertEqual(job["error"], "RuntimeError")
        self.assertNotIn("private failure detail", json.dumps(job))

    def test_http_workflow_and_cross_origin_denial(self):
        class QuietInbox(Inbox):
            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), QuietInbox)
        server.symbols = {}
        server.reviews = self.service
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host = f"127.0.0.1:{server.server_port}"
        def request(method, path, body=None, origin=None):
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            headers = {"Content-Type": "application/json", "X-BondScope-Action": "review", "Origin": origin or "http://" + host}
            conn.request(method, path, json.dumps(body) if body is not None else None, headers)
            response = conn.getresponse()
            data = response.read()
            status = response.status
            conn.close()
            return status, data
        try:
            self.assertEqual(request("POST", "/api/runs/start", {"case_id": "volunteer_complex", "allow_repairs": True}, "https://untrusted.test")[0], 403)
            self.assertEqual(request("GET", "/api/material?case=volunteer_complex&name=assignments.csv")[0], 200)
            with patch.dict(os.environ, {"LLM_API_KEY": "test-not-a-secret"}):
                status, body = request("POST", "/api/runs/start", {"case_id": "volunteer_complex", "allow_repairs": True})
            self.assertEqual(status, 202)
            run_id = json.loads(body)["run_id"]
            for _ in range(100):
                status, body = request("GET", "/api/run?id=" + run_id)
                job = json.loads(body)
                if job["state"] != "running":
                    break
                time.sleep(.01)
            self.assertEqual(job["result"]["outcome"]["changed_cells"], 3)
            d = job["result"]["outcome"]["drafts"][0]
            url = f'/api/draft/download?run={run_id}&draft={d["draft_id"]}&sha256={d["sha256"]}'
            self.assertEqual(request("GET", url)[0], 400)
            args = {"run_id": run_id, "draft_id": d["draft_id"], "sha256": d["sha256"], "decision": "approved"}
            self.assertEqual(request("POST", "/api/draft/decision", args)[0], 200)
            status, data = request("GET", url)
            self.assertEqual(status, 200)
            self.assertEqual(data, (ROOT / "evaluation/volunteer_complex/expected_assignments.csv").read_bytes())
            source=self.root/'cases/volunteer_complex/brief.md'
            digest=hashlib.sha256(source.read_bytes()).hexdigest()
            citation_url='/api/material?case=volunteer_complex&name=brief.md&sha256='+digest
            self.assertEqual(request('GET',citation_url)[0],200)
            source.write_text(source.read_text()+'\nNew source version\n')
            self.assertEqual(request('GET',citation_url)[0],409)
            self.assertEqual(request('GET','/api/material?case=volunteer_complex&name=brief.md&sha256=invalid')[0],400)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
