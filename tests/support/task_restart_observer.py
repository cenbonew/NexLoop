"""Count outcomes from the real launcher and its children; never serialize channel content."""
import json
import os
from pathlib import Path
import socket
import sys


def record(path, event, **fields):
    with path.open('a') as stream:
        stream.write(json.dumps({'event':event,'pid':os.getpid(),**fields})+'\n')


def observe_child(path):
    from nexloop_eios.delivery_tasks import DeliveryTasks
    from nexloop_eios.effect_execution import EffectExecutionPort

    claim = EffectExecutionPort.claim_effect
    issue = DeliveryTasks.issue

    def counted_claim(self, **kwargs):
        job = claim(self, **kwargs)
        record(path,'claim',stage=job['stage'] if job else 'idle',intent=job['intent_id'] if job else None)
        return job

    def counted_issue(self, ledger, job, **kwargs):
        result = issue(self, ledger, job, **kwargs)
        record(path,'issued',intent=job['intent_id'])
        return result

    class ObservedSocket(socket.socket):
        def recv(self, *args, **kwargs):
            data = super().recv(*args, **kwargs)
            if self.family == socket.AF_UNIX and sys.argv[1] == 'receive':
                record(path,'recv',length=len(data))
            return data

    EffectExecutionPort.claim_effect = counted_claim
    DeliveryTasks.issue = counted_issue
    socket.socket = ObservedSocket


if __name__ == '__main__':
    from nexloop_eios import task_launcher
    log = Path(sys.argv.pop(1))
    # Keep the real isolated child bootstrap, adding counters immediately after
    # its pinned import path is set and before it runs the business module.
    before, after = task_launcher.BOOT.split(';runpy.run_module')
    task_launcher.BOOT = (before + ';from pathlib import Path;runpy.run_path(' + repr(__file__)
                          + ')["observe_child"](Path(' + repr(str(log)) + '));runpy.run_module' + after)
    start = task_launcher._start
    children = []

    def observed_start(mode, config, channel):
        child = start(mode, config, channel)
        children.append((mode,child))
        return child

    task_launcher._start = observed_start
    result = task_launcher.main()
    for mode, child in children:
        record(log,'child_exit',mode=mode,child_pid=child.pid,code=child.returncode)
    record(log,'launcher_exit',code=result)
    sys.exit(result)
