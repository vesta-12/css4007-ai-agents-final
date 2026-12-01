import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from document_facts import document_facts


class DocumentFactTests(unittest.TestCase):
    def facts(self, lines):
        return document_facts({f'brief.md:{i}': {'file':'brief.md', 'line':i, 'quote':line} for i,line in enumerate(lines,1)})

    def test_overlap_is_calculated_without_calling_it_a_defect(self):
        facts = self.facts(['11:50–12:30 | Lunch', '12:20–15:20 | Build', '15:20–17:00 | Pitch'])
        self.assertEqual([x['minutes'] for x in facts['overlaps']], [10])
        self.assertEqual(facts['schedule_intervals'][1]['duration_minutes'],180)
        self.assertEqual(facts['overlaps'][0]['sources'], ['brief.md:1','brief.md:2'])
        self.assertNotIn('issue_count', facts)

    def test_separate_tables_are_not_compared_and_links_are_not_placeholders(self):
        facts = self.facts(['10:00–11:00 | Day one', 'Day two', '10:00–11:00 | Day two', '[date](https://example.com)'])
        self.assertEqual(facts['overlaps'],[])
        self.assertEqual(facts['unresolved_placeholders'],[])

    def test_numbers_in_brackets_remain_numbers(self):
        facts = self.facts(['[50]% + [30]% + [20]%', 'Within [3] working days', '[дата], [время]'])
        self.assertEqual([x['numeric_value'] for x in facts['numeric_brackets']],[50,30,20,3])
        self.assertEqual(len(facts['unresolved_placeholders']),2)

    def test_score_total_and_overnight_ambiguity(self):
        facts = self.facts(['№ | Criterion | Points','1 | First | 30','2 | Second | 70',' | Total | 100', '23:00–01:00 | Overnight'])
        self.assertEqual(facts['score_totals'][0]['sum'],100)
        self.assertEqual(facts['schedule_intervals'],[])
