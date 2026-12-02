"""Reusable event identity and per-window eligibility ownership."""

from dataclasses import replace

import pytest

from de.gold.business import Claim,DirectionSample,WindowSpec
from de.gold_runtime.business_input import qualify_input
from de.gold_runtime.business_verified_input import analytical_object
from de.tests.gold_runtime.test_business_verified_input import fact


def test_overlapping_windows_share_fact_but_not_method_qualification():
    original=dict(fact(),vehicle_count=1,stopped_count=0,queue_value_m=4)
    ids=[]
    eligibility=[]
    for duration,queue in ((60,4),(300,None)):
        spec=WindowSpec(0,duration,(0,duration*500_000),(('A',('East',)),),duration*500_000)
        claim=Claim(0,0,'A',original['event_id'],(DirectionSample('East',1,0,30,queue),))
        sealed=qualify_input(spec,[claim],[original],[],None,'disabled_v1')
        member=sealed['attestations']['members'][0]
        ids.append(member['fact_version_id'])
        eligibility.append(member['queue_eligible'])
    assert ids[0]==ids[1]
    assert eligibility==[1,0]


def test_measurement_correction_and_source_revision_create_new_fact_versions():
    original=dict(fact(),measurement_run_key='a'*64,measurement_revision=1,measurement_digest='e'*64)
    initial=analytical_object('FACT',original)[0]
    assert analytical_object('FACT',dict(original,measurement_revision=2,measurement_digest='f'*64))[0]!=initial
    assert analytical_object('FACT',dict(original,event_revision=2,source_transition_hash='1'*64))[0]!=initial
    assert analytical_object('FACT',original)[0]==initial


@pytest.mark.parametrize('condition',['missing','conflict','invalid','waiting'])
def test_window_slot_state_never_grants_invalid_metric_credit(condition):
    spec=WindowSpec(0,60,(0,30_000_000),(('A',('East',)),),30_000_000)
    records=[dict(fact(),event_id='a'*64),dict(fact(),event_id='b'*64)]
    claims=[Claim(t,t,'A',records[i]['event_id'],(DirectionSample('East',1,0,30,0),)) for i,t in enumerate(spec.slots_us)]
    if condition=='missing': claims=claims[:1]
    if condition=='conflict': spec=replace(spec,conflicted_slots=(('A',30_000_000),))
    if condition=='invalid': claims[1]=replace(claims[1],actual_us=30_000_001)
    if condition=='waiting': spec=replace(spec,settled_through_us=0)
    sealed=qualify_input(spec,claims,records,[],None,'disabled_v1')
    assert sealed['attestations']['slot_states'][0][1]==1
    assert all(m['claim_eligible']==0 for m in sealed['attestations']['members'] if m['due_us']==30_000_000)
    assert analytical_object('FACT',records[0])[0]==analytical_object('FACT',fact())[0]
