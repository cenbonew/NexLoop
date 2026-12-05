"""Three helpers put a SQL function name (or call) into the statement text. Every caller passes a literal, so nothing reaches them
from a request today; the helper itself now refuses any other name before a connection is taken, as context_artifacts.v6_call
does. No PostgreSQL: the pool is a stand-in that records the statement."""
import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from nexloop_eios import candidate_merge, recall, role_context_artifacts

HOSTILE = ['nexloop_recall_gates(); drop table x; --', 'pg_sleep', 'nexloop_recall_', 'NEXLOOP_RECALL_GATES', 'nexloop_recall_gates ', '', None]
SOURCE = Path(recall.__file__).parent


class Pool:
    """Stands in for the psycopg pool: connection() and transaction() are context managers, execute() records and answers one row."""
    def __init__(self):
        self.statements = []
        self.taken = 0

    def connection(self):
        self.taken += 1
        return self

    def transaction(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return False

    def execute(self, statement, parameters=()):
        self.statements.append((statement, tuple(parameters)))
        return SimpleNamespace(fetchone=lambda: ('answer',))


SESSION = SimpleNamespace(token_digest='digest', world='real')


def literal_first_arguments(module, attribute):
    """The first argument of every `<something>.<attribute>(...)` call in the module; fails if one is not a string literal."""
    found = []
    for node in ast.walk(ast.parse((SOURCE / module).read_text())):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == attribute:
            assert isinstance(node.args[0], ast.Constant) and type(node.args[0].value) is str, f'{module}:{node.lineno} is not a literal'
            found.append(node.args[0].value)
    return found


@pytest.mark.parametrize('name', HOSTILE)
def test_recall_refuses_other_names_before_taking_a_connection(name):
    pool = Pool()
    with pytest.raises(ValueError):
        recall._Database(pool, SESSION).call(name, 'argument')
    assert pool.taken == 0


def test_recall_accepts_every_name_its_own_callers_use(monkeypatch):
    monkeypatch.setattr(recall, 'verify_application_role', lambda connection: None)
    names = [n for n in literal_first_arguments('recall.py', 'call') if n.startswith('nexloop_')]
    assert len(set(names)) >= 12
    for name in set(names):
        pool = Pool()
        assert recall._Database(pool, SESSION).call(name, 'argument') == 'answer'
        assert pool.statements == [(f'select control.{name}(%s,%s,%s)', ('digest', 'real', 'argument'))]


@pytest.mark.parametrize('name', ['nexloop_read_review_queue(); drop table x; --', 'pg_sleep', 'nexloop_', 'Nexloop_review_decide', '', None])
def test_review_queue_reader_refuses_other_names_before_signing_or_connecting(name):
    reader = object.__new__(candidate_merge.ReviewQueueReader)  # no attribute is set: reaching the signer or the pool would be an AttributeError
    with pytest.raises(ValueError):
        reader._call(name, {})


def test_review_queue_reader_and_its_subclasses_pass_only_names_the_check_accepts(monkeypatch):
    # ReviewDecisionPort (review_actions) and SchemaPublicationPort (schema_publication) inherit _call
    names = {n for module in ('candidate_merge.py', 'review_actions.py', 'schema_publication.py') for n in literal_first_arguments(module, '_call')}
    assert {'nexloop_read_review_queue', 'nexloop_review_decide', 'nexloop_schema_proposal_publish'} <= names and len(names) >= 11
    monkeypatch.setattr(candidate_merge, 'verify_application_role', lambda connection: None)
    for name in names:
        reader = object.__new__(candidate_merge.ReviewQueueReader)
        reader.pool, reader.session = Pool(), SESSION
        monkeypatch.setattr(reader, '_claims', lambda body, protocol: ('text', 'signature'), raising=False)
        assert reader._call(name, {'limit': 1}) == 'answer'
        ((statement, parameters),) = reader.pool.statements
        assert statement == f'select authz.{name}(%s,%s,%s,%s,%s)' and parameters[:4] == ('digest', 'real', 'text', 'signature')


@pytest.mark.parametrize('call', ['authz.nexloop_context_outreach(%s,%s,%s,%s); drop table x; --', 'authz.nexloop_context_operator_persona(%s,%s)',
                                  'pg_sleep(%s,%s,%s)', ''])
def test_role_section_refuses_other_calls_before_taking_a_connection(call):
    producer = object.__new__(role_context_artifacts.RoleContextV6ArtifactProducer)
    producer.pool = Pool()
    with pytest.raises(ValueError):
        producer._role_section(call, 'consumer')
    assert producer.pool.taken == 0


def test_role_section_accepts_every_call_its_own_callers_use(monkeypatch):
    import nexloop_eios.assembly
    monkeypatch.setattr(nexloop_eios.assembly, 'verify_application_role', lambda connection: None)
    calls = literal_first_arguments('role_context_artifacts.py', '_role_section')
    assert len(calls) == 3
    for call in calls:
        producer = object.__new__(role_context_artifacts.RoleContextV6ArtifactProducer)
        producer.pool, producer.session = Pool(), SESSION
        arguments = ['a'] * (call.count('%s') - 2)
        assert producer._role_section(call, *arguments) == 'answer'
        assert producer.pool.statements == [('select ' + call, ('digest', 'real', *arguments))]
