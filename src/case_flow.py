"""One review per click. SQLite stores control state; review archives store evidence."""
import json
import sqlite3
import threading
import time
import uuid
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import StateGraph, START, END
from langgraph.types import Command, interrupt

import bondscope
from case_tools import CaseRun, fingerprint
from mapping_proposal import propose
from reconciliation_config import canonical, digest, atomic_write


class FlowState(TypedDict, total=False):
    goal: str
    case_id: str
    flow_id: str
    version: str
    repairs: bool
    focused_retry: bool
    retry_from: str | None
    balance_exhausted: bool
    plan: list
    runs: dict
    skipped: list
    suggestion: dict | None
    steps: list


def version(run):
    return digest(canonical([run.profile, {n: fingerprint(raw) for n, raw in run.raw.items()}]))


def check_version(state):
    snapshot = CaseRun(state['case_id'])
    if version(snapshot) != state['version']:
        raise ValueError('Материалы изменились. Начните новую проверку.')
    return snapshot


def trace(state, stage, **fields):
    return state.get('steps', []) + [{'stage': stage, 'at': time.time(), **fields}]


class CaseFlow:
    def __init__(self, reviews):
        self.reviews = reviews
        self.root = bondscope.ROOT / '.private' / 'flows'
        database = self.root / 'checkpoints.sqlite'
        if database.resolve() != database:
            raise ValueError('Unsafe checkpoint path')
        self.root.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(database, check_same_thread=False)
        self.live = {}
        graph = StateGraph(FlowState)
        graph.add_node('plan_review', self.plan_review)
        graph.add_node('permission', self.permission)
        for mode in ('documents', 'tables', 'spread'):
            graph.add_node(mode, self.node(mode))
        graph.add_node('finish', self.finish)
        graph.add_edge(START, 'plan_review')
        for node in ('plan_review', 'permission', 'documents', 'tables', 'spread'):
            graph.add_conditional_edges(node, self.route, ['permission', 'documents', 'tables', 'spread', 'finish'])
        graph.add_edge('finish', END)
        self.graph = graph.compile(checkpointer=SqliteSaver(self.connection))

    @staticmethod
    def route(state):
        if state.get('suggestion'):
            return 'permission'
        return next((mode for mode in state['plan'] if mode not in state['runs']), 'finish')

    def plan_review(self, state):
        run = check_version(state)
        plan, skipped, suggestion = ['documents'], [], None
        if run.profile or run.baseline:
            plan.append('tables')
        elif sum(n.lower().endswith('.csv') for n in run.raw) >= 2:
            suggestion = propose(run)
            if not suggestion:
                skipped.append('tables')
        from reconciliation_config import fixed_profile
        if run.spread or fixed_profile(bondscope.ROOT, run.case_id) == 'bondscope':
            plan.append('spread')
        retry_from = None
        if state.get('focused_retry') and not suggestion:
            overview = self.reviews.overview(run.case_id)
            todo = []
            for mode in plan:
                row = next((r for r in overview['reviews'] if r['mode'] == mode), None)
                if row and row['state'] == 'finished' and row['status'] in ('checked', 'needs_input'):
                    if mode != 'tables' or not run.profile:
                        continue
                    last = self.reviews.get(row['run_id'])['result'] or {}
                    if last.get('allow_repairs') is state['repairs']:
                        continue
                if mode == 'documents' and row and row['state'] == 'finished' and row['status'] == 'partial':
                    previous = self.reviews.get(row['run_id'])['result'] or {}
                    if (previous.get('strategy') in ('analysis_then_grounding', 'focused_recheck') and
                            previous['outcome'].get('unresolved_count')):
                        retry_from = row['run_id']
                todo.append(mode)
            if todo:
                plan = todo
        return {'plan': plan, 'suggestion': suggestion, 'skipped': skipped, 'retry_from':retry_from,
                'steps': trace(state, 'inventory', goal=state['goal'], files=list(run.raw), plan=plan, csv_profiles=run.csv_profiles,
                               focused_retry=state['focused_retry'], repairs=state['repairs'], skipped=skipped)}

    def permission(self, state):
        proposal = state['suggestion']
        decision = interrupt({'proposal': proposal})
        check_version(state)
        if decision == 'skip':
            return {'skipped': ['tables'], 'suggestion': None, 'steps': trace(state, 'skip_mapping')}
        if decision != proposal['preview_id']:
            raise ValueError('Unexpected confirmation')
        self.reviews.configure({'configuration': proposal['configuration'], 'preview_id': decision,
                                'confirmed_authority': True}, owner=state['flow_id'])
        # Keep the same order as an already configured case. A provider
        # failure on an optional criterion must not suppress independent work.
        plan = [*state['plan']]
        plan.insert(plan.index('spread') if 'spread' in plan else len(plan), 'tables')
        return {'plan': plan, 'suggestion': None,
                'version': version(CaseRun(state['case_id'])),
                'steps': trace(state, 'confirm_mapping', rule=proposal['configuration'], evidence=proposal['evidence'])}

    def node(self, mode):
        def execute(state):
            snapshot = check_version(state)
            self.update(state, mode)
            if state.get('balance_exhausted'):
                # Supersede any earlier success without making a new API call.
                self.reviews.failed_attempt(snapshot, mode, 'balance_exhausted')
                return {'runs': {**state['runs'], mode: snapshot.run_id},
                        'skipped': [*state['skipped'], mode],
                        'steps': trace(state, mode, run_id=snapshot.run_id, status='skipped',
                                       stop_reason='balance_exhausted')}
            if mode == 'spread':
                rid, _ = self.reviews.run_spread(snapshot.case_id, owner=state['flow_id'])
            else:
                rid = self.reviews.start(state['case_id'], mode=mode, owner=state['flow_id'],
                                         retry_from=state.get('retry_from') if mode == 'documents' else None,
                                         allow_repairs=mode == 'tables' and state['repairs'] and bool(snapshot.profile))
                self.update(state, mode, rid)
                while True:
                    with self.reviews.lock:
                        job = self.reviews.jobs[rid]
                        if job['state'] != 'running':
                            break
                    time.sleep(.15)
            check_version(state)
            job = self.reviews.get(rid)
            status = ((job.get('result') or {}).get('outcome') or {}).get('status', 'failed')
            exhausted = job.get('error') == 'balance_exhausted'
            return {'runs': {**state['runs'], mode: rid}, 'balance_exhausted': exhausted,
                    'steps': trace(state, mode, run_id=rid, status=status,
                                   **({'stop_reason': 'balance_exhausted'} if exhausted else {}))}
        return execute

    def finish(self, state):
        check_version(state)
        overview = self.reviews.overview(state['case_id'])
        return {'steps': trace(state, 'finish', skipped=state['skipped'], status=overview['status'],
                               stop_reason='balance_exhausted' if state.get('balance_exhausted') else
                               'incomplete' if state['skipped'] or not overview['counts_complete'] else 'plan_completed')}

    def update(self, state, stage, rid=None):
        with self.reviews.lock:
            self.live[state['case_id']] = {**state, 'state': 'running', 'stage': stage, 'current_run': rid}

    @staticmethod
    def config(fid):
        return {'configurable': {'thread_id': fid}}

    def status(self, case_id):
        bondscope.list_materials(case_id)
        with self.reviews.lock:
            if case_id in self.live:
                current = dict(self.live[case_id])
                if current.get('current_run'):
                    job = self.reviews.jobs[current['current_run']]
                    current.update(detail=job['stage'], event_count=len(job['events']))
                return current
            path = self.root / (case_id + '.json')
            if not path.is_file() or path.resolve() != path:
                return {'state': 'idle'}
            info = json.loads(path.read_text())
            snap = self.graph.get_state(self.config(info['flow_id']))
            if not snap.values or snap.values.get('case_id') != case_id:
                return {**info, 'state': 'failed'}
            status = 'waiting' if snap.interrupts else 'failed' if snap.next else 'finished'
            if snap.values['version'] != version(CaseRun(case_id)):
                status = 'stale'
            return {**snap.values, 'state': status}

    def start(self, case_id, allow_repairs, focused_retry=False):
        if type(allow_repairs) is not bool or type(focused_retry) is not bool:
            raise ValueError('Выберите режим проверки.')
        run = CaseRun(case_id)
        data = FlowState(goal='Проверить материалы и подготовить разрешённые правки' if allow_repairs
                         else 'Проверить материалы без исправлений', case_id=case_id, flow_id=uuid.uuid4().hex, repairs=allow_repairs,
                         version=version(run), steps=[], runs={}, plan=[], skipped=[], focused_retry=focused_retry)
        return self.launch(data, data)

    def resume(self, case_id, flow_id, decision):
        with self.reviews.lock:
            state = self.status(case_id)
            if (state['state'] != 'waiting' or state['flow_id'] != flow_id or
                    decision not in ('skip', state['suggestion']['preview_id'])):
                raise ValueError('Это предложение уже недействительно. Обновите кейс.')
            return self.launch(state, Command(resume=decision))

    def launch(self, data, value):
        with self.reviews.lock:
            self.reviews.check_owner(None)
            if any(j['state'] == 'running' for j in self.reviews.jobs.values()):
                raise ValueError('Другая проверка ещё выполняется.')
            fid, case = data['flow_id'], data['case_id']
            path = self.root / (case + '.json')
            if path.resolve() != path:
                raise ValueError('Unsafe flow path')
            atomic_write(path, canonical({'flow_id': fid}))
            self.reviews.flow_owner = fid
            self.reviews.flow_case = case
            self.update(data, 'planning' if isinstance(value, dict) else 'configuring')
            threading.Thread(target=self.worker, args=(case, fid, value), daemon=True).start()
            return {'flow_id': fid}

    def worker(self, case, fid, value):
        try:
            self.graph.invoke(value, self.config(fid))
            with self.reviews.lock:
                self.live.pop(case, None)
        except Exception as exc:
            with self.reviews.lock:
                self.live[case].update(state='failed', error=type(exc).__name__, current_run=None)
        finally:
            with self.reviews.lock:
                self.reviews.flow_owner = None
                self.reviews.flow_case = None
