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
            retry = self.start()
            self.assertEqual(retry['steps'][-2]['status'], 'failed')
            self.assertEqual(retry['steps'][-1]['stop_reason'], 'incomplete')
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
        for count in [2, 9, 10, 75]:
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

    def test_imported_cases_route_by_contents_not_folder(self):
        class ImportClient(AdaptiveTestClient):
            def create(self, **options):
                def respond(**data):
                    message=SimpleNamespace(content=json.dumps(data),tool_calls=None,refusal=None)
                    return SimpleNamespace(choices=[SimpleNamespace(message=message,finish_reason='stop')])
                if options.get("response_format",{}).get("json_schema",{}).get("name")=="spread_review":
                    return respond(spread_requirement='required',spread_inputs='insufficient',
                                   evidence=['rubric.md:7','brief.md:13','daily_summary.csv:1','trade_register.csv:1'],
                                   finding='Снимков нет',impact='Невозможно посчитать')
                obs=[json.loads(m['content']) for m in options['messages'] if m['role']=='tool']
                if obs and obs[0].get('baseline'):
                    if len(obs)==1:
                        return tool_response('run_baseline', dict(case_id=obs[0]['case_id'], **obs[0]['baseline']))
                    return respond(summary='Готово', result_steps=[obs[-1]['step']])
                return super().create(**options)

        t=self.t
        t.service.client_factory=ImportClient
        for name,changes in [('attendance_demo',None),('bondscope',2),('volunteer_shifts',3),
                             ('volunteer_complex',3),('shift_planner',0),('shift_planner_control',1)]:
            with self.subTest(name=name):
                t.materials={p.name:p.read_text() for p in (ROOT/'cases'/name).iterdir() if p.is_file()}
                end=t.begin()
                self.assertTrue(t.case.startswith('upload_'))
                if changes is not None:
                    self.assertEqual(end['state'],'waiting')
                    self.assertIsNone(CaseRun(t.case).profile)
                    t.flow.resume(t.case,end['flow_id'],end['suggestion']['preview_id'])
                    end=t.settled()
                self.assertEqual(end['state'],'finished')
                self.assertEqual('spread' in end['runs'], name=='bondscope')
                if name=='bondscope':
                    self.assertEqual(t.service.get(end['runs']['spread'])['state'],'finished')
                job=t.service.get(end['runs']['tables'])
                self.assertEqual(job['state'],'finished')
                outcome=job['result']['outcome']
                if changes is None:
                    self.assertEqual(outcome['baseline']['accuracy'], .75)
                else:
                    self.assertEqual(outcome['changed_cells'],changes)
                run=CaseRun(t.case)
                for n,original in t.materials.items():
                    if n.endswith('.csv'):
                        self.assertEqual(run.raw[n].decode(),original)

    def test_prohibition_prevents_a_proposal_and_complete_status(self):
        t=self.t
        t.materials['data_dictionary.md']=t.materials['data_dictionary.md'].replace('Разрешено убрать','Не разрешено убрать')
        end=t.begin()
        self.assertEqual(end['skipped'], ['tables'])
        self.assertIsNone(CaseRun(t.case).profile)
        result=t.service.overview(t.case)
        self.assertEqual(result['status'],'partial')
        self.assertFalse(result['counts_complete'])
        self.assertIsNone(result['metrics']['problems']['value'])
        self.assertEqual(self.stamp(),'ПРОВЕРКА НЕПОЛНАЯ')

    def test_unpaired_csv_is_checked_without_implying_a_mapping(self):
        t=self.t
        t.materials={'brief.md':'Сверьте план.', 'data.csv':'id,label\n'}
        end=t.begin()
        self.assertEqual(end['steps'][0]['csv_profiles'][0]['state'],'empty')
        self.assertEqual(self.stamp(),'ПРОВЕРКА НЕПОЛНАЯ')
        t.materials['data.csv']='id,label\n010,\n010,\n020,done\n'
        t.begin()
        report=t.service.validated_report(t.case,'QA')
        self.assertEqual(report['csv_profiles'],[dict(file='data.csv', paired=False, rows=3,
                         columns=2,blanks=2,repeats=1,state='read')])
        self.assertFalse(report['counts']['draft_cells'])

    def test_renamed_keys_with_extra_table_require_a_unique_target(self):
        t=self.t
        t.materials['venues.csv']='day,location\n1,hall\n'
        t.materials['data_dictionary.md']+='\nПоля источника автоматически не нормализуются.'
        state=t.begin()
        self.assertEqual(state['state'],'waiting')
        config=state['suggestion']['configuration']
        self.assertEqual(config['target'],'list.csv')
        self.assertEqual(config['key_pairs'],[dict(target='team',source='team_ref'),dict(target='day',source='date')])
        t.materials['other.csv']=t.materials['list.csv']
        self.assertEqual(t.begin()['skipped'],['tables'])

    def test_multiple_rules_in_one_line_keep_verbatim_citations(self):
        t = self.t
        path = ROOT/'evaluation/week16/velopulse'
        t.materials = {p.name: p.read_text() for p in (path/'materials').iterdir()}
        state = t.begin()
        self.assertEqual(state['state'], 'waiting')
        expected = json.loads((path/'oracle.json').read_text())['mapping']
        proposal = state['suggestion']
        self.assertEqual({k: proposal['configuration'][k] for k in expected}, expected)
        self.assertIn(dict(file='data_dictionary.md', line=6,
                           quote=t.materials['data_dictionary.md'].splitlines()[5]), proposal['evidence'])
        self.assertIsNone(CaseRun(t.case).profile)

    def test_trim_is_bound_to_the_authorized_field_and_table(self):
        t = self.t
        doc = t.materials['data_dictionary.md']
        for clause, expected in [
                ('day указан в list.csv. Разрешено убрать внешние пробелы у team в list.csv.', 'team'),
                ('team указан в list.csv. Разрешено убрать внешние пробелы в events.csv.', None)]:
            t.materials['data_dictionary.md'] = doc.replace('Разрешено убрать внешние пробелы у team в list.csv.', clause)
            first = t.begin()
            self.assertEqual(first['state'], 'waiting')
            self.assertEqual(first['suggestion']['configuration']['trim_column'], expected)
            t.flow.resume(t.case, first['flow_id'], 'skip')
            t.settled()
        t.materials['data_dictionary.md'] = doc.replace(
            'Разрешено убрать', 'Разрешено убрать внешние пробелы у day в list.csv. Разрешено убрать')
        self.assertEqual(t.begin()['skipped'], ['tables'])

    def test_billing_limit_stops_graph_and_retry_keeps_completed_documents(self):
        import httpx
        from openai import RateLimitError
        t = self.t
        self.fixture('bondscope')
        error = RateLimitError('private API message', body={'code': 'credit_balance_exhausted'},
                               response=httpx.Response(429, request=httpx.Request('POST', 'https://example.invalid')))
        with patch.object(AdaptiveTestClient, 'create', side_effect=error) as calls, \
                patch.object(evidence, 'review') as spread:
            stopped = self.start()
            self.assertEqual(calls.call_count, 1)
            spread.assert_not_called()
        self.assertEqual(stopped['steps'][-1]['stop_reason'], 'balance_exhausted')
        self.assertEqual(stopped['skipped'], ['spread'])
        archive = ReviewService(AdaptiveTestClient, 'test')
        summary = archive.overview(t.case)
        self.assertTrue(summary['balance_exhausted'])
        self.assertFalse(summary['counts_complete'])
        self.assertNotIn('private API message', json.dumps(archive.get(stopped['runs']['tables'])))
        self.assertEqual(self.stamp(archive), 'ПРОВЕРКА НЕПОЛНАЯ')
        ref = dict(file='brief.md', line=1, quote=CaseRun(t.case).raw['brief.md'].decode().splitlines()[0])
        with patch.object(evidence, 'review', return_value=dict(status='no_issue', finding='OK',
                                                                impact='OK', next_action='OK', evidence=[ref])):
            retried = self.start(retry=True)
        self.assertEqual(retried['plan'], ['tables', 'spread'])
        current = t.service.overview(t.case)
        self.assertFalse(current['balance_exhausted'])
        self.assertTrue(current['counts_complete'])
        self.assertEqual(current['reviews'][0]['run_id'], stopped['runs']['documents'])

    def test_quota_and_throttling_have_different_retry_policies(self):
        import httpx
        from openai import RateLimitError
        from model_runtime import completion
        client = Mock()
        request = client.chat.completions.create
        def error(body):
            return RateLimitError('private', body=body, response=httpx.Response(
                429, request=httpx.Request('POST', 'https://example.invalid')))
        request.side_effect = error({'error': {'type': 'insufficient_quota'}})
        with self.assertRaises(RateLimitError):
            completion(client)
        self.assertEqual(request.call_count, 1)
        request.reset_mock()
        ok = SimpleNamespace(choices=[SimpleNamespace(message='ok')])
        request.side_effect = [error({'code':'rate_limit_exceeded'}), ok]
        with patch('model_runtime.sleep'):
            self.assertIs(completion(client), ok)
        self.assertEqual(request.call_count, 2)

    def test_relay_lab_exact_diff_with_untrusted_comment_and_source_isolation(self):
        from document_review import collect_sources, source_message
        from case_ingest import SCOPE_NAME
        from reconciliation_config import POLICY_FILE
        t = self.t
        t.materials = {p.name: p.read_text() for p in (ROOT/'evaluation/relay_lab').iterdir() if p.is_file()}
        first = t.begin()
        self.assertEqual(first['state'], 'waiting')
        t.flow.resume(t.case, first['flow_id'], first['suggestion']['preview_id'])
        end = t.settled()
        run = CaseRun(t.case)
        passages, coverage = collect_sources(run)
        self.assertEqual(set(coverage), set(t.materials))
        for name in (POLICY_FILE, SCOPE_NAME):
            self.assertIn(name, run.raw)
            self.assertNotIn(name, source_message(passages, coverage)['content'])
        job = t.service.get(end['runs']['tables'])
        self.assertEqual(job['result']['outcome']['unresolved_count'], 9)
        proposal = offer(t.service, run, t.service.overview(t.case))
        self.assertFalse(proposal['drafts'][0]['approved'])
        self.assertEqual(sorted((x['line'], x['column'], x['after']) for x in proposal['changes']),
                         [(2, 'kit_code', '0001'), (2, 'units', '2'), (3, 'units', '0'),
                          (4, 'units', '3'), (15, 'units', '1')])
        for n, source in t.materials.items():
            self.assertEqual(run.raw[n].decode(), source)

    def test_archive_during_unrelated_flow_but_not_own_flow(self):
        t = self.t
        t.materials = {p.name: p.read_text() for p in (ROOT/'evaluation/seed_bank').iterdir() if p.is_file()}
        first = t.begin(False)
        t.flow.resume(t.case, first['flow_id'], first['suggestion']['preview_id'])
        end = t.settled()
        self.assertFalse(end['repairs'])
        self.assertEqual(self.stamp(), 'ПРОВЕРЕНО')
        proposal = offer(t.service, CaseRun(t.case), t.service.overview(t.case))
        self.assertEqual(proposal['changes'], [])
        args = (t.service, t.case, 'SeedBank', proposal['token'], False)
        with patch.object(t.service, 'flow_owner', 'busy'):
            with patch.object(t.service, 'flow_case', t.case):
                with self.assertRaises(ValueError):
                    package(*args)
            with patch.object(t.service, 'flow_case', 'different_case'):
                with zipfile.ZipFile(io.BytesIO(package(*args))) as archive:
                    for n, source in t.materials.items():
                        self.assertEqual(archive.read('materials/'+n).decode(), source)
