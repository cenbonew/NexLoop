from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
import time

import pytest

from nexloop_eios.delivery_tasks import DeliveryTasks


def test_task_scope_and_persistent_once(tmp_path, monkeypatch):
    root_info = tmp_path.stat()
    options = dict(root_identity=f'{root_info.st_dev}:{root_info.st_ino}', tenant='t', executor='e', generation='g', profile='a'*64)
    tasks = DeliveryTasks(tmp_path, **options)
    intent, other = str(uuid4()), str(uuid4())
    digest = 'b'*64
    expiry = int(time.time())+60
    bearer = tasks._register(intent, digest, expires=expiry)
    query = tasks._register(other, digest, expires=expiry, send=False)

    def enter(registry, token, target, body=None):
        with registry.authorize(token, target, digest=body) as fresh:
            fresh()

    for attr in options:
        changed = DeliveryTasks(tmp_path, **{**options, attr:'different'})
        with pytest.raises(PermissionError):
            enter(changed, bearer, intent, digest)
    with pytest.raises(PermissionError):
        enter(tasks, bearer, other, digest)
    with pytest.raises(PermissionError):
        enter(tasks, query, other, digest)
    with pytest.raises(PermissionError):
        enter(tasks, bearer, intent, 'c'*64)
    def attempt(_):
        try:
            enter(tasks, bearer, intent, digest)
            return True
        except OSError:
            return False
    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(attempt, range(4))) == 1
    reopened = DeliveryTasks(tmp_path, **options)
    with pytest.raises(FileExistsError):
        enter(reopened, bearer, intent, digest)
    enter(reopened, bearer, intent)
    enter(tasks, query, other)
    tasks.revoke(other)
    with pytest.raises(PermissionError):
        enter(tasks, query, other)
    monkeypatch.setattr(time, 'time', lambda:expiry)
    with pytest.raises(PermissionError):
        enter(tasks, bearer, intent)
