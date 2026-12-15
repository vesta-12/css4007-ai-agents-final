"""Local asynchronous reviews and human approval of exact verified CSV drafts."""
import copy
import csv
import threading
import json
import re
import time
from pathlib import Path

import bondscope
from case_tools import CaseRun, fingerprint, table_bytes
from review_agent import DEFAULT_GOAL, run_agent
from document_review import review_documents
from case_profiles import reconciliation_profile
from reconciliation_config import fixed_profile
from case_overview import build_overview


class ReviewService:
    def __init__(self, client_factory, model, document_reviewer=review_documents, document_model=None):
        self.client_factory = client_factory
        self.model = model
        self.document_reviewer = document_reviewer
        self.document_model = document_model or model
        self.lock = threading.RLock()
        self.jobs = {}
        self.flow_owner = None

    def archive_path(self, run_id):
        if not isinstance(run_id, str) or not re.fullmatch('[a-f0-9]{32}', run_id):
            raise ValueError('Invalid run ID')
        path = bondscope.ROOT / '.private/review_history' / (run_id + '.json')
        if path.resolve() != path or path.is_symlink():
            raise ValueError('Unsafe history path')
        return path

    def public_job(self, run_id, job):
        return {'run_id': run_id, 'case_id': job['run'].case_id,
                'reconciliation_version': job['run'].reconciliation_version, 'created_at': job.get('created_at', 0),
                'source_hashes': {name: fingerprint(raw) for name, raw in job['run'].raw.items()},
                'profile_hash': fingerprint(json.dumps(job['run'].profile, sort_keys=True, ensure_ascii=False).encode()),
                **{k: job[k] for k in ('state', 'mode', 'stage', 'events', 'result', 'decisions', 'error')},
                'history_saved': job.get('history_saved', False)}

    def persist(self, run_id, job=None):
        job = job if job is not None else self.jobs[run_id]
        try:
            path = self.archive_path(run_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix('.tmp')
            if temp.is_symlink(): raise ValueError('Unsafe history temporary file')
            data = self.public_job(run_id, job)
            data['history_saved'] = True
            serialized = json.dumps(data, ensure_ascii=False)
            if len(serialized.encode()) > 8_000_000: raise ValueError('History snapshot too large')
            temp.write_text(serialized)
            temp.replace(path)
            job['history_saved'] = True
        except (OSError, ValueError):
            job['history_saved'] = False

    def archived(self, run_id, mask_export=True):
        path = self.archive_path(run_id)
        if not path.is_file() or path.stat().st_size > 8_000_000:
            raise ValueError('Unknown review')
        record = json.loads(path.read_text())
        if not isinstance(record, dict) or record.get('run_id') != run_id or record.get('mode') not in ('documents', 'tables', 'spread'):
            raise ValueError('Invalid archived review')
        if (not isinstance(record.get('source_hashes'), dict) or
                record.get('state') not in ('finished', 'failed') or
                not isinstance(record.get('created_at'), (int, float)) or
                not isinstance(record.get('events'), list) or
                not isinstance(record.get('decisions'), dict)):
            raise ValueError('Invalid archived review fields')
        if (not isinstance(record.get('case_id'), str) or not isinstance(record.get('stage'), str) or
                (record.get('result') is not None and
                 (not isinstance(record['result'], dict) or not isinstance(record['result'].get('outcome'), dict)))):
            raise ValueError('Invalid archived result')
        record['archived'] = True
        # Merely reading history does not grant export rights.
        if mask_export and record.get('result'):
            record['result']['outcome']['export_eligible'] = False
        return record

    def restored_job(self, run_id):
        from archive_replay import restore
        try:
            return restore(self.archived(run_id, mask_export=False))
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, csv.Error) as exc:
            raise ValueError('Saved draft could not be revalidated') from exc

    def overview(self, case_id):
        snapshot = CaseRun(case_id)
        hashes = {n: fingerprint(raw) for n, raw in snapshot.raw.items()}
        with self.lock:
            records = {rid: copy.deepcopy(self.public_job(rid, job)) for rid, job in self.jobs.items() if job['run'].case_id == case_id}
            folder = bondscope.ROOT / '.private/review_history'
            if folder.is_dir() and folder.resolve() == folder:
                for path in sorted(folder.glob('*.json'), key=lambda p: p.stat().st_mtime, reverse=True)[:500]:
                    if path.stem in records or path.is_symlink(): continue
                    try:
                        record = self.archived(path.stem)
                        if record['case_id'] == case_id: records[path.stem] = record
                    except (OSError, ValueError, KeyError, TypeError):
                        continue
            profile_hash = fingerprint(json.dumps(snapshot.profile, sort_keys=True, ensure_ascii=False).encode())
            for record in records.values():
                record['sources_current'] = record.get('source_hashes') == hashes
                if record['mode'] == 'tables':
                    record['sources_current'] &= (record.get('profile_hash') == profile_hash and (snapshot.profile is not None or case_id == 'attendance_demo'))
            fixed = fixed_profile(bondscope.ROOT, case_id)
            caps = {'documents': True, 'tables': reconciliation_profile(case_id) is not None or case_id == 'attendance_demo',
                    'spread': fixed == 'bondscope',
                    'has_csv': any(n.lower().endswith('.csv') for n in snapshot.raw),
                    'can_configure': not fixed and case_id != 'attendance_demo' and sum(n.lower().endswith('.csv') for n in snapshot.raw) >= 2}
            overview = build_overview(case_id, list(records.values()), caps)
            from action_plans import plans_for_record
            overview['next_steps'] = []
            for review in overview['reviews']:
                if review['state'] != 'finished': continue
                record = records[review['run_id']]
                if record.get('archived'):
                    record = self.archived(review['run_id'], mask_export=False)
                plan = plans_for_record(record, snapshot)
                overview['next_steps'].extend(plan['items'])
            overview['next_steps'].sort(key=lambda p: (p['phase'], p['mode'], p['index']))
            return overview

    def validated_report(self, case_id, name):
        from case_report import assemble
        with self.lock:
            snapshot = CaseRun(case_id)
            overview = self.overview(case_id)
            records = []
            for review in overview['reviews']:
                rid = review['run_id']
                if not rid:
                    continue
                job = self.jobs.get(rid)
                record = self.public_job(rid, job) if job else self.archived(rid, mask_export=False)
                records.append(copy.deepcopy(dict(record, sources_current=review['state'] != 'stale')))
            report = assemble(snapshot, name, records, overview)
            return report

    def case_report(self, case_id, name):
        from case_report import render_html
        with self.lock:
            snapshot = CaseRun(case_id)
            raw = render_html(self.validated_report(case_id, name)).encode('utf-8')
            snapshot.check_sources()
            return 'otk-' + case_id + '-report.html', raw

    def record_spread(self, run, report, model):
        run.check_sources()
        outcome = dict(report, status={'confirmed': 'needs_input', 'incomplete': 'partial', 'no_issue': 'checked'}[report['status']],
                       report_status=report['status'], export_eligible=False)
        with self.lock:
            self.jobs[run.run_id] = {'run': run, 'created_at': time.time(), 'mode': 'spread', 'state': 'finished',
                'stage': 'finished', 'events': [], 'decisions': {}, 'error': None,
                'result': {'model': model, 'outcome': outcome, 'run_id': run.run_id, 'case_id': run.case_id}}
            self.persist(run.run_id)
        return run.run_id

    def check_owner(self, owner):
        if self.flow_owner and self.flow_owner != owner:
            raise ValueError("Идёт общая проверка. Дождитесь её завершения.")

    def configure(self, body, *, owner=None):
        from reconciliation_config import save
        with self.lock:
            self.check_owner(owner)
            if any(job['state'] == 'running' for job in self.jobs.values()):
                raise ValueError('Дождитесь завершения текущей проверки перед изменением правил.')
            return save(bondscope.ROOT, body)

    def start(self, case_id, allow_repairs=False, mode="tables", *, owner=None, retry_from=None):
        if mode not in ("tables", "documents") or (mode == "documents" and allow_repairs):
            raise ValueError("Invalid review mode or permission")
        if type(allow_repairs) is not bool:
            raise ValueError("Expected an explicit repair choice")
        with self.lock:
            self.check_owner(owner)
            if any(j["state"] == "running" for j in self.jobs.values()):
                raise ValueError("A review is already running")
            if len(self.jobs) >= 20:
                oldest = next((key for key, job in self.jobs.items() if job.get('history_saved')), None)
                if not oldest:
                    raise ValueError("Не удалось сохранить историю. Проверьте место на диске.")
                del self.jobs[oldest]
            run = CaseRun(case_id)
            if mode == "tables" and not run.profile and case_id != "attendance_demo":
                raise ValueError("Сначала настройте сопоставление таблиц; сохранённые правила могли устареть.")
            self.jobs[run.run_id] = {"run": run, "mode": mode, "state": "running", "stage": "queued",
                                     "events": [], "result": None, "decisions": {}, "error": None, "created_at": time.time()}
            worker = threading.Thread(target=self.execute, args=(run, allow_repairs, mode, retry_from), daemon=True)
            worker.start()
            return run.run_id

    def execute(self, run, allow_repairs, mode="tables", retry_from=None):
        def update(event):
            with self.lock:
                job = self.jobs[run.run_id]
                job["stage"] = event["stage"]
                job["events"].append(copy.deepcopy(event))
        try:
            with self.client_factory() as client:
                if mode == 'documents' and retry_from:
                    from document_quality import recheck_unresolved
                    result = recheck_unresolved(client, self.get(retry_from), run, update)
                else:
                    result = self.document_reviewer(client, self.document_model, run, update) if mode == "documents" else run_agent(client, self.model, run.case_id, DEFAULT_GOAL,
                                   max_steps=20, max_calls=24, allow_repairs=allow_repairs,
                                   case_run=run, on_event=update)
            with self.lock:
                self.jobs[run.run_id].update(state="finished", stage="finished", result=result)
                self.persist(run.run_id)
        except Exception as exc:
            # Do not expose credentials, provider bodies or filesystem paths to the browser.
            with self.lock:
                self.jobs[run.run_id].update(state="failed", stage="failed", error=type(exc).__name__)
                self.persist(run.run_id)

    def get(self, run_id):
        with self.lock:
            job = self.jobs.get(run_id)
            if not job:
                result = self.archived(run_id)
            else:
                result = copy.deepcopy(self.public_job(run_id, job))
            current = CaseRun(result['case_id'])
            result['sources_current'] = result.get('source_hashes') == {n:fingerprint(raw) for n,raw in current.raw.items()}
            if result['mode'] == 'tables':
                profile_hash = fingerprint(json.dumps(current.profile, sort_keys=True, ensure_ascii=False).encode())
                result['sources_current'] &= (result.get('profile_hash') == profile_hash and (current.profile is not None or current.case_id == 'attendance_demo'))
            if not job and result['mode'] == 'tables' and result['sources_current']:
                try:
                    restored = self.restored_job(run_id)
                    result = copy.deepcopy(self.public_job(run_id, restored))
                    result.update(archived=True, sources_current=True, revalidated=True)
                except ValueError:
                    result['revalidated'] = False
            if not result['sources_current'] and result.get('result'):
                result['result']['outcome']['export_eligible'] = False
            from action_plans import plans_for_record
            raw_record = self.public_job(run_id, job) if job else self.archived(run_id, mask_export=False)
            result['next_steps'] = plans_for_record(raw_record, current)
            return result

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
        if fingerprint(raw) != sha256 or raw != table_bytes(job["run"].table(draft["file"])):
            raise ValueError("Draft content changed; review again")
        return draft, raw

    def decide(self, run_id, draft_id, sha256, decision):
        if decision not in ("approved", "rejected"):
            raise ValueError("Invalid decision")
        with self.lock:
            job = self.jobs.get(run_id) or self.restored_job(run_id)
            self.verified_bytes(job, draft_id, sha256)
            job["decisions"][draft_id] = {"decision": decision, "sha256": sha256}
            self.persist(run_id, job)
            return copy.deepcopy(job["decisions"][draft_id])

    def export(self, run_id, draft_id, sha256):
        with self.lock:
            job = self.jobs.get(run_id) or self.restored_job(run_id)
            if job["decisions"].get(draft_id) != {"decision": "approved", "sha256": sha256}:
                raise ValueError("Approve this exact draft before downloading")
            draft, raw = self.verified_bytes(job, draft_id, sha256)
            name = Path(draft["file"]).stem + "-reviewed.csv"
            return name, raw
