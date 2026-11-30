import pytest

from de.gold_serving.errors import ServingError
from de.gold_serving.selectors import selection_query

BASE = [('runKey', 'a' * 64), ('duration', '60')]


@pytest.mark.parametrize('extra', [
    [('duration', '60')], [('path', 'secret')], [('selectedStartSec', '0')],
    [('mode', 'HISTORICAL')], [('fromSec', '0')], [('range', 'CUSTOM')],
    [('cursor', 'token')], [('mode', 'INVALID')], [('pageSize', '13')],
    [('range', 'CUSTOM'), ('fromSec', '60'), ('toSec', '0')],
    [('range', 'CUSTOM'), ('fromSec', '0.0'), ('toSec', '60')],
])
def test_selector_truth_table(extra):
    with pytest.raises(ServingError) as error:
        selection_query(BASE + extra)
    assert error.value.status == 400


@pytest.mark.parametrize('duration', ['6e1', '60.0', 'True', '-60', '060'])
def test_noninteger_syntax_rejected(duration):
    with pytest.raises(ServingError):
        selection_query([BASE[0], ('duration', duration)])


def test_independent_selected_range_and_cap():
    query = selection_query(BASE + [('mode', 'HISTORICAL'), ('selectedStartSec', '180'),
        ('range', 'CUSTOM'), ('fromSec', '300'), ('toSec', '600')])
    selection = query.resolve(latest_start=540, first_start=0, horizon_end=600)
    assert selection.selected_start == 180 and selection.from_sec == 300
    query = selection_query(BASE + [('range', 'CUSTOM'), ('fromSec', '0'), ('toSec', '7260')])
    with pytest.raises(ServingError) as error:
        query.resolve(latest_start=7200, first_start=0, horizon_end=7260)
    assert error.value.code == 'RANGE_TOO_LARGE'


def test_cursor_exclusive_and_publication_forbids_page_parameters():
    assert selection_query([('cursor', 'signed.cursor')]) == 'signed.cursor'
    with pytest.raises(ServingError):
        selection_query(BASE + [('pageSize', '12')], publication=True)


def test_explicit_duration_selection_and_partial_boundary_are_preserved():
    query=selection_query([BASE[0],('duration','300'),('mode','HISTORICAL'),('selectedStartSec','1200')])
    selection=query.resolve(latest_start=900,first_start=0,horizon_end=1500)
    assert selection.selected_start==1200 and selection.duration==300
    with pytest.raises(ServingError):
        selection_query([BASE[0],('duration','300'),('mode','HISTORICAL'),('selectedStartSec','1320')])
    partial=selection_query(BASE+[('mode','HISTORICAL'),('selectedStartSec','0')])
    selection=partial.resolve(latest_start=None,first_start=60,first_interval_start=0,horizon_end=60)
    assert selection.selected_start==0 and selection.from_sec==0 and selection.to_sec==60
