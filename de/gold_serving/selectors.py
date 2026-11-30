"""Strict HTTP selector parsing; bounds are simulation seconds, not wall time."""
from dataclasses import dataclass
import re

from contracts.observation_schedule import MAX_CANONICAL_INTEGER, TICKS_PER_SECOND
from de.gold_serving.errors import ServingError

MAX_SECONDS = MAX_CANONICAL_INTEGER // TICKS_PER_SECOND


def invalid(code='INVALID_QUERY'):
    raise ServingError(400, code, 'Invalid Gold query parameters.')


def parameters(items, allowed):
    result = {}
    for key, value in items:
        if key not in allowed or key in result:
            invalid()
        result[key] = value
    return result


def integer(value, *, minimum=0, maximum=MAX_SECONDS):
    if not isinstance(value, str) or not re.fullmatch(r'0|[1-9][0-9]{0,15}', value):
        invalid()
    parsed = int(value)
    if not minimum <= parsed <= maximum:
        invalid()
    return parsed


def run_key(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
        invalid('INVALID_RUN_KEY')
    return value


def token(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,2048}', value):
        invalid('INVALID_CURSOR')
    return value


@dataclass(frozen=True)
class Query:
    run_key: str
    duration: int
    mode: str
    selected_start: int | None
    range: str
    from_sec: int | None
    to_sec: int | None
    page_size: int
    publication_token: str | None

    def resolve(self, *, latest_start, first_start, horizon_end,first_interval_start=None):
        from de.gold_runtime.business_selection import Selection
        selected = self.selected_start if self.mode == 'HISTORICAL' else latest_start
        first_interval_start=first_start if first_interval_start is None else first_interval_start
        if selected is not None and not first_interval_start <= selected < horizon_end:
            raise ServingError(404, 'WINDOW_NOT_FOUND', 'Window lies outside the known run timeline.')
        if self.range == 'CUSTOM':
            start, end = self.from_sec, self.to_sec
        elif selected is None:
            return None
        else:
            end = selected + self.duration
            minutes = {'LAST_5M': 5, 'LAST_15M': 15, 'LAST_30M': 30}.get(self.range)
            start = first_start if minutes is None else max(first_start, end - minutes * 60)
            if start>=end:
                start=selected
        if start < first_interval_start or end > horizon_end:
            raise ServingError(422, 'RANGE_OUTSIDE_RUN', 'Analysis range lies outside the known run timeline.')
        if (end - start) // self.duration > 120:
            raise ServingError(422, 'RANGE_TOO_LARGE', 'Analysis range exceeds 120 windows.', details={'maxWindows': 120})
        if selected is None:
            # Custom no-anchor metadata remains valid; data selection requires
            # an explicit no-selected DTO rather than borrowing a range result.
            return None
        return Selection(self.run_key, self.duration, selected, start, end, self.mode)


def selection_query(items, *, publication=False):
    allowed = {'runKey', 'duration', 'mode', 'selectedStartSec', 'range', 'fromSec', 'toSec'}
    if not publication:
        allowed |= {'pageSize', 'publicationToken', 'cursor'}
    args = parameters(items, allowed)
    if 'cursor' in args:
        if len(args) != 1:
            invalid()
        return token(args['cursor'])
    key = run_key(args.get('runKey'))
    duration = integer(args.get('duration'))
    if duration not in (60, 300):
        raise ServingError(422, 'UNSUPPORTED_DURATION', 'Only 60s and 300s Gold windows are supported.')
    mode = args.get('mode', 'FOLLOW_LATEST')
    if mode not in ('FOLLOW_LATEST', 'HISTORICAL') or ('selectedStartSec' in args) != (mode == 'HISTORICAL'):
        invalid()
    selected = integer(args['selectedStartSec']) if 'selectedStartSec' in args else None
    kind = args.get('range', 'LAST_15M')
    if kind not in ('LAST_5M', 'LAST_15M', 'LAST_30M', 'CUSTOM', 'FULL_RUN'):
        invalid('INVALID_RANGE')
    custom = kind == 'CUSTOM'
    if ('fromSec' in args) != custom or ('toSec' in args) != custom:
        invalid('INVALID_RANGE')
    start = integer(args['fromSec']) if custom else None
    end = integer(args['toSec']) if custom else None
    if any(value is not None and value % duration for value in (selected, start, end)):
        invalid('INVALID_RANGE')
    if selected is not None and selected+duration>MAX_SECONDS:
        invalid('INVALID_RANGE')
    if custom and start >= end:
        invalid('INVALID_RANGE')
    size = integer(args.get('pageSize', '12'), minimum=1, maximum=12)
    condition = token(args['publicationToken']) if 'publicationToken' in args else None
    return Query(key, duration, mode, selected, kind, start, end, size, condition)
