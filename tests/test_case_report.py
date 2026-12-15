"""Portable reports use checked results, exact sources and explicit incomplete states."""
import copy
import json
import threading
import time
import unittest
from html.parser import HTMLParser
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import Mock

import test_review_workflow as workflow
from case_report import assemble, render_html
from case_tools import CaseRun
from review_result import structured_result
from review_service import ReviewService
from inbox_server import Inbox


class Markup(HTMLParser):
    def __init__(self, html):
        super().__init__(); self.ids=set(); self.links=[]; self.tags=[]
        self.feed(html)
    def handle_starttag(self, tag, attrs):
        self.tags.append(tag); attrs=dict(attrs)
        if 'id' in attrs: self.ids.add(attrs['id'])
        if 'href' in attrs: self.links.append(attrs['href'])


class CaseReportTests(unittest.TestCase):
    setUp = workflow.WorkflowTests.setUp
    tearDown = workflow.WorkflowTests.tearDown
    completed = workflow.WorkflowTests.completed

    def report(self, case='volunteer_complex', service=None):
        service=service or self.service
        overview=service.overview(case)
        records=[]
        for r in overview['reviews']:
            if r['run_id']:
                job=service.jobs.get(r['run_id'])
                record=service.public_job(r['run_id'], job) if job else service.archived(r['run_id'],mask_export=False)
                records.append(copy.deepcopy(dict(record,sources_current=r['state']!='stale')))
        return assemble(CaseRun(case),'Тестовый кейс',records,overview)

    def document(self, status='needs_input', semantic='model_reviewed'):
        run=CaseRun('volunteer_complex')
        ref=dict(file='brief.md',line=1,quote=run.raw['brief.md'].decode('utf-8-sig').splitlines()[0])
        outcome=dict(status=status,document_checks=[dict(requirement='Требование',status='contradiction',
            analysis='Различие условий',action='Уточнить у организатора',question='Какой вариант верен?',
            proposed_wording='Условный текст',target_file='brief.md',semantic_status=semantic,evidence=[ref])],
            coverage={n:'read' for n in run.raw},limitations=['Только указанный объём'],export_eligible=False)
        result=dict(run_id=run.run_id,case_id=run.case_id,model='test-model',outcome=outcome,stop_reason='model_finished')
        self.service.jobs[run.run_id]=dict(run=run,created_at=time.time(),state='finished',mode='documents',stage='finished',
            events=[],result=result,decisions={},error=None)
        return self.service.jobs[run.run_id]

    def test_complete_table_report_after_restart_no_model_calls_or_writes(self):
        job=self.completed();d=job['result']['outcome']['drafts'][0]
        self.service.decide(job['run_id'],d['draft_id'],d['sha256'],'approved')
        before={str(p):(p.read_bytes(),p.stat().st_mtime_ns) for p in self.root.rglob('*') if p.is_file()}
        factory=Mock(side_effect=AssertionError('No paid calls during report export'))
        restarted=ReviewService(factory,'unused')
        report=self.report(service=restarted)
        self.assertEqual(report['counts']['draft_cells'],3)
        self.assertEqual(report['counts']['approved_drafts'],1)
        self.assertEqual(report['status'],'partial') # Documents have not run.
        self.assertEqual(report['sections'][0]['state'],'not_started')
        table=report['sections'][1]
        self.assertEqual(job['result']['outcome']['unresolved_count'], 11)
        self.assertEqual(len(table['findings']), 9)  # one repeated key and one normalization dependency
        self.assertEqual(len(table['next_steps']), 9)
        self.assertEqual(len(table['findings']), sum(report['counts'][k] for k in ('questions','missing_inputs','problems')))
        key = next(f for f in table['findings'] if f['title'].startswith('Ключ повторяется'))
        refs = [r['line'] for r in report['references'] if r['id'] in key['references']]
        self.assertEqual(sorted(refs), [14, 15])
        self.assertEqual(table['drafts'][0]['decision'],'approved')
        self.assertTrue(report['references'])
        name,raw=restarted.case_report('volunteer_complex','Тестовый кейс')
        self.assertTrue(name.endswith('.html'));self.assertIn('Принята организатором',raw.decode())
        self.assertNotIn(str(self.root),raw.decode())
        self.assertEqual(before,{str(p):(p.read_bytes(),p.stat().st_mtime_ns) for p in self.root.rglob('*') if p.is_file()})
        factory.assert_not_called()

    def test_one_issue_across_document_table_and_archive_with_all_citations(self):
        job = self.completed()
        document = self.document()
        run = document['run']
        check = document['result']['outcome']['document_checks'][0]
        def cite(name, line):
            return dict(file=name, line=line, quote=run.raw[name].decode().splitlines()[line-1])
        check.update(requirement='Уникальность volunteer_id, shift_id в assignments.csv',
                     analysis='В таблице повтор ключа.', evidence=[cite('brief.md', 1), cite('assignments.csv', 14)])
        self.service.persist(run.run_id)
        service = ReviewService(Mock(side_effect=AssertionError('No model')), 'unused')
        overview = service.overview(run.case_id)
        report = self.report(service=service)
        self.assertEqual(report['counts'], overview['counts'])
        self.assertEqual(len(overview['findings']), 9)
        self.assertEqual(len(overview['next_steps']), 9)
        self.assertEqual(sum(len(s['next_steps']) for s in report['sections']), 9)
        merged = report['sections'][0]['findings'][0]
        self.assertEqual(merged['checks'], ['documents','tables'])
        self.assertEqual({(r['file'],r['line']) for r in report['references'] if r['id'] in merged['references']},
                         {('brief.md',1), ('assignments.csv',14), ('assignments.csv',15)})
        self.assertNotIn('Ключ повторяется в целевой таблице', render_html(report))
        self.assertEqual(len(service.get(job['run_id'])['result']['outcome']['recommendations']), 11)

    def test_document_quotes_questions_proposals_and_coverage(self):
        self.document();report=self.report();section=report['sections'][0]
        self.assertEqual(report['counts']['problems'],1)
        self.assertEqual(section['findings'][0]['question'],'Какой вариант верен?')
        self.assertEqual(section['findings'][0]['proposal'],'Условный текст')
        self.assertEqual(section['coverage']['brief.md'],'read')
        html=render_html(report)
        self.assertIn('Предложение формулировки — не применено',html)
        self.assertIn(report['references'][0]['sha256'],html)
        markup=Markup(html)
        self.assertTrue(all(link.startswith('#') and link[1:] in markup.ids for link in markup.links))

    def test_html_escapes_untrusted_name_prose_and_citations(self):
        job=self.document();check=job['result']['outcome']['document_checks'][0]
        check.update(requirement='<script>alert(1)</script>',analysis='<img src=x onerror=alert(1)>')
        report=self.report();report['name']='<iframe src="https://example.org">'
        html=render_html(report);markup=Markup(html)
        self.assertNotIn('script',markup.tags);self.assertNotIn('iframe',markup.tags);self.assertNotIn('img',markup.tags)
        self.assertIn('&lt;script&gt;',html)
        self.assertIn("default-src 'none'",html)
        self.assertTrue(all(link.startswith('#') for link in markup.links))

    def test_partial_and_unverified_claims_never_become_confirmed_counts(self):
        job=self.document(semantic='unresolved')
        check=job['result']['outcome']['document_checks'][0]
        check.update(analysis='UNVERIFIED_ASSERTION',proposed_wording='UNVERIFIED_PROPOSAL')
        report=self.report();html=render_html(report)
        self.assertEqual(report['counts']['problems'],0)
        self.assertEqual(report['sections'][0]['state'],'partial')
        self.assertIn('Предварительные результаты',html)
        self.assertNotIn('UNVERIFIED_ASSERTION',html);self.assertNotIn('UNVERIFIED_PROPOSAL',html)
        self.assertEqual(report['counts']['questions'],1)
        self.assertEqual(report['pending_review_count'],1)
        self.assertIsNone(report['metrics']['problems']['value'])
        self.assertIn('Выводов на ручной проверке: 1',html)
        self.assertIn('<td>Проблемы и противоречия</td><td>—</td>',html)
        job['result']['outcome']['status']='partial'
        check['semantic_status']='model_reviewed'
        self.assertEqual(self.report()['counts']['problems'],1)
        self.assertEqual(self.report()['metrics']['problems'],dict(value=1,state='incomplete'))

    def test_wrong_citation_withholds_the_section(self):
        job=self.document()
        job['result']['outcome']['document_checks'][0]['evidence'][0]['quote']='FABRICATED_QUOTE'
        report=self.report()
        self.assertEqual(report['sections'][0]['state'],'invalid')
        self.assertEqual(report['counts']['problems'],0)
        self.assertEqual(report['references'],[])
        self.assertNotIn('FABRICATED_QUOTE',render_html(report))

    def test_wrong_reference_hash_and_missing_coverage_are_not_complete(self):
        job=self.document()
        ref=job['result']['outcome']['document_checks'][0]['evidence'][0]
        ref['source_sha256']='0'*64
        self.assertEqual(self.report()['sections'][0]['state'],'invalid')
        del ref['source_sha256']
        job['result']['outcome']['coverage']={}
        report=self.report()
        self.assertEqual(report['sections'][0]['state'],'partial')
        self.assertEqual(report['counts']['problems'],1)
        self.assertFalse(report['counts_complete'])

    def test_stale_materials_hide_previous_findings_and_changes(self):
        self.completed();self.document()
        path=self.root/'cases/volunteer_complex/brief.md'
        path.write_text(path.read_text()+'\nChanged\n')
        report=self.report()
        self.assertTrue(all(s['state']=='stale' for s in report['sections']))
        self.assertEqual(sum(report['counts'].values()),0)
        self.assertEqual(report['references'],[])

    def test_newest_failed_attempt_is_not_replaced_by_old_success(self):
        job=self.completed();old=self.service.jobs[job['run_id']]
        run=CaseRun('volunteer_complex')
        self.service.jobs[run.run_id]=dict(run=run,created_at=old['created_at']+1,mode='tables',state='failed',
            stage='failed',events=[],result=None,decisions={},error='ExampleError')
        report=self.report()
        self.assertEqual(report['sections'][1]['run_id'],run.run_id)
        self.assertEqual(report['sections'][1]['state'],'failed')
        self.assertEqual(report['counts']['draft_cells'],0)
        self.assertEqual(len(report['history']),2)

    def test_tampered_csv_and_decision_hash_cannot_claim_approval(self):
        job=self.completed();draft=job['result']['outcome']['drafts'][0]
        self.service.jobs[job['run_id']]['decisions'][draft['draft_id']]={'decision':'approved','sha256':'0'*64}
        report=self.report()
        self.assertEqual(report['counts']['approved_drafts'],0)
        self.assertEqual(report['sections'][1]['drafts'][0]['decision'],'pending')
        (self.root/draft['path']).write_bytes(b'tampered')
        report=self.report()
        self.assertEqual(report['sections'][1]['state'],'invalid')
        self.assertEqual(report['counts']['draft_cells'],0)

    def test_empty_case_is_explicitly_unchecked(self):
        report=self.report()
        self.assertEqual(report['status'],'not_started')
        self.assertFalse(report['publication_ready'])
        self.assertEqual(sum(report['counts'].values()),0)
        self.assertIn('Не запускалась',render_html(report))

    def test_baseline_without_csv_repairs_is_replayed(self):
        run=CaseRun('attendance_demo')
        args=dict(case_id=run.case_id,train_id='train.csv',validation_id='validation.csv',target='attended',metric='accuracy')
        result=run.run_baseline('train.csv','validation.csv','attended','accuracy')
        run.trace=[dict(tool='run_baseline',arguments=args,result=result)]
        outcome=structured_result(run,'model_finished')
        self.service.jobs[run.run_id]=dict(run=run,created_at=time.time(),mode='tables',state='finished',stage='finished',
            events=[],decisions={},error=None,result=dict(run_id=run.run_id,case_id=run.case_id,model='test',stop_reason='model_finished',trace=run.trace,outcome=outcome))
        report=self.report('attendance_demo')
        self.assertEqual(report['sections'][1]['baseline']['accuracy'],.75)
        self.assertEqual(report['counts']['draft_cells'],0)

    def test_spread_references_are_included(self):
        run=CaseRun('bondscope');quote=run.raw['rubric.md'].decode().splitlines()[6]
        self.service.record_spread(run,dict(status='confirmed',finding='Спреду нужны котировки',impact='Критерий невыполним',next_action='Запросить данные',evidence=[dict(file='rubric.md',line=7,quote=quote)]),'test')
        report=self.report('bondscope')
        self.assertEqual(report['counts']['missing_inputs'],1)
        self.assertEqual(report['sections'][-1]['findings'][0]['action'],'Запросить данные')
        self.assertEqual(report['references'][0]['line'],7)

    def test_http_download_and_invalid_case(self):
        self.document()
        class QuietInbox(Inbox):
            def log_message(self,*args): pass
        server=ThreadingHTTPServer(('127.0.0.1',0),QuietInbox);server.reviews=self.service
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        try:
            conn=HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            conn.request('GET','/api/report/download?case=volunteer_complex')
            response=conn.getresponse();raw=response.read()
            self.assertEqual(response.status,200)
            self.assertEqual(response.getheader('Content-Type'),'text/html; charset=utf-8')
            self.assertIn('attachment',response.getheader('Content-Disposition'))
            self.assertEqual(response.getheader('Content-Length'),str(len(raw)))
            self.assertIn('Цитаты и исходные строки',raw.decode());conn.close()
            conn=HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            conn.request('GET','/api/report/download?case=../../outside')
            response=conn.getresponse();response.read();self.assertEqual(response.status,400);conn.close()
        finally:
            server.shutdown();server.server_close();worker.join()


if __name__=='__main__': unittest.main()
