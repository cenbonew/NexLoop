#!/usr/bin/env python3
"""Aggregate guard effect_submit_profile log messages into an ADR-049 profile."""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
from statistics import median

from nexloop_eios.observability import HISTOGRAM_LAST, HISTOGRAM_RATIO, histogram_bucket


def summarize(lines):
    durations = defaultdict(list)
    sql, setup, refusals = Counter(), Counter(), Counter()
    completed = failed = 0
    for line in lines:
        if line.lstrip().startswith('{'):
            record = json.loads(line)
            if record.get('event') != 'effect_submit_profile' or record.get('logger') != 'nexloop_eios.effect_profile':
                continue
            row = record['detail']
        else:
            _, marker, payload = line.partition('effect_submit_profile ')
            if not marker:
                continue
            row = json.loads(payload)
        refusals.update(row['guard_after_refusals'])
        if not row['completed']:
            failed += 1
            continue
        completed += 1
        for stage, sample in row['stages'].items():
            durations[stage].append(sample['wall_ms'])
            sql[stage] += sample['sql_count']
            setup[stage] += sample['connection_setup_ms']
    total = sum(sum(values) for values in durations.values())
    table = {}
    for name, values in durations.items():
        values.sort()
        count = len(values)
        bucket = histogram_bucket(values[math.ceil(0.99 * count) - 1])
        table[name] = dict(count=count, p50_ms=median(values), p99_bucket=bucket,
                           p99_upper_ms=None if bucket == HISTOGRAM_LAST else round(HISTOGRAM_RATIO ** bucket, 1),
                           share_pct=round(100 * sum(values) / total, 2) if total else None,
                           sql_per_request=sql[name] / count, connection_setup_ms_per_request=setup[name] / count)
    return dict(completed=completed, failed=failed, stages=table, guard_after_refusals=dict(refusals))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', type=Path)
    with parser.parse_args().file.open() as stream:
        result = summarize(stream)
    print(json.dumps(result, allow_nan=False, indent=2))
    raise SystemExit(0 if result['completed'] else 2)
