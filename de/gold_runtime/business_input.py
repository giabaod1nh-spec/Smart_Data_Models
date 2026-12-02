"""Canonical fact documents and window qualification, without KPI arithmetic."""

import json
from dataclasses import asdict

from contracts.observation_schedule import seconds_to_ticks
from de.gold.business import DirectionSample,_sample,_reduce,_CONFLICT
from de.gold_runtime.business_identity import validate_mode
from de.gold_runtime.business_verified_input import analytical_object
from de.gold_runtime.checkpoint_store import CoreStateFault


def bundle_facts(state, bundle, measurement):
    db=state.store.conn
    event=db.execute('SELECT * FROM core_event WHERE id=?',(bundle.event_id,)).fetchone()
    if event is None:
        raise CoreStateFault('SQL fact lacks a verified Core event attestation')
    if measurement is not None and measurement['run_key']!=event['run_key']:
        raise CoreStateFault('SQL measurement provenance belongs to another run')
    run=json.loads(db.execute('SELECT identity FROM core_run WHERE id=?',(event['run_key'],)).fetchone()[0])
    binding=db.execute('SELECT binding_id FROM core_binding WHERE namespace=?',(state.namespace,)).fetchone()[0]
    values=json.loads(measurement['payload'])['measurements'] if measurement else None
    facts=[]
    for traffic in bundle.traffic:
        direction=traffic['source_direction']
        measures=values['directions'].get(direction,{}) if values else {}
        queue,occupancy=measures.get('queue'),measures.get('occupancy')
        sample=_sample(DirectionSample(direction,traffic['vehicle_count'],traffic['waiting_vehicle_count'],
            traffic['average_speed_kmh'],queue['value'] if queue else None,occupancy['value'] if occupancy else None))
        content=dict(namespace=state.namespace,binding_id=binding,run_key=event['run_key'],
            topology_digest=run['topology_digest'],source_manifest_identity=run['manifest_identity'],
            fact_schema_version='gold_direction_v1',event_id=bundle.event_id,event_revision=event['revision'],
            source_transition_hash=event['transition_hash'],source_bundle_hash=event['bundle_hash'],
            event_time_us=seconds_to_ticks(bundle.intersection['simulation_time_seconds']),cycle=event['cycle'],
            intersection_id=event['intersection_id'],direction_id=direction,
            vehicle_count=sample.vehicles,stopped_count=sample.stopped,moving_speed_kmh=sample.moving_speed_kmh,
            measurement_run_key=measurement['run_key'] if measurement else None,
            measurement_revision=measurement['revision'] if measurement else None,
            measurement_digest=measurement['digest'] if measurement else None,
            queue_measurement_id=queue['measurementId'] if queue else None,queue_method=queue['method'] if queue else None,
            queue_scope_digest=queue['scopeDigest'] if queue else None,queue_value_m=sample.queue_m,
            occupancy_measurement_id=occupancy['measurementId'] if occupancy else None,
            occupancy_method=occupancy['method'] if occupancy else None,
            occupancy_scope_digest=occupancy['scopeDigest'] if occupancy else None,occupancy_value_pct=sample.occupancy_pct)
        facts.append(content)
    return facts


def qualify_input(spec,claims,facts,methods,pressure_definition,mode):
    validate_mode(mode,pressure_definition is not None)
    population={n:frozenset(ds) for n,ds in spec.population}
    selected=_reduce(spec,population,claims)
    by_fact={(f['event_id'],f['direction_id']):f for f in facts}
    states,slot_states=[],[]
    for node,_ in spec.population:
        counts=dict(UNIQUE=0,MISSING=0,WAITING=0,CONFLICT=0,INVALID=0)
        for due in spec.slots_us:
            entry=selected.get((node,due))
            status=('WAITING' if due>spec.settled_through_us else 'MISSING' if entry is None
                    else 'CONFLICT' if entry is _CONFLICT else 'INVALID' if not entry[1] else 'UNIQUE')
            states.append([node,due,status])
            counts[status]+=1
        slot_states.append([node,*counts.values()])
    members=[]
    # Every physical fact reference remains inspectable, including ineligible candidates.
    for claim in claims:
        entry=selected.get((claim.intersection,claim.due_us))
        eligible=entry is not None and entry is not _CONFLICT and entry[1] and claim.due_us<=spec.settled_through_us
        for sample in claim.directions:
            fact=by_fact[claim.event_id,sample.direction]
            fact_id,digest,_=analytical_object('FACT',fact)
            members.append(dict(namespace=fact['namespace'],event_id=claim.event_id,event_revision=fact['event_revision'],
                due_us=claim.due_us,intersection_id=claim.intersection,direction_id=sample.direction,
                fact_version_id=fact_id,fact_content_hash=digest,claim_eligible=int(eligible),
                queue_eligible=int(eligible and sample.queue_m is not None),
                occupancy_eligible=int(eligible and sample.occupancy_pct is not None)))
    members.sort(key=lambda m:(m['event_id'],m['intersection_id'],m['direction_id']))
    return dict(pressure_compute_mode=mode,pressure_enabled=pressure_definition is not None,
        pressure_definition=asdict(pressure_definition) if pressure_definition else None,
        facts=sorted(facts,key=lambda f:(f['event_id'],f['direction_id'])),slot_lattice=states,
        attestations=dict(members=members,slots=list(spec.slots_us),population=spec.population,
            slot_states=slot_states,method_qualification=methods,
            pressure_definition_digest=pressure_definition.digest if pressure_definition else None))
