"""Restart/export regressions: real runtime repairs, no replacement model calls."""
import copy
import json
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import Mock, patch
from urllib.parse import unquote

import test_review_workflow as workflow
from review_service import ReviewService
from case_profiles import PROFILES
from inbox_server import Inbox


class ArchiveReplayTests(unittest.TestCase):
    setUp = workflow.WorkflowTests.setUp
    tearDown = workflow.WorkflowTests.tearDown
    completed = workflow.WorkflowTests.completed

    def prepare(self, approved=True):
        job = self.completed()
        draft = job['result']['outcome']['drafts'][0]
        args = (job['run_id'], draft['draft_id'], draft['sha256'])
        if approved:
            self.service.decide(*args, 'approved')
        self.factory = Mock(side_effect=AssertionError('Revalidation must not call a model'))
        self.restarted = ReviewService(self.factory, 'unused-model')
        return job, draft, args

    def snapshot(self):
        return {str(p.relative_to(self.root)): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in self.root.rglob('*') if p.is_file()}

    def test_restart_exports_exact_approved_bytes_without_writing_or_model(self):
        job, draft, args = self.prepare()
        before = self.snapshot()
        saved = self.restarted.get(job['run_id'])
        self.assertTrue(saved['archived'])
        self.assertTrue(saved['revalidated'])
        self.assertEqual(saved['result'], job['result'])
        name, raw = self.restarted.export(*args)
        self.assertEqual(name, 'assignments-reviewed.csv')
        self.assertEqual(raw, (self.root / draft['path']).read_bytes())
        self.assertEqual(before, self.snapshot())
        self.factory.assert_not_called()
        self.assertEqual(self.restarted.jobs, {})

    def test_restored_approval_and_rejection_survive_another_restart(self):
        job, draft, args = self.prepare(approved=False)
        with self.assertRaises(ValueError):
            self.restarted.export(*args)
        self.restarted.decide(*args, 'approved')
        another = ReviewService(self.factory, 'unused')
        self.assertTrue(another.export(*args)[1])
        another.decide(*args, 'rejected')
        with self.assertRaises(ValueError):
            self.restarted.export(*args)
        self.factory.assert_not_called()

    def test_source_and_profile_changes_block_export_and_approval(self):
        job, draft, args = self.prepare()
        path = self.root / 'cases/volunteer_complex/brief.md'
        raw = path.read_bytes()
        path.write_bytes(raw + b'\nChanged\n')
        self.assertFalse(self.restarted.get(args[0])['sources_current'])
        with self.assertRaises(ValueError): self.restarted.export(*args)
        with self.assertRaises(ValueError): self.restarted.decide(*args, 'approved')
        path.write_bytes(raw)
        with patch.dict(PROFILES['volunteer_complex'], source_id=None):
            self.assertFalse(self.restarted.get(args[0])['sources_current'])
            with self.assertRaises(ValueError): self.restarted.export(*args)

    def test_tampered_trace_outcome_path_and_partial_run_fail_closed(self):
        job, draft, args = self.prepare()
        path = self.restarted.archive_path(args[0])
        original = json.loads(path.read_text())
        def change_repair(record):
            event = next(e for e in record['result']['trace'] if e['tool'] == 'repair_table')
            event['result']['diff'][0]['after'] = 'fabricated'
        def drop_repair(record):
            record['result']['trace'] = [e for e in record['result']['trace'] if e['tool'] != 'repair_table']
        changes = [change_repair, drop_repair,
            lambda r: r['result']['outcome'].update(unresolved_count=0),
            lambda r: r['result']['outcome']['drafts'][0].update(path='../../outside.csv'),
            lambda r: r['result'].update(stop_reason='tool_limit'),
            lambda r: r.update(state='failed'),
            lambda r: r.update(profile_hash='0'*64),
            lambda r: r['result']['trace'][0].update(result=[]),
            lambda r: r['result']['trace'].append(None)]
        for mutate in changes:
            with self.subTest(mutation=changes.index(mutate)):
                record = copy.deepcopy(original)
                mutate(record)
                path.write_text(json.dumps(record))
                self.assertFalse(self.restarted.get(args[0])['result']['outcome']['export_eligible'])
                with self.assertRaises(ValueError): self.restarted.export(*args)
        self.factory.assert_not_called()

    def test_legacy_inspection_version_is_preserved_and_unknown_version_rejected(self):
        from case_tools import CaseRun
        original_init=CaseRun.__init__
        def legacy_init(run,case_id):
            original_init(run,case_id);run.reconciliation_version=1
        with patch.object(CaseRun,'__init__',legacy_init):
            job,draft,args=self.prepare()
        path=self.restarted.archive_path(args[0]);record=json.loads(path.read_text())
        record.pop('reconciliation_version');path.write_text(json.dumps(record))
        self.assertTrue(self.restarted.get(args[0])['revalidated'])
        self.assertTrue(self.restarted.export(*args)[1])
        record['reconciliation_version']=99;path.write_text(json.dumps(record))
        with self.assertRaises(ValueError):self.restarted.export(*args)
        self.factory.assert_not_called()

    def test_approval_is_bound_to_exact_hash(self):
        job, draft, args = self.prepare()
        path = self.restarted.archive_path(args[0])
        record = json.loads(path.read_text())
        record['decisions'][draft['draft_id']]['sha256'] = '0'*64
        path.write_text(json.dumps(record))
        with self.assertRaises(ValueError): self.restarted.export(*args)

    def test_csv_tamper_missing_file_and_symlink_do_not_change_saved_artifacts(self):
        job, draft, args = self.prepare()
        path = self.root / draft['path']
        original = path.read_bytes()
        path.write_bytes(original + b'\n')
        before = self.snapshot()
        self.assertFalse(self.restarted.get(args[0])['revalidated'])
        with self.assertRaises(ValueError): self.restarted.export(*args)
        self.assertEqual(before, self.snapshot())
        path.unlink()
        with self.assertRaises(ValueError): self.restarted.export(*args)
        other = path.parent / 'other.csv'
        other.write_bytes(original)
        path.symlink_to(other)
        with self.assertRaises(ValueError): self.restarted.export(*args)
        self.factory.assert_not_called()

    def test_http_download_after_restart_and_utf8_filename(self):
        job, draft, args = self.prepare()
        class QuietInbox(Inbox):
            def log_message(self, *args): pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), QuietInbox)
        server.reviews = self.restarted
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        url = '/api/draft/download?run=%s&draft=%s&sha256=%s' % args
        def download():
            conn = HTTPConnection('127.0.0.1', server.server_port, timeout=5)
            conn.request('GET', url)
            response = conn.getresponse()
            data = response.read()
            headers = dict(response.getheaders())
            status = response.status
            conn.close()
            return status, headers, data
        try:
            status, headers, data = download()
            self.assertEqual(status, 200)
            self.assertEqual(data, (self.root / draft['path']).read_bytes())
            self.assertEqual(headers['Content-Length'], str(len(data)))
            self.assertEqual(headers['Cache-Control'], 'no-store')
            with patch.object(self.restarted, 'export', return_value=('Смены "команды"-reviewed.csv', data)):
                status, headers, _ = download()
                self.assertEqual(status, 200)
                self.assertIn('Смены "команды"-reviewed.csv', unquote(headers['Content-Disposition']))
            self.restarted.decide(*args, 'rejected')
            self.assertEqual(download()[0], 400)
            self.factory.assert_not_called()
        finally:
            server.shutdown(); server.server_close(); worker.join()


if __name__ == '__main__':
    unittest.main()
