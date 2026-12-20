"""Local import, history, and aggregation regressions; no paid model calls."""
import base64
import copy
import io
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
import zipfile
import zlib
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import bondscope
from case_ingest import import_case, case_metadata, read_docx, unpack_materials
from case_overview import build_overview
from case_tools import CaseRun
from inbox_server import Inbox, material_preview
from review_service import ReviewService
from test_review_workflow import AdaptiveTestClient


def material(name, raw=b'# Case\nUse only supplied sources.\n', role='brief'):
    return dict(name=name, content=base64.b64encode(raw).decode(), role=role)


def docx(body, extra=None):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('word/document.xml', '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+body+'</w:body></w:document>')
        for name, text in (extra or {}).items(): z.writestr(name, text)
    return stream.getvalue()


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
    def tearDown(self): self.tmp.cleanup()
    def submit(self, files): return import_case(self.root, dict(name='Кейс <пример>', files=files))

    def test_reject_unexportable_name_before_creating_case(self):
        with self.assertRaises(ValueError):
            self.submit([material('brief:final.md')])
        self.assertFalse((self.root / 'cases').exists())
        self.assertFalse((self.root / '.private').exists())

    def test_zip_preview_checks_leaf_names_and_preserves_unicode(self):
        def unpack(name):
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, 'w') as archive:
                archive.writestr('__MACOSX/._data.csv', 'metadata')
                archive.writestr('case/' + name, 'key,value\nA,1\n')
            return unpack_materials({'content': base64.b64encode(stream.getvalue()).decode()})['files']

        for name in ('brief:final.md', '_OTK_RECONCILIATION.md', '_otk_import_scope.md', '.hidden.txt'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                unpack(name)
        self.assertEqual([f['name'] for f in unpack('Заявки.CSV')], ['Заявки.CSV'])

    def test_import_keeps_exact_originals_and_separate_cases(self):
        raw = b'key,value\r\n001,2\r\n'
        files = [material('brief.md'), material('data.csv', raw, 'data')]
        first, second = self.submit(files), self.submit(files)
        self.assertNotEqual(first['id'], second['id'])
        self.assertFalse(first['model_called'])
        self.assertTrue(first['originals_preserved'])
        self.assertEqual((self.root/'cases'/first['id']/'data.csv').read_bytes(), raw)
        self.assertEqual((self.root/'.private/uploads'/first['id']/'originals/data.csv').read_bytes(), raw)
        self.assertEqual(case_metadata(self.root, first['id'])['name'], 'Кейс <пример>')
        self.assertIn('/cases/upload_*/', (self.root/'.gitignore').read_text())
        with patch.object(bondscope, 'ROOT', self.root):
            self.assertEqual(material_preview('data.csv', first['id'])['table'][1]['cells'], ['001','2'])
            self.assertIn('_otk_import_scope.md', CaseRun(first['id']).raw)

    def test_rejected_payload_leaves_no_partial_case(self):
        invalid = [
            [material('../brief.md')], [material('x.pdf')], [material('x.json')],
            [material('_OTK_IMPORT_SCOPE.MD')], [material('empty.txt', b'')],
            [material('bad.txt', b'\xff')], [material('large.txt', b'x'*512001)],
            [material('same.md'), material('SAME.md')],
            [material('brief.md'), material('bad.csv', b'a,b\n1,2,3\n')],
            [material('only.csv', b'a,b\n1,2\n')],
            [material('bad.docx', b'broken')],
            [material('brief.md', role=[])],
        ]
        for files in invalid:
            with self.subTest(names=[f['name'] for f in files]), self.assertRaises(ValueError): self.submit(files)
        self.assertFalse((self.root/'cases').exists())
        self.assertFalse((self.root/'.private').exists())

    def test_damaged_compressed_input_returns_validation_error(self):
        raw = docx('<w:p><w:r><w:t>Case</w:t></w:r></w:p>')
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('brief.md', 'Case')
        payload = {'content': base64.b64encode(archive.getvalue()).decode()}
        with patch.object(zipfile.ZipExtFile, 'read', side_effect=zlib.error('damaged data')):
            with self.assertRaisesRegex(ValueError, 'DOCX'):
                self.submit([material('brief.docx', raw)])
            with self.assertRaisesRegex(ValueError, 'ZIP'):
                unpack_materials(payload)
        self.assertFalse((self.root / 'cases').exists())

    def test_docx_carriage_return_preserves_word_boundaries(self):
        raw = docx('<w:p><w:r><w:t>Submit</w:t><w:cr/><w:t>before noon</w:t></w:r></w:p>')
        self.assertEqual(read_docx(raw), b'Submit before noon\n')

    def test_docx_order_conversion_collision_and_unsupported_content(self):
        raw = docx('<w:p><w:r><w:t>Before</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>A</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>B</w:t></w:r></w:p></w:tc></w:tr></w:tbl><w:p><w:r><w:t>After</w:t></w:r></w:p>')
        self.assertEqual(read_docx(raw), b'Before\n\nA | B\n\nAfter\n')
        result = self.submit([material('terms.docx', raw)])
        self.assertEqual((self.root/'.private/uploads'/result['id']/'originals/terms.docx').read_bytes(), raw)
        self.assertTrue(result['materials'][0]['converted'])
        with self.assertRaises(ValueError): self.submit([material('terms.docx', raw), material('TERMS.DOCX.TXT')])
        for body, extra in [('<w:p><w:r><w:drawing/></w:r></w:p>', None), ('<w:ins/>',None),
                            ('<w:sdt/>', None), ('<w:p/>', {'word/header1.xml':'<header/>'})]:
            with self.subTest(body=body), self.assertRaises(ValueError): read_docx(docx(body, extra))

    def test_atomic_rollback_and_symlink_rejection(self):
        original = Path.write_bytes
        def fail(path, raw):
            if path.parent.name == 'prepared': raise OSError('simulated disk failure')
            return original(path, raw)
        with patch.object(Path, 'write_bytes', fail), self.assertRaises(OSError): self.submit([material('brief.md')])
        self.assertEqual(list((self.root/'.private/uploads').iterdir()), [])
        (self.root/'outside').mkdir()
        (self.root/'cases').symlink_to(self.root/'outside', target_is_directory=True)
        with self.assertRaises(ValueError): self.submit([material('brief.md')])
        self.assertEqual(list((self.root/'outside').iterdir()), [])

    def test_http_import_requires_local_origin_and_does_not_call_model(self):
        class QuietInbox(Inbox):
            def log_message(self, *args): pass
        factory = unittest.mock.Mock(side_effect=AssertionError('Upload must not call a model'))
        service = ReviewService(factory, 'test')
        with patch.object(bondscope, 'ROOT', self.root):
            server = ThreadingHTTPServer(('127.0.0.1',0), QuietInbox)
            server.reviews=service;server.symbols={}
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            def request(method, path, body=None, origin=None):
                conn=HTTPConnection('127.0.0.1',server.server_port,timeout=3)
                headers={'Origin':origin or f'http://127.0.0.1:{server.server_port}', 'Content-Type':'application/json', 'X-BondScope-Action':'review'}
                conn.request(method,path,json.dumps(body) if body is not None else None,headers)
                response=conn.getresponse();data=json.loads(response.read());status=response.status;conn.close()
                return status,data
            try:
                payload=dict(name='New case',files=[material('brief.md')])
                self.assertEqual(request('POST','/api/cases/import',payload,'https://other.test')[0],403)
                status,result=request('POST','/api/cases/import',payload)
                self.assertEqual(status,201)
                self.assertEqual(request('GET','/api/cases')[1]['cases'][0]['name'],'New case')
                info=request('GET','/api/case?case='+result['id'])[1]
                self.assertFalse(info['capabilities']['tables'])
                self.assertEqual(request('GET','/api/overview?case='+result['id'])[1]['status'],'not_started')
                self.assertEqual(request('GET','/api/material?case='+result['id']+'&name=brief.md')[0],200)
                self.assertEqual(request('POST','/api/cases/import',dict(name='',files=[]))[0],400)
                factory.assert_not_called()
            finally:
                server.shutdown();server.server_close();thread.join()


class OverviewTests(unittest.TestCase):
    def record(self, mode='documents', **updates):
        record=dict(run_id='a'*32,mode=mode,case_id='x',state='finished',sources_current=True,created_at=1,
                    decisions={},result={'outcome':dict(status='needs_input',document_checks=[
                        dict(status='contradiction',requirement='Conflict',analysis='A differs from B',semantic_status='model_reviewed'),
                        dict(status='missing_input',requirement='Missing',analysis='Missing source',semantic_status='model_reviewed'),
                        dict(status='unknown',requirement='Unknown',analysis='Needs checking',semantic_status='model_reviewed'),
                        dict(status='supported',requirement='Fine',analysis='Supported',semantic_status='model_reviewed')])})
        record.update(updates);return record

    def test_independent_counts_and_readiness(self):
        table=self.record('tables',run_id='b'*32,result={'outcome':dict(status='needs_input',changed_cells=3,unresolved_count=2,recommendations=[dict(title='Check',action='Ask')])},decisions={'d':{'decision':'approved'}})
        result=build_overview('x',[self.record(),table],dict(tables=True))
        self.assertEqual(result['counts'],dict(problems=1,missing_inputs=1,questions=3,draft_cells=3,approved_drafts=1))
        self.assertEqual(result['status'],'needs_attention')
        self.assertFalse(result['publication_ready'])
        self.assertEqual(len(result['findings']),4)

    def test_latest_failed_or_stale_run_does_not_show_old_success(self):
        for state,current in [('failed',True),('finished',False),('running',True)]:
            later=self.record(state=state,sources_current=current,created_at=2,run_id='b'*32)
            result=build_overview('x',[self.record(),later],dict(tables=False))
            self.assertEqual(sum(result['counts'].values()),0)
            self.assertEqual(result['reviews'][0]['run_id'],'b'*32)
            self.assertEqual(len(result['history']),2)
            self.assertNotEqual(result['status'],'reviewed')
            self.assertIsNone(result['metrics']['problems']['value'])

    def test_partial_document_candidates_remain_pending_questions(self):
        record = self.record()
        outcome = record['result']['outcome']
        outcome['status'] = 'partial'
        outcome['document_checks'] = outcome['document_checks'][:3]
        for check in outcome['document_checks']:
            check.update(semantic_status='unresolved', analysis='UNVERIFIED_ASSERTION', action='UNVERIFIED_ACTION')
        result = build_overview('x', [record], dict(tables=False))
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['pending_review_count'], 3)
        self.assertEqual(result['counts']['questions'], 3)
        self.assertEqual(result['metrics']['questions'], dict(value=3, state='incomplete'))
        self.assertEqual(result['metrics']['problems'], dict(value=None, state='incomplete'))
        self.assertEqual(result['metrics']['draft_cells'], dict(value=None, state='not_applicable'))
        self.assertEqual(len(result['findings']), 3)
        self.assertTrue(all(f['verification_pending'] for f in result['findings']))
        self.assertNotIn('UNVERIFIED_', str(result))

    def test_partial_review_preserves_known_counts_but_not_false_zero(self):
        record = self.record()
        outcome = record['result']['outcome']
        outcome['status'] = 'partial'
        outcome['document_checks'] = outcome['document_checks'][:2]
        outcome['document_checks'][1]['semantic_status'] = 'unresolved'
        result = build_overview('x', [record], dict(tables=False))
        self.assertEqual(result['metrics']['problems'], dict(value=1, state='incomplete'))
        self.assertEqual(result['metrics']['questions'], dict(value=1, state='incomplete'))
        self.assertIsNone(result['metrics']['missing_inputs']['value'])
        self.assertFalse(result['counts_complete'])

    def test_completed_clean_review_has_real_zero_and_empty_review_does_not(self):
        record = self.record()
        outcome = record['result']['outcome']
        outcome.update(status='checked', document_checks=[outcome['document_checks'][-1]])
        result = build_overview('x', [record], dict(tables=False))
        self.assertEqual(result['status'], 'reviewed')
        self.assertEqual(result['metrics']['problems'], dict(value=0, state='complete'))
        self.assertTrue(result['counts_complete'])
        self.assertIsNone(build_overview('x', [], dict(tables=False))['metrics']['problems']['value'])

    def test_table_findings_are_categorized_by_verified_reason(self):
        table=self.record('tables',result={'outcome':dict(status='needs_input',changed_cells=0,unresolved_count=3,recommendations=[
            dict(reason='conflicting_existing_value',title='Conflict'),
            dict(reason='incomplete_target_key',title='Missing key'),
            dict(reason='ambiguous_source_key',title='Ambiguity')])})
        result=build_overview('x',[table],dict(tables=True))
        self.assertEqual([result['counts'][k] for k in ['problems','missing_inputs','questions']],[1,1,1])

    def test_partial_and_unstarted_reviews_remain_visible(self):
        result=build_overview('x',[self.record()],dict(tables=True))
        self.assertEqual(result['status'],'partial')
        self.assertEqual(result['reviews'][1]['state'],'not_started')
        self.assertEqual(build_overview('x',[],dict(tables=False))['status'],'not_started')

    def test_persistent_history_and_changed_sources_are_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();shutil.copytree(ROOT/'cases/volunteer_complex',root/'cases/volunteer_complex')
            with patch.object(bondscope,'ROOT',root):
                service=ReviewService(AdaptiveTestClient,'test')
                rid=service.start('volunteer_complex',True)
                for _ in range(200):
                    job=service.get(rid)
                    if job['state']!='running':break
                    time.sleep(.01)
                self.assertEqual(job['state'],'finished')
                self.assertTrue(job['history_saved'])
                restarted=ReviewService(AdaptiveTestClient,'test')
                saved=restarted.get(rid)
                self.assertTrue(saved['archived']);self.assertTrue(saved['sources_current'])
                self.assertTrue(saved['result']['outcome']['export_eligible'])
                self.assertTrue(saved['revalidated'])
                self.assertEqual(restarted.overview('volunteer_complex')['counts']['draft_cells'],3)
                path=root/'cases/volunteer_complex/brief.md';path.write_text(path.read_text()+'\nUpdated\n')
                self.assertFalse(restarted.get(rid)['sources_current'])
                overview=restarted.overview('volunteer_complex')
                self.assertEqual(overview['counts']['draft_cells'],0)
                self.assertEqual(overview['reviews'][1]['state'],'stale')
                (root/'cases/other').mkdir();(root/'cases/other/brief.md').write_text('Other case')
                self.assertEqual(restarted.overview('other')['history'],[])
                (root/'.private/review_history'/('f'*32+'.json')).write_text('[]')
                self.assertEqual(len(restarted.overview('volunteer_complex')['history']),1)

    def test_spread_is_included_in_overview_and_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();shutil.copytree(ROOT/'cases/bondscope',root/'cases/bondscope')
            with patch.object(bondscope,'ROOT',root):
                service=ReviewService(AdaptiveTestClient,'test')
                rid=service.record_spread(CaseRun('bondscope'),dict(status='confirmed',finding='Missing bids',next_action='Request snapshot',evidence=[]),'test')
                overview=service.overview('bondscope')
                self.assertEqual(overview['counts']['missing_inputs'],1)
                self.assertEqual(overview['findings'][0]['mode'],'spread')
                self.assertEqual(ReviewService(AdaptiveTestClient,'test').get(rid)['mode'],'spread')


if __name__=='__main__': unittest.main()
