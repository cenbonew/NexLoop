"""NX-030 pure checks: the shipped alert rules (D3) and the text export renderer (D1); no database."""
import json
from pathlib import Path

from nexloop_eios.observability import load_rules, main, render_prometheus

RULES = Path(__file__).resolve().parents[1] / 'deploy/configuration/alert-rules.v1.json'


def test_shipped_rules_cover_the_design_thresholds():
    rules = {r['rule_id']: r for r in load_rules(RULES)['rules']}
    assert rules['unknown_oldest']['threshold'] == 900 and rules['unknown_oldest_escalated']['threshold'] == 7200
    assert rules['guard_timeout_rate']['threshold'] == 0.01 and rules['connections_high']['threshold'] == 50
    assert rules['backup_age']['threshold'] == 26 * 3600 and rules['pool_waiting']['for_seconds'] == 300
    assert {r['severity'] for r in rules.values()} == {'warning', 'critical'}


def test_cli_check_and_render_only_numbers(capsys):
    assert main(['rules', '--manifest', str(RULES), '--check']) == 0
    assert json.loads(capsys.readouterr().out)['valid'] is True
    text = render_prometheus([{'tenant_id': 't', 'world': 'real', 'refusals': {'last_5m': {'NXB01': 2}}, 'guard': {'status': 'unavailable'},
                               'cost': {'budgets': {'model': {'limit': '10.00', 'consumed': '2.50', 'unit': 'CNY', 'ratio': 0.25}}}}])
    assert 'nexloop_refusals_last_5m{key="NXB01",tenant="t",world="real"} 2' in text
    assert 'nexloop_cost_budgets_consumed{key="model",tenant="t",world="real"} 2.5' in text
    assert 'CNY' not in text and 'unavailable' not in text


def test_v41_adds_the_synthetic_queue_age_rule():
    from test_relay_reply_alert_pg import covered

    previous = load_rules(RULES.with_name('alert-rules.v40.json'))
    current = load_rules(RULES.with_name('alert-rules.v41.json'))
    assert current['version'] == 41 and current['rules'][:-1] == previous['rules']
    rule = current['rules'][-1]
    assert (rule['rule_id'], rule['metric'], rule['condition'], rule['threshold'], rule['for_seconds']) == (
        'synthetic_queue_stalled', 'queues.synthetic.oldest_pending_seconds', 'gt', 600, 0)
    for queues in ({}, {'operations': {'oldest_pending_seconds': 900}}, {'synthetic': {'oldest_pending_seconds': None}}):
        assert covered({'rules': [rule]}, {'queues': queues}) == (0, 1)
    assert covered({'rules': [rule]}, {'queues': {'synthetic': {'oldest_pending_seconds': 601}}}) == (1, 1)


def test_v42_splits_machine_denials_and_preserves_other_rules():
    previous = load_rules(RULES.with_name('alert-rules.v41.json'))
    current = load_rules(RULES.with_name('alert-rules.v42.json'))
    assert current['version'] == 42
    updated = next(rule for rule in current['rules'] if rule['rule_id'] == 'machine_key_denials')
    assert current['rules'][:-1] == [
        {**rule, 'purpose': updated['purpose']} if rule['rule_id'] == updated['rule_id'] else rule
        for rule in previous['rules']
    ]
    new = current['rules'][-1]
    assert new == {**updated, 'rule_id': 'machine_unknown_prefix_denials',
                   'metric': 'machine_access.unknown_prefix_denied_24h', 'purpose': new['purpose']}
