"""PG template setup failure: no leaked nexloop-pg-template-* root, and the failure is cached (no second build)."""
import pathlib
import tempfile

import pytest

import conftest


class _StartRefused(Exception):
    pass


def _templates():
    return {p.name for p in pathlib.Path(tempfile.gettempdir()).glob('nexloop-pg-template-*')}


def test_a_failed_start_leaves_no_template_root_and_is_not_retried(monkeypatch):
    bindir = pathlib.Path(conftest.os.environ.get('NEXLOOP_TEST_PG_BIN', conftest.DEFAULT_PG_BIN))
    if not (bindir / 'initdb').exists():
        raise RuntimeError('PostgreSQL required: set NEXLOOP_TEST_PG_BIN')
    monkeypatch.setattr(conftest, '_TEMPLATE', {})
    calls = []

    def refuse(*args):
        calls.append(args)
        raise _StartRefused('pg_ctl start refused')
    monkeypatch.setattr(conftest, '_start', refuse)
    created = []
    real_mkdtemp = tempfile.mkdtemp

    def tracking_mkdtemp(*args, **kwargs):
        path = real_mkdtemp(*args, **kwargs)
        created.append(path)
        return path
    monkeypatch.setattr(conftest.tempfile, 'mkdtemp', tracking_mkdtemp)

    with pytest.raises(_StartRefused) as first:
        conftest._template_directory(bindir)
    assert len(created) == 1 and len(calls) == 1
    assert not pathlib.Path(created[0]).exists()
    assert pathlib.Path(created[0]).name not in _templates()

    with pytest.raises(RuntimeError, match='first failure above') as second:
        conftest._template_directory(bindir)
    assert second.value.__cause__ is first.value
    assert len(created) == 1 and len(calls) == 1
