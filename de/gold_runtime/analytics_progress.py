"""Progressive evaluation planning over an acknowledged, contiguous Silver prefix."""
from __future__ import annotations

import math

from de.gold.research import number


def operational_windows(measurement, cutoff, *, provisional):
    origin = measurement.get('operational_window_origin', 0)
    if not number(origin) or origin < 0:
        raise ValueError('INVALID_OPERATIONAL_WINDOW_ORIGIN')
    start = measurement.get('evaluation_start', 0)
    if provisional:
        if not number(start) or start < 0:
            raise ValueError('INVALID_EVALUATION_START')
    windows = []
    for size in (60, 300):
        a = float(origin)
        while a < cutoff:
            b = min(a + size, cutoff)
            if not provisional or (a >= start and b - a >= size - 1e-8):
                windows.append((a, b, f'OPERATIONAL_{size}'))
            a += size
    return windows


def progress_plan(measurement, safe_time, lifecycle, *, source_status=None):
    start = measurement.get('evaluation_start')
    if not number(start) or start < 0 or not number(safe_time):
        return dict(status='WAITING_FOR_SILVER', reason='MEASUREMENT_INTERVAL_OR_SAFE_PREFIX_UNAVAILABLE')
    if source_status == 'WAITING_FOR_SILVER':
        return dict(status='WAITING_FOR_SILVER', reason='NO_ACKNOWLEDGED_SOURCE_PREFIX')
    terminal = lifecycle in ('COMPLETE', 'STOPPED', 'INCOMPLETE')
    # A terminal interruption can expose diagnostic evidence even before warm-up.
    if terminal and safe_time > 0:
        return dict(status='READY', cutoff=float(safe_time), reason='INTERRUPTED_PREFIX_NOT_FINAL')
    if safe_time <= start:
        return dict(status='WARMING_UP', reason=f'WARMUP_IN_PROGRESS:{safe_time:g}/{start:g}')
    end = start + math.floor((safe_time - start + 1e-8) / 60) * 60
    if end <= start:
        return dict(status='WAITING_FOR_WINDOW', reason=f'FIRST_WINDOW_END:{start + 60:g};SOURCE_TIME:{safe_time:g}')
    return dict(status='READY', cutoff=float(end), reason='CLOSED_WINDOWS_PENDING_FINAL_EVALUATION')
