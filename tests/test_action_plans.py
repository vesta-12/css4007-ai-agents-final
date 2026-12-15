"""Recommendations are specific, source-bound and never permission to invent data."""
import copy
import json
import time
import unittest
from unittest.mock import Mock

import test_reconciliation_config as mapping
from test_review_workflow import AdaptiveTestClient
from action_plans import plans_for_record, table_plan, document_plan
from case_tools import CaseRun
from review_result import recommendation, structured_result
from review_service import ReviewService


class ActionPlanTests(unittest.TestCase):
    setUp=mapping.MappingTests.setUp
    tearDown=mapping.MappingTests.tearDown
    payload=mapping.MappingTests.payload
    save=mapping.MappingTests.save
    inspect=mapping.MappingTests.inspect

    def complete(self):
        self.save()
        service=ReviewService(AdaptiveTestClient,'test')
        rid=service.start('new_domain',True)
        for _ in range(300):
            job=service.get(rid)
            if job['state']!='running': break
            time.sleep(.01)
        self.assertEqual(job['state'],'finished')
        return service,job

    def by_key(self, plans, person):
        return next(p for p in plans if 'person="'+person+'"' in p['context'])

    def test_missing_record_vs_existing_empty_value_and_mapped_keys(self):
        service,job=self.complete();plans=job['next_steps']['items']
        missing=self.by_key(plans,'003');empty=self.by_key(plans,'009')
        self.assertIn('подтверждающую запись',missing['next_action'])
        self.assertIn('пустое значение confirmed в имеющейся записи',empty['next_action'])
        self.assertIn('who="003", slot="A"',missing['request_text'])
        self.assertNotIn('slot="B"',missing['request_text'])
        self.assertFalse(empty['can_fix']);self.assertFalse(missing['can_fix'])
        self.assertIn('не означает отсутствие события',missing['agent_action'])

    def test_keys_before_requests_and_no_automatic_duplicate_deletion(self):
        service,job=self.complete();plans=job['next_steps']['items']
        incomplete=self.by_key(plans,'007');duplicate=self.by_key(plans,'008')
        self.assertEqual(plans[0]['category'],'key')
        self.assertIn('shift',incomplete['needed'][0])
        self.assertIn('полный ключ',incomplete['dependency'])
        self.assertIn('удаление или объединение строк не разрешено',duplicate['dependency'])
        self.assertFalse(duplicate['can_fix'])
        self.assertEqual([p['phase'] for p in plans],sorted(p['phase'] for p in plans))

    def test_conflict_and_invalid_source_request_exact_values(self):
        service,job=self.complete();plans=job['next_steps']['items']
        conflict=self.by_key(plans,'004');invalid=self.by_key(plans,'006');ambiguous=self.by_key(plans,'005')
        self.assertIn('"1"',conflict['request_text']);self.assertIn('"0"',conflict['request_text'])
        self.assertIn('не перезаписывает',conflict['agent_action'])
        self.assertIn('"yes"',invalid['request_text']);self.assertIn('["0", "1"]',invalid['request_text'])
        self.assertIn('6, 7',ambiguous['request_text'])
        self.assertTrue(all(not p['can_fix'] for p in plans))
        self.assertEqual(len(plans),8)

    def test_read_only_run_can_propose_permitted_repair_without_claiming_applied(self):
        self.save();run=CaseRun('new_domain')
        args=dict(case_id=run.case_id,table_ids=['results.csv','register.csv'],key=['person','shift'])
        checked=self.inspect(run);run.trace=[dict(tool='inspect_table',arguments=args,result=checked)]
        result=dict(run_id=run.run_id,case_id=run.case_id,stop_reason='model_finished',trace=run.trace,outcome=structured_result(run,'model_finished'))
        service=ReviewService(Mock(),'unused')
        job=dict(run=run,state='finished',mode='tables',stage='finished',created_at=1,events=[],result=result,decisions={},error=None)
        plan=plans_for_record(service.public_job(run.run_id,job),run)
        self.assertEqual(plan['state'],'ready')
        automatic=[p for p in plan['items'] if p['can_fix']]
        self.assertEqual(len(automatic),2)
        self.assertTrue(all(p['phase']==3 and not p['request_text'] for p in automatic))
        self.assertIn('"001 " → "001"',automatic[0]['next_action'])
        self.assertEqual(run.revision,0);self.assertFalse((self.root/'.private/runs').exists())

    def test_normalization_dependency_does_not_request_new_record(self):
        self.save();run=CaseRun('new_domain');found=self.inspect(run)
        finding=next(f for f in found['findings'] if f['reason']=='blocked_by_key_normalization')
        plan=table_plan(recommendation(finding),run.profile)
        self.assertEqual(plan['phase'],1)
        self.assertIn('новую запись пока не запрашивать',plan['dependency'])
        self.assertFalse(plan['can_fix'])

    def test_archive_approval_and_outcome_unchanged_and_no_model_calls(self):
        service,job=self.complete();d=job['result']['outcome']['drafts'][0]
        args=(job['run_id'],d['draft_id'],d['sha256']);service.decide(*args,'approved')
        before={str(p):(p.read_bytes(),p.stat().st_mtime_ns) for p in self.root.rglob('*') if p.is_file()}
        factory=Mock(side_effect=AssertionError('No model'))
        restored=ReviewService(factory,'unused');result=restored.get(job['run_id'])
        self.assertEqual(result['result'],job['result'])
        self.assertEqual(result['next_steps'],job['next_steps'])
        self.assertTrue(restored.export(*args)[1])
        self.assertEqual(before,{str(p):(p.read_bytes(),p.stat().st_mtime_ns) for p in self.root.rglob('*') if p.is_file()})
        factory.assert_not_called()

    def test_stale_sources_configuration_and_tampered_drafts_withhold_plans(self):
        service,job=self.complete();d=job['result']['outcome']['drafts'][0]
        path=self.root/d['path'];raw=path.read_bytes();path.write_bytes(b'changed')
        self.assertEqual(service.get(job['run_id'])['next_steps']['items'],[])
        path.write_bytes(raw)
        self.save(self.payload(authority_note='Организатор обновил условия подтверждения первичного источника.'))
        self.assertEqual(service.get(job['run_id'])['next_steps']['items'],[])
        self.assertEqual(service.overview('new_domain')['next_steps'],[])

    def test_report_and_overview_consolidate_only_the_repeated_key(self):
        service,job=self.complete();items=job['next_steps']['items']
        overview=service.overview('new_domain')
        self.assertEqual((len(items), len(overview['next_steps'])), (8, 7))
        duplicate = self.by_key(overview['next_steps'], '008')
        self.assertIn('строка 9', duplicate['request_text'])
        self.assertIn('строка 10', duplicate['request_text'])
        self.assertEqual([p for p in items if 'person="008"' not in p['context']],
                         [p for p in overview['next_steps'] if p != duplicate])
        html=service.case_report('new_domain','Проверка')[1].decode()
        from html import unescape
        for item in overview['next_steps']:
            self.assertIn(item['request_text'],unescape(html))
            self.assertIn(item['done_when'],unescape(html))
        self.assertIn('Черновик запроса — не отправлен',html)

    def test_unverified_document_never_requests_action_on_unproved_claim(self):
        check=dict(status='contradiction',semantic_status='unresolved',requirement='UNVERIFIED_TITLE',
            action='UNVERIFIED_ACTION',question='UNVERIFIED_QUESTION',proposed_wording='UNVERIFIED_PROPOSAL',evidence=[])
        plan=document_plan(check)
        self.assertNotIn('UNVERIFIED',json.dumps(plan))
        self.assertEqual(plan['phase'],1);self.assertFalse(plan['can_fix'])
        self.assertIn('подтверждён либо отклонён',plan['done_when'])
        check.update(status='supported',semantic_status='model_reviewed')
        self.assertIsNone(document_plan(check))

    def test_verified_document_keeps_question_and_conditional_proposal(self):
        self.save();run=CaseRun('new_domain')
        ref=dict(file='brief.md',line=1,quote=run.raw['brief.md'].decode().splitlines()[0])
        check=dict(status='ambiguous',semantic_status='model_reviewed',requirement='Уточнить правило',
            action='Согласовать вариант.',question='Какой вариант подтверждает организатор?',proposed_wording='Если согласовано, уточнить правило.',evidence=[ref])
        service=ReviewService(Mock(),'unused')
        job=dict(run=run,state='finished',mode='documents',stage='finished',created_at=1,events=[],decisions={},error=None,
                 result=dict(outcome=dict(status='partial',document_checks=[check])))
        record=service.public_job(run.run_id,job)
        plan=plans_for_record(record,run)
        self.assertEqual(plan['state'],'ready')
        self.assertIn(check['question'],plan['items'][0]['request_text'])
        self.assertIn('не применённое изменение',plan['items'][0]['request_text'])
        record['result']['outcome']['document_checks'][0]['evidence'][0]['quote']='fabricated'
        self.assertEqual(plans_for_record(record,run)['items'],[])

    def test_partial_table_attempt_withholds_actionable_requests(self):
        service,job=self.complete()
        service.jobs[job['run_id']]['result']['outcome']['status']='partial'
        self.assertEqual(service.get(job['run_id'])['next_steps']['items'],[])


if __name__=='__main__':unittest.main()
