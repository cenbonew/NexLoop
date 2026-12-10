"""Read-only relay measurement helpers and comparison table for captured pytest output."""
import argparse
from collections import defaultdict
from contextlib import ExitStack
import json
from pathlib import Path

# _mark names the step just completed. Only collect locations during these windows.
NEXT_STEP = {'issue': 'effect_bind', 'effect_bind': 'context_prepare', 'context_prepare': 'message_bind'}


class StatementTimings:
    def __init__(self):
        self.samples = {step: [] for step in NEXT_STEP.values()}

    def record(self, step, site, elapsed_ns):
        self.samples[step].append((site, elapsed_ns))

    def report(self):
        report = {}
        for step, samples in self.samples.items():
            by_site = defaultdict(list)
            for site, elapsed in samples:
                by_site[site].append(elapsed)
            totals = sorted(by_site.items(), key=lambda item: -sum(item[1]))
            report[step] = {
                'by_caller': {site: {'sql': len(times), 'ms': round(sum(times) / 1e6, 3)}
                              for site, times in totals},
                'slowest': [{'site': site, 'sql': 1, 'ms': round(ns / 1e6, 3)}
                            for site, ns in sorted(samples, key=lambda item: -item[1])[:5]],
            }
        return report


def function_snapshot(pool, admin):
    # The session performing the work must flush its own pending counters. Check out
    # all slots simultaneously so a FIFO/LIFO checkout cannot miss a backend.
    with ExitStack() as stack:
        connections = [stack.enter_context(pool.connection()) for _ in range(pool.max_size)]
        for db in connections:
            if db.execute('show track_functions').fetchone() != ('all',):
                raise RuntimeError('relay connection requires track_functions=all')
            db.execute('select pg_stat_force_next_flush()')
            db.commit()
            # A subsequent command also waits for end-of-transaction reporting.
            db.execute('select 1')
    rows = admin.execute("""
        select s.schemaname || '.' || s.funcname || '(' ||
               pg_catalog.oidvectortypes(p.proargtypes) || ')',
               s.calls, s.total_time, s.self_time
        from pg_stat_user_functions s join pg_proc p on p.oid = s.funcid
        where s.calls > 0
    """).fetchall()
    return {name: (calls, total, own) for name, calls, total, own in rows}


def function_delta(before, after):
    rows = []
    for name, (calls, total, own) in after.items():
        old_calls, old_total, old_own = before.get(name, (0, 0, 0))
        if calls > old_calls:
            rows.append({'function': name, 'calls': calls - old_calls,
                         'total_ms': round(total - old_total, 3), 'self_ms': round(own - old_own, 3)})
    return sorted(rows, key=lambda row: -row['self_ms'])


def comparison(lines):
    """Read only probe JSON lines in successful pytest -rP output."""
    samples = []
    for line in lines:
        if line.startswith('{'):
            record = json.loads(line)
            if 'function_times' in record and 'tenant_scale' in record:
                samples.append(record)
    if not 2 <= len(samples) <= 3 or len({r['tenant_scale']['enrolled'] for r in samples}) != len(samples):
        raise ValueError('expected two or three distinct measured tenant sizes')
    yield '| enrolled | pre-existing objects | message ms | step | step ms | SQL | execute ms | message function self ms |'
    yield '|---:|---:|---:|---|---:|---:|---:|---:|'
    for record in sorted(samples, key=lambda r: r['tenant_scale']['enrolled']):
        scale = record['tenant_scale']
        own = sum(f['self_ms'] for f in record['function_times'])
        for step in NEXT_STEP.values():
            timing = record['steps_by_time'][step]
            execute = sum(r['ms'] for r in record['sql_timings'][step]['by_caller'].values())
            yield (f"| {scale['enrolled']} | {scale['objects']} | {record['total_ms']} | {step} | "
                   f"{timing['ms']} | {timing['sql']} | {execute:.3f} | {own:.3f} |")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path, help='combined pytest -rP output')
    with parser.parse_args().capture.open() as capture:
        print('\n'.join(comparison(capture)))
