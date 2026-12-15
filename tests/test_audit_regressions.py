"""End-to-end safety regressions. All provider responses are local fixtures."""
import io
import json
import shutil
import sys
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import evidence
import test_case_flow as flows
from case_tools import CaseRun
from case_package import offer, package
from case_report import report_stamp
from review_service import ReviewService
from test_review_workflow import AdaptiveTestClient
from test_case_tools import tool_response
from review_agent import run_agent


def clean_docs(client, model, run, update):
    ref = dict(file='brief.md', line=1, quote=run.raw['brief.md'].decode().splitlines()[0])
    check = dict(semantic_status='model_reviewed', semantic_review={'analysis_verdict':'supported'},
                 requirement='Есть цель', analysis='Указана в брифе', evidence=[ref], status='supported')
    return dict(model=model, case_id=run.case_id, run_id=run.run_id, outcome=dict(
        status='checked', document_checks=[check], coverage={n:'read' for n in run.raw}, export_eligible=False))


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.t = flows.FlowTests()
        self.addCleanup(self.t.doCleanups)
        self.t.setUp()
        self.t.service.document_reviewer = clean_docs

    def fixture(self, name='volunteer_shifts'):
        self.t.case = name
        return Path(shutil.copytree(ROOT/'cases'/name, self.t.root/'cases'/name))

    def start(self, edit=True, retry=False):
        self.t.flow.start(self.t.case, edit, retry)
        return self.t.settled()

    def stamp(self, service=None):
        return report_stamp((service or self.t.service).validated_report(self.t.case, 'QA'))

    def test_invalid_rows_cannot_receive_clean_stamp(self):
        p = self.fixture()
        for left, right, clean in [
                ('001,A,0', '001,A,0', True), ('001,A,8', '001,A,8', False),
                ('001,A,1\n001,A,1', '001,A,1', False), (',A,1', ',A,1', False),
                ('', '001,A,1', False)]:
            with self.subTest(left=left):
                (p/'assignments.csv').write_text('volunteer_id,shift_id,attended\n'+left)
                (p/'checkins.csv').write_text('checkin_id,volunteer_id,shift_id,attended\nC,'+right)
                self.start()
                self.assertEqual(self.stamp(), 'ПРОВЕРЕНО' if clean else 'ЕСТЬ ЗАМЕЧАНИЯ')

    def test_invalid_calendar_or_price_never_transferred(self):
        p = self.fixture('bondscope')
        for day, price in [('2026-02-31', '90'), ('2026-11-11', 'not_a_price'), ('2026-11-11', 'NaN')]:
            (p/'daily_summary.csv').write_text(f'bond_id,trade_date,indicative_price,last_trade_price\n001,{day},90,\n')
            (p/'trade_register.csv').write_text(f'trade_id,bond_id,trade_date,trade_price\nT,001,{day},{price}\n')
            run = CaseRun('bondscope')
            found = run.inspect_table(['daily_summary.csv','trade_register.csv'], ['bond_id','trade_date'])['findings']
            self.assertTrue(found)
            self.assertFalse(any(f['repairable'] for f in found))

    def test_failed_revocation_blocks_export_even_after_restart(self):
        self.fixture()
        rid = self.start()['runs']['tables']
        job = self.t.service.get(rid)
        draft = job['result']['outcome']['drafts'][0]
        args = rid, draft['draft_id'], draft['sha256']
        self.t.service.decide(*args, 'approved')
        with patch.object(Path, 'replace', side_effect=OSError()), self.assertRaises(ValueError):
            self.t.service.decide(*args, 'rejected')
        fresh = ReviewService(AdaptiveTestClient, 'test')
        for service in (self.t.service, fresh):
            with self.assertRaises(ValueError):
                service.export(*args)
        fresh.decide(*args, 'rejected')
        with self.assertRaises(ValueError):
            fresh.export(*args)

    def test_spread_timeout_supersedes_old_success(self):
        p = self.fixture('bondscope')
        (p/'daily_summary.csv').write_text('bond_id,trade_date,indicative_price,last_trade_price\n001,2026-11-11,90,90\n')
        (p/'trade_register.csv').write_text('trade_id,bond_id,trade_date,trade_price\nT,001,2026-11-11,90\n')
        ref = dict(file='brief.md',line=1,quote=(p/'brief.md').read_text().splitlines()[0])
        previous = dict(status='no_issue',finding='OK',impact='OK',next_action='OK',evidence=[ref])
        with patch.object(evidence, 'review', side_effect=[previous,TimeoutError()]):
            self.start()
            self.assertEqual(self.stamp(),'ПРОВЕРЕНО')
            self.start()
            self.assertEqual(self.stamp(),'ПРОВЕРКА НЕПОЛНАЯ')
            self.assertEqual(self.stamp(ReviewService(AdaptiveTestClient,'test')),'ПРОВЕРКА НЕПОЛНАЯ')

    def test_no_issue_needs_rubric(self):
        self.fixture('bondscope')
        client = Mock()
        payload = dict(spread_requirement='not_required',spread_inputs='insufficient',
                       finding='Спред не требуется',impact='Нет',evidence=['brief.md:1'])
        client.chat.completions.create.return_value.choices = [
            Mock(finish_reason='stop',message=Mock(content=json.dumps(payload),refusal=None))]
        with self.assertRaises(ValueError):
            evidence.review(client,'test')

    def test_bulk_edits_with_per_cell_provenance_and_restart(self):
        p = self.fixture()
        for count in [9, 10, 75]:
            with self.subTest(rows=count):
                original = 'volunteer_id,shift_id,attended\n'+''.join(f'{i:03},A,\n' for i in range(count))
                register = 'checkin_id,volunteer_id,shift_id,attended\n'+''.join(
                    f'C{i},{i:03},A,{i%2}\n' for i in reversed(range(count)))
                (p/'assignments.csv').write_text(original)
                (p/'checkins.csv').write_text(register)
                rid = self.start()['runs']['tables']
                result = self.t.service.get(rid)['result']
                self.assertEqual(result['stop_reason'],'model_finished')
                self.assertLessEqual(result['tool_calls'],6)
                output = result['outcome']
                self.assertTrue(output['export_eligible'])
                self.assertEqual(output['changed_cells'],count)
                self.assertEqual([(e['source']['record_id'],e['after']) for e in output['changes']],
                                 [(f'C{i}',str(i%2)) for i in range(count)])
                fresh = ReviewService(AdaptiveTestClient,'test')
                proposed = offer(fresh,CaseRun(self.t.case),fresh.overview(self.t.case))
                data = package(fresh,self.t.case,'QA',proposed['token'],True)
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    self.assertEqual(z.read('materials/assignments.csv').decode().splitlines()[1:],
                                     [f'{i:03},A,{i%2}' for i in range(count)])
                self.assertEqual((p/'assignments.csv').read_text(),original)

    def test_explanation_retry_empty_reply_and_unsupported_completion(self):
        self.fixture()
        def reply():
            return SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop', message=SimpleNamespace(
                tool_calls=None,refusal=None,content=json.dumps(dict(summary='Пояснение',result_steps=[]))))])
        client=Mock()
        create=client.chat.completions.create
        create.side_effect=[TimeoutError(),reply()]
        result=run_agent(client,'mock',self.t.case,'Объясни, что такое первичный ключ')
        self.assertEqual((result['outcome']['status'], result['tool_calls'], create.call_count), ('explained',0,2))
        self.assertEqual(create.call_args.kwargs['tool_choice'],'none')
        create.side_effect=[SimpleNamespace(choices=[])]
        self.assertEqual(run_agent(client,'mock',self.t.case,'Проверь кейс')['stop_reason'],'invalid_model_output')
        create.side_effect=[reply(),reply()]
        self.assertIsNone(run_agent(client,'mock',self.t.case,'Проверь кейс')['report'])
        create.side_effect=[TimeoutError(),TimeoutError(),reply()]
        self.assertEqual(run_agent(client,'mock',self.t.case,'Проверь кейс')['stop_reason'],'api_error')

    def test_retry_with_new_repair_permission_must_revisit_tables(self):
        self.fixture()
        class Reader(AdaptiveTestClient):
            def create(self,**options):
                observations=[json.loads(m['content']) for m in options['messages'] if m['role']=='tool']
                if observations and 'findings' in observations[-1] and 'Repair permission is False' in options['messages'][0]['content']:
                    return SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop',message=SimpleNamespace(
                        tool_calls=None,refusal=None,content=json.dumps(dict(summary='Просмотр',result_steps=[observations[-1]['step']]))))])
                return super().create(**options)
        self.t.service.client_factory=Reader
        self.t.service.document_reviewer=Mock(side_effect=TimeoutError())
        old=self.start(False)
        self.assertEqual(self.t.service.get(old['runs']['tables'])['result']['revision'],0)
        self.t.service.document_reviewer=clean_docs
        new=self.start(True,True)
        self.assertEqual(self.t.service.get(new['runs']['tables'])['result']['outcome']['changed_cells'],3)
