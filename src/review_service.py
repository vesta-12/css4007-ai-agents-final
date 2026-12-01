"""Local asynchronous reviews and human approval of exact verified CSV drafts."""
import copy
import threading
from pathlib import Path

import bondscope
from case_tools import CaseRun, fingerprint, read_table
from review_agent import DEFAULT_GOAL, run_agent
from document_review import review_documents


class ReviewService:
    def __init__(self, client_factory, model, document_reviewer=review_documents, document_model=None):
        self.client_factory = client_factory
        self.model = model
        self.document_reviewer = document_reviewer
        self.document_model = document_model or model
        self.lock = threading.RLock()
        self.jobs = {}

    def start(self, case_id, allow_repairs=False, mode="tables"):
        if mode not in ("tables", "documents") or (mode == "documents" and allow_repairs):
            raise ValueError("Invalid review mode or permission")
        if type(allow_repairs) is not bool:
            raise ValueError("Expected an explicit repair choice")
        with self.lock:
            if any(j["state"] == "running" for j in self.jobs.values()):
                raise ValueError("A review is already running")
            if len(self.jobs) >= 20:
                raise ValueError("Session capacity reached; restart server after saving results")
            run = CaseRun(case_id)
            self.jobs[run.run_id] = {"run": run, "mode": mode, "state": "running", "stage": "queued",
                                     "events": [], "result": None, "decisions": {}, "error": None}
            worker = threading.Thread(target=self.execute, args=(run, allow_repairs, mode), daemon=True)
            worker.start()
            return run.run_id

    def execute(self, run, allow_repairs, mode="tables"):
        def update(event):
            with self.lock:
                job = self.jobs[run.run_id]
                job["stage"] = event["stage"]
                job["events"].append(copy.deepcopy(event))
        try:
            with self.client_factory() as client:
                result = self.document_reviewer(client, self.document_model, run, update) if mode == "documents" else run_agent(client, self.model, run.case_id, DEFAULT_GOAL,
                                   max_steps=20, max_calls=24, allow_repairs=allow_repairs,
                                   case_run=run, on_event=update)
            with self.lock:
                self.jobs[run.run_id].update(state="finished", stage="finished", result=result)
        except Exception as exc:
            # Do not expose credentials, provider bodies or filesystem paths to the browser.
            with self.lock:
                self.jobs[run.run_id].update(state="failed", stage="failed", error=type(exc).__name__)

    def get(self, run_id):
        with self.lock:
            job = self.jobs.get(run_id)
            if not job:
                raise ValueError("Unknown review")
            return copy.deepcopy({"run_id": run_id, "case_id": job["run"].case_id,
                                  **{k: job[k] for k in ("state", "mode", "stage", "events", "result", "decisions", "error")}})

    def verified_bytes(self, job, draft_id, sha256):
        if job["state"] != "finished" or not job["result"]["outcome"]["export_eligible"]:
            raise ValueError("A completed review of the current draft is required")
        draft = next((d for d in job["result"]["outcome"]["drafts"] if d["draft_id"] == draft_id), None)
        if not draft or draft["sha256"] != sha256:
            raise ValueError("Draft version does not match")
        job["run"].check_sources()
        path = bondscope.ROOT / draft["path"]
        expected_dir = bondscope.ROOT / ".private" / "runs" / job["run"].run_id
        if path.parent != expected_dir or path.resolve() != path:
            raise ValueError("Invalid draft path")
        raw = path.read_bytes()
        if fingerprint(raw) != sha256 or read_table(raw)["rows"] != job["run"].table(draft["file"])["rows"]:
            raise ValueError("Draft content changed; review again")
        return draft, raw

    def decide(self, run_id, draft_id, sha256, decision):
        if decision not in ("approved", "rejected"):
            raise ValueError("Invalid decision")
        with self.lock:
            job = self.jobs.get(run_id)
            if not job:
                raise ValueError("Unknown review")
            self.verified_bytes(job, draft_id, sha256)
            job["decisions"][draft_id] = {"decision": decision, "sha256": sha256}
            return copy.deepcopy(job["decisions"][draft_id])

    def export(self, run_id, draft_id, sha256):
        with self.lock:
            job = self.jobs.get(run_id)
            if not job:
                raise ValueError("Unknown review")
            if job["decisions"].get(draft_id) != {"decision": "approved", "sha256": sha256}:
                raise ValueError("Approve this exact draft before downloading")
            draft, raw = self.verified_bytes(job, draft_id, sha256)
            name = Path(draft["file"]).stem + "-reviewed.csv"
            return name, raw
