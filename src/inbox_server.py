"""Run locally with python3 src/inbox_server.py."""
import argparse
import csv
import json
import hashlib
import re
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit, quote

from dotenv import load_dotenv
from openai import OpenAI, APIError

from model_config import get_model, completion_options, task_model
from document_quality import review_documents_quality
import bondscope
import evidence
from review_service import ReviewService
from case_tools import CaseRun
from case_ingest import import_case, case_metadata, MAX_TOTAL, unpack_materials
from case_profiles import reconciliation_profile
from reconciliation_config import settings as reconciliation_settings, preview as reconciliation_preview

ASSETS = {"/desk.js": ("desk.js", "text/javascript"), "/desk.css": ("desk.css", "text/css"),
          "/": ("desk.html", "text/html"), "/run-progress.js": ("run-progress.js", "text/javascript"), "/mapping.js": ("mapping.js", "text/javascript"), "/workspace.js": ("workspace.js", "text/javascript"), "/mark.svg": ("mark.svg", "image/svg+xml"), "/workspace": ("desk.html", "text/html"), "/advanced.js": ("advanced.js", "text/javascript"), "/advanced.css": ("advanced.css", "text/css"), "/inbox.css": ("inbox.css", "text/css"),
          "/inbox.js": ("inbox.js", "text/javascript")}
REVIEW_LOCK = threading.Lock()
CASE_NAMES = {"femtech_buildathon": "WWAI · FemTech Buildathon", "decentrathon_support": "Decentrathon · Support Copilot", "shift_planner_control": "ShiftPlanner · согласованный вариант", "shift_planner": "ShiftPlanner · условия и данные", "bondscope": "BondScope", "volunteer_shifts": "Волонтёрские смены",
              "volunteer_complex": "Волонтёрские смены · сложный кейс", "attendance_demo": "Прогноз посещаемости"}


def create_service():
    return ReviewService(lambda: OpenAI(api_key=os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY"),
                                        timeout=180, max_retries=0),
                         task_model('tables'), document_reviewer=review_documents_quality, document_model=task_model('analysis'))


def material_preview(name, case_id=bondscope.CASE):
    if not name.lower().endswith(".csv"):
        return evidence.find_evidence(case_id, name, "")

    result = {"file": name, "status": "unavailable", "evidence": []}
    if name not in {item["file"] for item in bondscope.list_materials(case_id)}:
        return result
    path = bondscope.ROOT / "cases" / case_id / name
    with path.open(encoding="utf-8-sig", newline="") as handle:
        if os.fstat(handle.fileno()).st_size > 512_000:
            return dict(result, status="size_limit")
        header_line = handle.readline().rstrip("\r\n")
        handle.seek(0)
        reader = csv.reader(handle, strict=True)
        records = []
        start_line = 1
        for cells in reader:
            records.append({"line": start_line, "cells": cells})
            start_line = reader.line_num + 1
        handle.seek(0)
        source_lines = handle.read().splitlines()
    result["evidence"] = [{"file": name, "line": number, "quote": quote}
                          for number, quote in enumerate(source_lines, 1) if quote.strip()]
    return dict(result, status="found" if records else "no_match", table=records)


def local_symbols():
    if sys.platform != "darwin":
        return {}
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-l", "JavaScript", str(bondscope.ROOT / "frontend" / "macos-symbols.js")],
            capture_output=True, text=True, check=True, timeout=4,
        )
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}


class Inbox(BaseHTTPRequestHandler):
    def send_body(self, code, body, mime):
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def json(self, code, data):
        self.send_body(code, json.dumps(data, ensure_ascii=False).encode(), "application/json")

    def allowed_hosts(self):
        return {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}

    def do_GET(self):
        if self.headers.get("Host") not in self.allowed_hosts():
            return self.json(403, {"error": "Недопустимый адрес запроса."})
        url = urlsplit(self.path)
        if url.path in ASSETS:
            name, mime = ASSETS[url.path]
            return self.send_body(200, (bondscope.ROOT / "frontend" / name).read_bytes(), mime)
        try:
            if url.path == "/api/symbols":
                return self.json(200, self.server.symbols)
            params = parse_qs(url.query)
            case_id = params.get("case", [bondscope.CASE])[0]
            if url.path == "/api/flow":
                return self.json(200, self.server.flows.status(case_id))
            if url.path == "/api/desk":
                from case_package import offer
                with self.server.reviews.lock:
                    overview = self.server.reviews.overview(case_id)
                    run = CaseRun(case_id)
                    package = offer(self.server.reviews, run, overview)
                    return self.json(200, dict(overview=overview, package=package,
                                               flow=self.server.flows.status(case_id)))
            if url.path == "/api/cases":
                cases = []
                for folder in sorted((bondscope.ROOT / "cases").iterdir()):
                    if not folder.is_dir() or folder.is_symlink():
                        continue
                    try:
                        bondscope.list_materials(folder.name)
                    except ValueError:
                        continue
                    meta = case_metadata(bondscope.ROOT, folder.name)
                    cases.append({"id": folder.name, "added": folder.stat().st_mtime,
                                  "copy": meta.get('revision', {}).get('version', '')[:8].upper(),
                                  "name": meta.get('name', CASE_NAMES.get(folder.name, folder.name))})
                return self.json(200, {"cases": cases})
            if url.path == "/api/reconciliation":
                return self.json(200, reconciliation_settings(bondscope.ROOT, case_id))
            if url.path == "/api/case":
                from case_versions import revisions
                children = sorted(({'id': m['id'], 'name': m['name']} for m in revisions(bondscope.ROOT, case_id)), key=lambda m: m['name'])
                return self.json(200, {"revision": case_metadata(bondscope.ROOT, case_id).get('revision'), "copies": children, "id": case_id, "name": case_metadata(bondscope.ROOT, case_id).get('name', CASE_NAMES.get(case_id, case_id)), "question": evidence.QUESTION,
                    "model": task_model('analysis'), "models": {"documents": task_model('analysis'), "tables": task_model('tables'), "verification": task_model('verification')},
                    "capabilities": {"documents": True, "tables": reconciliation_profile(case_id) is not None or case_id == "attendance_demo"},
                    "materials": bondscope.list_materials(case_id)})
            if url.path in ('/api/report/download', '/api/report/view'):
                name = case_metadata(bondscope.ROOT, case_id).get('name', CASE_NAMES.get(case_id, case_id))
                filename, raw = self.server.reviews.case_report(case_id, name)
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                disposition = 'inline' if url.path.endswith('/view') else 'attachment'
                self.send_header('Content-Disposition', disposition + "; filename=\"otk-report.html\"; filename*=UTF-8''" + quote(filename, safe=''))
                self.send_header('Content-Length', str(len(raw)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.end_headers()
                return self.wfile.write(raw)
            if url.path == '/api/overview':
                return self.json(200, self.server.reviews.overview(case_id))
            if url.path == "/api/material":
                name = params.get("name", [""])[0]
                expected = params.get('sha256', [''])[0]
                snapshot = None
                if expected:
                    if not re.fullmatch('[0-9a-f]{64}', expected):
                        return self.json(400, {'error': 'Некорректная версия источника.'})
                    snapshot = CaseRun(case_id)
                    if name not in snapshot.raw or hashlib.sha256(snapshot.raw[name]).hexdigest() != expected:
                        return self.json(409, {'error': 'Источник изменился после проверки. Запустите проверку заново.'})
                data = material_preview(name, case_id)
                if snapshot:
                    snapshot.check_sources()
                return self.json(200 if data["status"] in {"found", "no_match"} else 404, data)
            if url.path == "/api/run":
                return self.json(200, self.server.reviews.get(params.get("id", [""])[0]))
            if url.path == "/api/draft/download":
                name, raw = self.server.reviews.export(params.get("run", [""])[0],
                    params.get("draft", [""])[0], params.get("sha256", [""])[0])
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", "attachment; filename=\"reviewed.csv\"; filename*=UTF-8''" + quote(name, safe=''))
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                return self.wfile.write(raw)
        except csv.Error:
            return self.json(422, {"error": "Не удалось разобрать структуру CSV."})
        except (ValueError, OSError):
            return self.json(400, {"error": "Материал недоступен."})
        self.json(404, {"error": "Не найдено."})

    def do_POST(self):
        if self.path not in ("/api/flow/start", "/api/flow/resume", "/api/package", "/api/recheck", "/api/unpack", "/api/review", "/api/runs/start", "/api/draft/decision", '/api/cases/import', '/api/reconciliation/preview', '/api/reconciliation/save'):
            return self.json(404, {"error": "Не найдено."})
        host = self.headers.get("Host")
        if (host not in self.allowed_hosts() or self.headers.get("Origin") != f"http://{host}"
                or self.headers.get("X-BondScope-Action") != "review"):
            return self.json(403, {"error": "Запускайте проверку из локального интерфейса."})
        if self.path != "/api/review":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                limit = MAX_TOTAL * 4 // 3 + 200000 if self.path in ('/api/cases/import','/api/unpack') else 20000 if self.path.startswith('/api/reconciliation/') else 4096
                if not 0 < length <= limit or self.headers.get("Content-Type") != "application/json":
                    raise ValueError("Expected a small JSON request")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("Expected JSON object")
                if self.path == '/api/unpack':
                    return self.json(200, unpack_materials(body))
                if self.path in ('/api/flow/start', '/api/flow/resume'):
                    if not (os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")):
                        return self.json(503, {"error": "Добавьте LLM_API_KEY в .env и перезапустите сервер."})
                    if self.path.endswith('start'):
                        return self.json(202, self.server.flows.start(**body))
                    return self.json(202, self.server.flows.resume(**body))
                if self.path in ('/api/package', '/api/recheck'):
                    from case_package import package
                    case_id = body.get('case_id')
                    bondscope.list_materials(case_id)
                    name = case_metadata(bondscope.ROOT, case_id).get('name', CASE_NAMES.get(case_id, case_id))
                    if self.path == '/api/recheck':
                        from case_versions import recheck
                        if not (os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")):
                            return self.json(503, {"error": "Для перепроверки нужен ключ модели в .env."})
                        return self.json(202, recheck(self.server.flows, name=name, **body))
                    data = package(self.server.reviews, name=name, **body)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Disposition", 'attachment; filename="OTK.zip"')
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    return self.wfile.write(data)
                if self.path == '/api/reconciliation/preview':
                    return self.json(200, reconciliation_preview(bondscope.ROOT, body))
                if self.path == '/api/reconciliation/save':
                    return self.json(200, self.server.reviews.configure(body))
                if self.path == '/api/cases/import':
                    return self.json(201, import_case(bondscope.ROOT, body))
                if self.path == "/api/runs/start":
                    if set(body) not in ({"case_id", "allow_repairs"}, {"case_id", "allow_repairs", "mode"}):
                        raise ValueError("Invalid run arguments")
                    if not (os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")):
                        return self.json(503, {"error": "Добавьте LLM_API_KEY в .env и перезапустите сервер."})
                    run_id = self.server.reviews.start(**body)
                    return self.json(202, {"run_id": run_id})
                if set(body) != {"run_id", "draft_id", "sha256", "decision"}:
                    raise ValueError("Invalid decision arguments")
                return self.json(200, self.server.reviews.decide(**body))
            except (ValueError, OSError, TypeError) as exc:
                return self.json(400, {"error": str(exc) if isinstance(exc, ValueError) else "Запрос отклонён."})
        key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
        if not key:
            return self.json(503, {"error": "Добавьте LLM_API_KEY в .env и перезапустите сервер."})
        if not REVIEW_LOCK.acquire(blocking=False):
            return self.json(409, {"error": "Проверка уже выполняется."})
        try:
            from reconciliation_config import fixed_profile
            size = int(self.headers.get('Content-Length', 0))
            if not 0 <= size <= 512:
                raise ValueError('Invalid case')
            args = json.loads(self.rfile.read(size)) if size else {}
            if not isinstance(args, dict) or set(args) - {'case_id'}:
                raise ValueError('Invalid case')
            case_id = args.get('case_id', bondscope.CASE)
            snapshot = CaseRun(case_id)
            if fixed_profile(bondscope.ROOT, case_id) != 'bondscope':
                raise ValueError('Unsupported review')
            with OpenAI(api_key=key, timeout=45, max_retries=1) as client:
                report = evidence.review(client, get_model(), case_id)
            report["run_id"] = self.server.reviews.record_spread(snapshot, report, get_model())
        except (APIError, ValueError, OSError) as exc:
            return self.json(502, {"error": f"Не удалось получить проверенный отчёт ({type(exc).__name__})."})
        finally:
            REVIEW_LOCK.release()
        self.json(200, report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    load_dotenv(bondscope.ROOT / ".env")
    with ThreadingHTTPServer(("127.0.0.1", args.port), Inbox) as server:
        server.symbols = local_symbols()
        from case_flow import CaseFlow
        server.reviews = create_service()
        server.flows = CaseFlow(server.reviews)
        print(f"ОТК.ai: http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
