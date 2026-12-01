import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'scripts')]
from benchmark_documents import usage_cost
from case_tools import CaseRun
from document_review_direct import review_documents_direct


class DocumentBenchmarkTests(unittest.TestCase):
    def test_cache_writes_and_reasoning_are_not_double_counted(self):
        responses = [{'usage': {'prompt_tokens': 1000, 'completion_tokens': 100,
            'prompt_tokens_details': {'cached_tokens': 400, 'cache_write_tokens': 300},
            'completion_tokens_details': {'reasoning_tokens': 40}}}]
        cost = usage_cost(responses, 'gpt-5.6-luna')
        self.assertAlmostEqual(cost['estimated_usd'], 0.000263)
        self.assertAlmostEqual(usage_cost(responses, 'gpt-5.6-terra')['estimated_usd'], 0.00263)
        self.assertEqual(cost['reasoning_tokens'], 40)
        self.assertIsNone(usage_cost([{}], 'gpt-5.6-luna')['estimated_usd'])

    def response(self, reference='brief.md:1'):
        check = dict(category='requirement', requirement='Fixture', status='supported', analysis='Fixture text',
                     evidence=[reference], missing_materials=[], action='No change', question='', proposed_wording='', target_file=None)
        return Mock(choices=[Mock(finish_reason='stop', message=Mock(refusal=None, content=json.dumps({'checks':[check],'unique_constraints':[]})))])

    def test_single_pass_preserves_sources_and_does_not_approve_publication(self):
        run = CaseRun('shift_planner_control'); client = Mock()
        client.chat.completions.create.return_value = self.response()
        result = review_documents_direct(client, 'gpt-5.6-terra', run)
        self.assertEqual(result['model_calls'], 1)
        self.assertFalse(result['outcome']['publication_ready'])
        self.assertFalse(result['outcome']['document_checks'][0]['applied'])
        run.check_sources()

    def test_invalid_citation_retries_once_then_fails(self):
        run = CaseRun('shift_planner_control'); client = Mock()
        client.chat.completions.create.return_value = self.response('brief.md:999999')
        with self.assertRaisesRegex(ValueError, 'Invalid evidence reference'):
            review_documents_direct(client, 'gpt-5.6-luna', run)
        self.assertEqual(client.chat.completions.create.call_count, 2)
