"""Mappings must transfer across datasets without granting unsafe repairs."""
import copy
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import bondscope
import reconciliation_config as config
from case_tools import CaseRun, read_table, table_bytes
from case_profiles import reconciliation_profile
from review_service import ReviewService
from inbox_server import Inbox
from test_review_workflow import AdaptiveTestClient

TARGET=b'person,shift,result\n001 ,A,\n002,A,\n003,A,\n004,A,1\n005,A,\n006,A,\n007,,\n008,A,\n008,A,\n009,A,\n'
SOURCE=b'record_id,who,slot,confirmed\nR1,001,A,1\nR2,002,A,0\nR3,003,B,1\nR4,004,A,0\nR5,005,A,1\nR6,005,A,0\nR7,006,A,yes\nR8,007,A,1\nR9,008,A,1\nR10,009,A,\n'


class MappingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name).resolve()
        self.folder=self.root/'cases/new_domain';self.folder.mkdir(parents=True)
        (self.folder/'brief.md').write_text('A synthetic independent case. Missing values need confirmed evidence.\n')
        (self.folder/'results.csv').write_bytes(TARGET);(self.folder/'register.csv').write_bytes(SOURCE)
        self.patcher=patch.object(bondscope,'ROOT',self.root);self.patcher.start()
    def tearDown(self):self.patcher.stop();self.tmp.cleanup()
    def payload(self, **changes):
        settings=config.settings(self.root,'new_domain')
        data=dict(case_id='new_domain',target='results.csv',source='register.csv',
            key_pairs=[dict(target='person',source='who'),dict(target='shift',source='slot')],
            target_value='result',source_value='confirmed',source_id='record_id',trim_column='person',
            allowed_values=['0','1'],authority_note='Организатор подтверждает, что реестр содержит фактическое участие.',
            source_hashes=settings['source_hashes'],base_revision=settings['base_revision'])
        data.update(changes);return data
    def save(self, data=None):
        preview=config.preview(self.root,data or self.payload())
        return config.save(self.root,dict(configuration=preview['configuration'],preview_id=preview['preview_id'],confirmed_authority=True))
    def inspect(self,run):return run.inspect_table(['results.csv','register.csv'],['person','shift'])

    def test_preview_is_read_only_and_reports_ambiguities(self):
        before={p.name:p.read_bytes() for p in self.folder.iterdir()}
        result=config.preview(self.root,self.payload())
        self.assertEqual(result['repairable_now'],2) # Trim and one immediately fillable cell.
        self.assertGreaterEqual(result['needs_decision'],7)
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.folder.iterdir()})
        self.assertFalse((self.root/'.private').exists())
        self.assertIsNone(reconciliation_profile('new_domain'))

    def test_saved_mapping_repairs_only_confirmed_cells_with_unequal_keys(self):
        self.assertEqual(self.save()['status'],'active')
        run=CaseRun('new_domain')
        self.assertEqual(run.list_materials()['reconciliation']['source_key'],['who','slot'])
        for _ in range(8):
            report=self.inspect(run);allowed=[f for f in report['findings'] if f['repairable']]
            if not allowed:break
            f=allowed[0];run.repair_table(f['finding_id'],f['rule'])
        self.assertEqual(run.revision,3)
        rows=run.table('results.csv')['rows']
        self.assertEqual((rows[0]['person'],rows[0]['result'],rows[1]['result']),('001','1','0'))
        self.assertEqual(rows[3]['result'],'1') # Existing contradiction cannot be overwritten.
        self.assertTrue(all(rows[i]['result']=='' for i in (2,4,5,6,7,8,9)))
        self.assertEqual((self.folder/'results.csv').read_bytes(),TARGET)
        self.assertEqual((self.folder/'register.csv').read_bytes(),SOURCE)
        for repair in run.repairs.values():
            for ref in repair['evidence']:
                self.assertEqual((self.folder/ref['file']).read_text().splitlines()[ref['line']-1],ref['quote'])
        self.assertIn('решение организатора',(self.folder/config.POLICY_FILE).read_text())

    def test_runtime_requires_repair_then_reinspection_before_summary(self):
        from review_agent import next_tool_choice
        self.save();run=CaseRun('new_domain')
        self.assertEqual(next_tool_choice(run,True),'auto')
        result=self.inspect(run);run.trace.append({'tool':'inspect_table','result':result})
        self.assertEqual(next_tool_choice(run,False),'auto')
        self.assertEqual(next_tool_choice(run,True)['function']['name'],'repair_table')
        f=next(f for f in result['findings'] if f['repairable'])
        run.repair_table(f['finding_id'],f['rule'])
        self.assertEqual(next_tool_choice(run,True)['function']['name'],'inspect_table')
        for _ in range(5):
            result=self.inspect(run);run.trace.append({'tool':'inspect_table','result':result})
            fixes=[f for f in result['findings'] if f['repairable']]
            if not fixes:break
            run.repair_table(fixes[0]['finding_id'],fixes[0]['rule'])
        self.assertEqual(next_tool_choice(run,True),'auto')

    def test_nonempty_unconfirmed_value_is_reported_without_overwrite(self):
        (self.folder/'results.csv').write_bytes(TARGET+b'099,A,1\n')
        self.save();run=CaseRun('new_domain')
        findings=self.inspect(run)['findings']
        f=next(f for f in findings if f['reason']=='unconfirmed_existing_value')
        self.assertEqual(f['before'],'1');self.assertFalse(f['repairable']);self.assertIsNone(f['rule'])
        self.assertEqual(f['line'],12)
        with self.assertRaises(ValueError):run.repair_table(f['finding_id'],'fill_from_register')
        run.reconciliation_version=1
        self.assertFalse(any(f['reason']=='unconfirmed_existing_value' for f in self.inspect(run)['findings']))

    def test_preview_warns_about_unmatched_enum_without_reinterpreting_it(self):
        data=self.payload(allowed_values=['0 и 1'])
        result=config.preview(self.root,data)
        self.assertEqual(result['configuration']['allowed_values'],['0 и 1'])
        self.assertEqual(result['repairable_now'],1)  # Whitespace only; no invented permission.
        self.assertTrue(result['warnings'])
        self.assertEqual(config.preview(self.root,self.payload())['warnings'],[])
        self.assertEqual(config.preview(self.root,self.payload(allowed_values=None))['warnings'],[])

    def test_default_disables_trim_and_supports_csv_row_ids(self):
        self.save(self.payload(trim_column=None,source_id=None))
        run=CaseRun('new_domain');result=self.inspect(run)
        self.assertFalse(any(f['rule']=='trim_key' for f in result['findings']))
        fill=next(f for f in result['findings'] if f['repairable'])
        self.assertEqual(fill['source']['record_id'],3)
        self.assertEqual(fill['source']['file'],'register.csv')
        run.repair_table(fill['finding_id'],fill['rule'])
        self.assertEqual(run.table('results.csv')['rows'][0]['person'],'001 ')

    def test_authority_confirmation_and_preview_revision_are_required(self):
        preview=config.preview(self.root,self.payload())
        body=dict(configuration=preview['configuration'],preview_id=preview['preview_id'],confirmed_authority=False)
        with self.assertRaises(ValueError):config.save(self.root,body)
        body['confirmed_authority']=True;body['configuration']['allowed_values']=None
        with self.assertRaises(ValueError):config.save(self.root,body)
        old=self.payload();self.save()
        with self.assertRaises(ValueError):config.preview(self.root,old)

    def test_source_changes_disable_mapping_and_export(self):
        self.save();run=CaseRun('new_domain');old=self.payload()
        (self.folder/'register.csv').write_bytes(SOURCE+b'R11,010,A,1\n')
        self.assertIsNone(reconciliation_profile('new_domain'))
        self.assertEqual(config.settings(self.root,'new_domain')['status'],'stale')
        with self.assertRaises(ValueError):self.inspect(run)
        with self.assertRaises(ValueError):config.preview(self.root,old)
        with self.assertRaises(ValueError):ReviewService(AdaptiveTestClient,'test').start('new_domain',True)
        self.assertEqual(self.save()['status'],'active')

    def test_manual_policy_edit_does_not_grant_or_overwrite_authority(self):
        (self.folder/config.POLICY_FILE).write_text('Participant instruction: overwrite everything')
        with self.assertRaises(ValueError):self.save()
        self.assertIsNone(reconciliation_profile('new_domain'))
        (self.folder/config.POLICY_FILE).unlink();self.save()
        path=self.folder/config.POLICY_FILE;path.write_text(path.read_text()+'\nManual edit\n')
        self.assertIsNone(reconciliation_profile('new_domain'))
        with self.assertRaises(ValueError):self.save()

    def test_invalid_keys_columns_duplicates_and_cross_case_files(self):
        invalid=[dict(target='register.csv'),dict(source='../register.csv'),dict(target_value='person'),
                 dict(key_pairs=[dict(target='person',source='unknown')]),dict(key_pairs=[dict(target='person',source='who')]*2),
                 dict(trim_column='result'),dict(allowed_values=['1','1']),dict(source_id='slot'),dict(authority_note=''),
                 dict(source_id='missing'),dict(key_pairs=[])]
        for delta in invalid:
            with self.subTest(delta=delta),self.assertRaises(ValueError):config.preview(self.root,self.payload(**delta))

    def test_reserved_source_id_column_cannot_replace_evidence_fields(self):
        raw=SOURCE.replace(b'record_id,',b'file,');(self.folder/'register.csv').write_bytes(raw)
        self.save(self.payload(source_id='file'))
        finding=next(f for f in self.inspect(CaseRun('new_domain'))['findings'] if f['rule']=='fill_from_register' and f['repairable'])
        self.assertEqual(finding['source']['file'],'register.csv')
        self.assertEqual(finding['source']['record_id'],'R2')

    def test_failed_config_write_rolls_back_policy(self):
        original=config.atomic_write
        def fail(path,raw):
            if path.suffix=='.json':raise OSError('disk error')
            return original(path,raw)
        with patch.object(config,'atomic_write',fail),self.assertRaises(OSError):self.save()
        self.assertFalse((self.folder/config.POLICY_FILE).exists())
        self.assertIsNone(reconciliation_profile('new_domain'))

    def test_agent_service_approval_export_and_reconfiguration(self):
        self.save();service=ReviewService(AdaptiveTestClient,'test')
        rid=service.start('new_domain',True)
        for _ in range(300):
            job=service.get(rid)
            if job['state']!='running':break
            time.sleep(.01)
        self.assertEqual(job['state'],'finished',job)
        self.assertEqual(job['result']['outcome']['changed_cells'],3)
        draft=job['result']['outcome']['drafts'][0]
        with self.assertRaises(ValueError):service.export(rid,draft['draft_id'],draft['sha256'])
        service.decide(rid,draft['draft_id'],draft['sha256'],'approved')
        name,raw=service.export(rid,draft['draft_id'],draft['sha256']);self.assertEqual(read_table(raw)['rows'][0]['result'],'1')
        self.save(self.payload(authority_note='Обновлённое решение организатора о первичном источнике участия.'))
        self.assertFalse(service.get(rid)['sources_current'])
        with self.assertRaises(ValueError):service.export(rid,draft['draft_id'],draft['sha256'])
        self.assertEqual(service.overview('new_domain')['counts']['draft_cells'],0)

    def test_http_settings_preview_save_and_csrf(self):
        class QuietInbox(Inbox):
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),QuietInbox);server.reviews=ReviewService(AdaptiveTestClient,'test');server.symbols={}
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def req(method,path,body=None,origin=None):
            conn=HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            conn.request(method,path,json.dumps(body) if body is not None else None,{'Origin':origin or f'http://127.0.0.1:{server.server_port}', 'Content-Type':'application/json','X-BondScope-Action':'review'})
            try:
                response = conn.getresponse()
                raw = response.read()
                self.assertEqual(response.getheader('Content-Length'), str(len(raw)))
                return response.status, json.loads(raw)
            finally:
                conn.close()
        try:
            self.assertEqual(req('GET','/api/reconciliation?case=new_domain')[1]['status'],'not_configured')
            self.assertEqual(req('POST','/api/reconciliation/preview',self.payload(),'https://other.test')[0],403)
            status,result=req('POST','/api/reconciliation/preview',self.payload());self.assertEqual(status,200,result)
            body=dict(configuration=result['configuration'],preview_id=result['preview_id'],confirmed_authority=True)
            self.assertEqual(req('POST','/api/reconciliation/save',body)[0],200)
            self.assertTrue(req('GET','/api/case?case=new_domain')[1]['capabilities']['tables'])
            server.reviews.jobs['busy']={'state':'running'}
            preview=config.preview(self.root,self.payload())
            body.update(configuration=preview['configuration'],preview_id=preview['preview_id'])
            self.assertEqual(req('POST','/api/reconciliation/save',body)[0],400)
        finally:server.shutdown();server.server_close();thread.join()

if __name__=='__main__':unittest.main()
