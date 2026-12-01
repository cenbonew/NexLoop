"""A synthetic four-file S9 chain, consumed by the normal offline entry."""
import hashlib
import io
import json

from pathlib import Path
from types import SimpleNamespace
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/acceptance"))

from nx043_stage import CHAIN, decide, main, save_state
from s6_common import CONFIG_SCHEMA, RESULT_SCHEMA, Result


@pytest.mark.parametrize('fault', [None, 'missing_guard', 'wrong_release', 'zero_decisions', 'early_end', 'missing_scope',
                                   'sent', 'legacy_sent', 'partial_unsent', 'boolean_count', 'early_stop', 'other_batch', 'failed_part'])
def test_incomplete_shadow_observation_never_passes_merge(tmp_path, fault):
    cfg = dict(schema=CONFIG_SCHEMA, release='fixture', executor='fixture', tenant_id='tenant-demo',
               results_dir=str(tmp_path))
    config = tmp_path / 'config'
    config.write_text(json.dumps(cfg))
    config.chmod(0o600)
    state = dict(run='abcdefgh', ends_at='2026-01-01T00:00:00Z', shadow_world='shadow:fixture',
                 experiments={'shadow':'fixture'},strategies={'candidate':{'strategy_id':'candidate','version':1}})
    save_state(cfg, state)
    binding = hashlib.sha256(json.dumps([cfg['tenant_id'], state['shadow_world'], state['experiments']['shadow'],
        state['strategies']['candidate'], state['ends_at']],sort_keys=True).encode()).hexdigest()
    names = [['real_side_quiet','real_digest_before'],['shadow_events_copied'],['shadow_decisions_recorded'],
             ['guard_stops_at_the_end','shadow_sends_nothing','shadow_decisions_landed',
              'real_dispatch_switches_unchanged','real_alerts_in_window','real_side_unchanged']]
    batch = {'batch_sha': 'a' * 64}
    values = {
        'real_side_quiet': ({'quiet': True}, {}),
        'real_digest_before': ({'tables': 1}, {'digests': {'fixture': 'c'*32}, 'switches': 'd'*32, 'taken_at': state['ends_at']}),
        'shadow_events_copied': ({'copied': 1}, batch),
        'shadow_decisions_recorded': ({'decisions': 1, 'sent': 0}, {**batch, 'explicit_unsent': 1}),
        'guard_stops_at_the_end': ({'stopped_by_guard': True, 'reason': 'guardrail: ended'}, {'recorded_at': state['ends_at']}),
        'shadow_sends_nothing': ({'real_sends': 0, 'stand_in_intents': 'none'}, {}),
        'shadow_decisions_landed': ({'decisions': 'some', 'matches_decide': True, 'stand_in_only': True}, {**batch, 'landed': 1}),
        'real_dispatch_switches_unchanged': ({'unchanged': True}, {}),
        'real_alerts_in_window': ({'rules': []}, {}),
        'real_side_unchanged': ({'tables': 1, 'changed': []}, {}),
    }
    args = ['merge','--config',str(config)]
    for i, part in enumerate(CHAIN):
        steps = [dict(name=n, passed=True, observed=values[n][0], evidence=dict(values[n][1])) for n in names[i]]
        doc = dict(schema=RESULT_SCHEMA,check=part,dry_run=False,world='simulation',release='fixture',
                   passed=True,run_nonce=state['run'],steps=steps,blocked=[],shadow_binding=binding,
                   executed_at=f'2026-01-01T00:00:0{i}+00:00')
        if i==3:
            if fault in ('sent', 'failed_part'):
                steps[1]['observed']['real_sends'] = 1
                if fault == 'failed_part':
                    steps[1]['passed'] = doc['passed'] = False
            if fault == 'early_stop':
                steps[0]['evidence']['recorded_at'] = '2025-12-31T23:59:59Z'
            if fault == 'other_batch':
                steps[2]['evidence']['batch_sha'] = 'b' * 64
            if fault=='missing_guard':
                steps.pop(0)
            if fault=='wrong_release':
                doc['release']='other'
            if fault=='missing_scope':
                del doc['shadow_binding']
        if fault=='early_end':
            doc['executed_at']=f'2025-12-31T23:59:0{i}+00:00'
        if i == 2 and fault == 'legacy_sent':
            del steps[0]['evidence']['explicit_unsent']
        if i == 2 and fault in ('partial_unsent', 'boolean_count'):
            steps[0]['evidence']['explicit_unsent'] = 0 if fault == 'partial_unsent' else True
        if i==2 and fault=='zero_decisions':
            steps[0]['observed']['decisions']=0
        path=tmp_path / part
        path.write_text(json.dumps(doc))
        args.extend(['--from',str(path)])
    expected = 0 if fault is None else 1 if fault == 'failed_part' else 2
    assert main(args, out=io.StringIO()) == expected


@pytest.mark.parametrize('reply', [{}, {'sent': None}, {'sent': 0}, {'sent': ''}, None, {'sent': True}, {'sent': False}])
def test_decide_needs_an_explicit_boolean_for_every_reply(tmp_path, reply):
    config = {'results_dir': str(tmp_path)}
    save_state(config, {'run': 'abcdefgh', 'shadow_world': 'shadow:fixture', 'strategies': {'candidate': {}}})
    path = tmp_path / 'nx043-shadow-keys.json'
    path.write_text(json.dumps({'run_nonce': 'abcdefgh', 'keys': ['a' * 64, 'b' * 64]}))
    path.chmod(0o600)
    responses = iter([{'sent': False}, reply])
    result = Result('decide', [], config)
    decide(SimpleNamespace(decide=lambda *args: next(responses)), config, result)
    step, = result.steps
    flag = reply.get('sent') if isinstance(reply, dict) else None
    assert step['passed'] is (flag is False)
    assert step['observed']['sent'] == (int(flag) if type(flag) is bool else None)
    assert step['evidence']['explicit_unsent'] == 1 + (flag is False)
