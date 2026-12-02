import copy
import json
import re
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from case_tools import CaseRun
from document_review import collect_sources
from evidence_audit import seal_references, mechanical_flags, audit_checks, apply_audit, correct_checks
from document_quality import verify_result
from model_config import task_model
from report_snapshot import report_snapshot
from document_review_direct import validate_coverage, ASPECTS


def response(data):
    if isinstance(data, dict) and isinstance(data.get('decisions'), list):
        data = {'decisions': {f"C{d['index']:03d}" if type(d['index']) is int else 'bad':
                             {k: v for k, v in d.items() if k != 'index'} for d in data['decisions']}}
    return Mock(choices=[Mock(finish_reason='stop', message=Mock(refusal=None, content=json.dumps(data)))])


class EvidenceAuditTests(unittest.TestCase):
    def setUp(self):
        self.run = CaseRun('shift_planner_control')
        self.passages, coverage = collect_sources(self.run)
        self.ref = next(iter(self.passages))
        self.check = dict(category='requirement', requirement='Test finding', status='ambiguous', analysis='Needs clarification',
            evidence=[self.passages[self.ref]], missing_materials=[], action='Ask organizer', question='',
            proposed_wording='', target_file=None)
        self.result = dict(case_id=self.run.case_id, run_id=self.run.run_id, model='gpt-5.6-terra', model_calls=1,
            outcome=dict(document_checks=[self.check], coverage=coverage, status='needs_input', review_stages=[]))
        self.decision = dict(index=0, analysis_verdict='supported', action_ok=True, wording_ok=True, reason='Checked', evidence=[self.ref])

    def test_exact_quote_hash_and_forged_quote_rejection(self):
        sealed = seal_references([self.check], self.run)
        self.assertEqual(len(sealed[0]['evidence'][0]['source_sha256']), 64)
        self.assertNotIn('source_sha256', self.check['evidence'][0])
        bad = copy.deepcopy(self.check); bad['evidence'][0]['quote'] += ' invented'
        with self.assertRaisesRegex(ValueError, 'Quote does not match'):
            seal_references([bad], self.run)
        bad['evidence'][0]['line'] = True
        with self.assertRaises(ValueError): seal_references([bad], self.run)

    def test_explicit_schedule_claim_cannot_override_source(self):
        p = {'brief.md:1':dict(file='brief.md',line=1,quote='11:50–12:30 | Обед')}
        c = dict(analysis='Обед указан с 11:40 до 12:30.', evidence=list(p.values()))
        self.assertTrue(mechanical_flags(c, p))
        c['analysis'] = 'Обед указан с 11:50 до 12:30.'
        self.assertFalse(mechanical_flags(c, p))

    def test_numeric_brackets_are_not_missing_inputs(self):
        p={'brief.md:1':dict(file='brief.md',line=1,quote='Призы: [50]%, [30]%, [20]%.')}
        c=dict(status='missing_input',analysis='Доли [50], [30], [20] не заданы.',evidence=list(p.values()))
        self.assertTrue(mechanical_flags(c,p))
        c['status']='ambiguous'
        self.assertFalse(mechanical_flags(c,p))

    def test_duplicate_json_keys_are_rejected(self):
        d={k:v for k,v in self.decision.items() if k!='index'}
        raw='{"decisions":{"C000":'+json.dumps(d)+',"C000":'+json.dumps(d)+'}}'
        client=Mock();client.chat.completions.create.return_value=Mock(choices=[Mock(finish_reason='stop',message=Mock(refusal=None,content=raw))])
        with self.assertRaisesRegex(ValueError,'Duplicate JSON key'):audit_checks(client,[self.check],self.passages)

    def test_audit_rejects_duplicate_missing_or_fabricated_decisions(self):
        client = Mock()
        for decisions in ([], [dict(self.decision, evidence=['brief.md:999999'])],
                          [dict(self.decision, index=True)], [dict(self.decision, action_ok='yes')]):
            client.chat.completions.create.return_value = response({'decisions':decisions})
            with self.assertRaises(ValueError): audit_checks(client, [self.check], self.passages)
        client.chat.completions.create.return_value = response({'decisions':[self.decision, self.decision]})
        with self.assertRaises(ValueError): audit_checks(client, [self.check, self.check], self.passages)

    def test_mechanical_flag_overrides_model_acceptance(self):
        p = {'brief.md:1':dict(file='brief.md',line=1,quote='11:50–12:30 | Обед')}
        c = dict(self.check, analysis='Обед указан с 11:40 до 12:30.', evidence=list(p.values()))
        client=Mock();client.chat.completions.create.return_value=response({'decisions':[dict(self.decision,evidence=['brief.md:1'])]})
        decisions, _ = audit_checks(client,[c],p)
        self.assertEqual(decisions[0]['analysis_verdict'],'revise')
        schema = client.chat.completions.create.call_args.kwargs['response_format']['json_schema']['schema']
        pattern = schema['properties']['decisions']['properties']['C000']['properties']['evidence']['items']['pattern']
        self.assertIsNotNone(re.fullmatch(pattern, 'brief.md:1'))
        self.assertIsNone(re.fullmatch(pattern, 'brief.md:1-4'))

    def test_coverage_cannot_silently_skip_or_duplicate_aspects(self):
        coverage=[dict(aspect=a,state='reviewed',evidence=[self.ref],note='Compared sources') for a in ASPECTS]
        self.assertEqual(len(validate_coverage(coverage,self.passages)),7)
        with self.assertRaises(ValueError):validate_coverage(coverage[:-1],self.passages)
        coverage[-1]=copy.deepcopy(coverage[0])
        with self.assertRaises(ValueError):validate_coverage(coverage,self.passages)

    def test_bad_wording_withheld_without_discarding_valid_finding(self):
        c = dict(self.check, proposed_wording='Invented deadline tomorrow', target_file='brief.md')
        updated = apply_audit([c], [dict(self.decision, wording_ok=False)])[0]
        self.assertEqual(updated['analysis'], c['analysis'])
        self.assertEqual(updated['proposed_wording'], '')
        self.assertEqual(updated['semantic_status'], 'model_reviewed')
        with self.assertRaises(ValueError): apply_audit([c],[])

    def test_correction_identity_allows_fixing_false_heading_without_reordering(self):
        c=dict(self.check,requirement='Neutral corrected heading',evidence=[self.ref])
        client=Mock();client.chat.completions.create.return_value=response({'revisions':{'C000':c}})
        fixed,_=correct_checks(client,[self.check],[self.decision],self.passages,self.run)
        self.assertEqual(fixed[0]['requirement'],'Neutral corrected heading')
        client.chat.completions.create.return_value=response({'revisions':{'C001':c}})
        with self.assertRaises(ValueError):correct_checks(client,[self.check],[self.decision],self.passages,self.run)

    def test_provider_failure_remains_partial_and_never_ready(self):
        client=Mock();client.chat.completions.create.side_effect=RuntimeError('secret provider body')
        result=verify_result(client,self.result,self.run)
        self.assertEqual(result['outcome']['status'],'partial')
        self.assertFalse(result['outcome']['publication_ready'])
        self.assertEqual(result['outcome']['document_checks'][0]['status'],'unknown')
        self.assertNotIn('secret provider body',json.dumps(result))
        self.assertEqual(result['model_calls'],2)

    def test_one_correction_round_then_unresolved(self):
        d=dict(self.decision,analysis_verdict='revise',evidence=[self.passages[self.ref]])
        with patch('document_quality.audit_checks',return_value=([d],1)) as audit, patch('document_quality.correct_checks',return_value=([self.check],1)) as fix:
            result=verify_result(Mock(),self.result,self.run)
        self.assertEqual(audit.call_count,2);self.assertEqual(fix.call_count,1)
        self.assertEqual(result['model_calls'],4)
        self.assertEqual(result['outcome']['unresolved_count'],1)
        self.assertEqual(len(result['outcome']['candidate_checks']),1)

    def test_correction_failures_preserve_independently_verified_findings(self):
        original = copy.deepcopy(self.result)
        original['outcome']['document_checks'] = [self.check, dict(self.check, requirement='Disputed')]
        accepted = dict(self.decision, evidence=[self.passages[self.ref]])
        disputed = dict(accepted, index=1, analysis_verdict='revise')
        for phase in ('correction', 'correction_verification'):
            with self.subTest(phase=phase):
                audit_effect = [([accepted, disputed], 1)]
                if phase == 'correction_verification':
                    audit_effect.append(ValueError('secret provider body'))
                with patch('document_quality.audit_checks', side_effect=audit_effect), patch('document_quality.correct_checks') as fix:
                    if phase == 'correction': fix.side_effect = ValueError('secret provider body')
                    else: fix.return_value = ([dict(self.check, analysis='NOT_YET_VERIFIED')], 1)
                    result = verify_result(Mock(), original, self.run)
                outcome = result['outcome']
                self.assertEqual(outcome['status'], 'partial')
                self.assertEqual(outcome['verification_error_stage'], phase)
                self.assertEqual(outcome['unresolved_count'], 1)
                self.assertEqual(outcome['document_checks'][0]['semantic_status'], 'model_reviewed')
                self.assertEqual(outcome['document_checks'][0]['analysis'], self.check['analysis'])
                self.assertEqual(outcome['document_checks'][1]['status'], 'unknown')
                self.assertNotIn('NOT_YET_VERIFIED', json.dumps(result))
                self.assertNotIn('secret provider body', json.dumps(result))
                self.assertEqual(result['model_calls'], 3 if phase == 'correction' else 4)
                self.assertFalse(outcome['publication_ready'])

    def test_successful_report_copies_verified_facts_and_no_hidden_candidate(self):
        client=Mock();client.chat.completions.create.return_value=response({'decisions':[self.decision]})
        result=verify_result(client,self.result,self.run)
        report=report_snapshot(result,self.run)
        self.assertEqual(report['findings'][0]['analysis'],self.check['analysis'])
        self.assertEqual(report['generation'],'deterministic_snapshot')
        self.assertNotIn('candidate_checks',report)
        report['findings'][0]['analysis']='changed'
        self.assertNotEqual(result['outcome']['document_checks'][0]['analysis'],'changed')
        result['run_id']='wrong'
        with self.assertRaises(ValueError):report_snapshot(result,self.run)

    def test_task_routing_and_production_service(self):
        with patch.dict('os.environ', {'LLM_MODEL':'gpt-4.1-mini'},clear=True):
            self.assertEqual(task_model('analysis'),'gpt-5.6-terra')
            self.assertEqual(task_model('tables'),'gpt-4.1-mini')
            self.assertEqual(task_model('verification'),'gpt-5.6-terra')
            self.assertIsNone(task_model('report_facts'))
            from inbox_server import create_service
            from document_quality import review_documents_quality
            service=create_service()
            self.assertEqual(service.document_model,'gpt-5.6-terra')
            self.assertIs(service.document_reviewer,review_documents_quality)


if __name__ == '__main__':unittest.main()
