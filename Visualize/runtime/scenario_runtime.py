"""Existing per-node scenario lifecycle; independent demand/disturbance selection."""
from __future__ import annotations
import copy
import configuration.config as cfg
from configuration.model_params import get_registry


def _event(runtime, node, phase, sim_t, **details):
    state=runtime._condition_states[node]
    state['phase']=phase
    runtime._condition_events.append(dict(node=node,condition=state['condition'],phase=phase,time_s=sim_t,**details))


def clear_node_scenario_effects(runtime,t,node):
    runtime.capacity.set_rain(t,node,False)
    runtime.capacity.clear_workzone(t,node)
    removed=runtime.capacity.remove_overlays_for_intersection(t,node)
    runtime.incident.clear(t,node)
    if node in runtime._condition_states:
        _event(runtime,node,'CLEARED',float(t.simulation.getTime()),reason='condition_switch_or_stop')
        runtime._condition_states.pop(node)
    nstate=runtime.state.nodes.get(node)
    if nstate:
        nstate.operational_state['incident_active']=False
        nstate.active_overlay_ids=[oid for oid in nstate.active_overlay_ids if oid not in removed]
    return removed


def _lane(runtime,t,node,disturbance,conf):
    lane=conf.get('lane_id') or runtime.incident.crash_lane_id(node)
    if lane not in t.lane.getIDList() or lane.startswith(':'):
        raise ValueError('disturbance requires a valid non-internal lane')
    if t.lane.getLength(lane)<10:raise ValueError('disturbance lane too short')
    if disturbance=='CONSTRUCTION' and t.edge.getLaneNumber(lane.rsplit('_',1)[0])<2:
        raise ValueError('construction full-lane approximation requires remaining road space')
    return lane


def apply_node_scenario(runtime,t,node,scenario,sim_t,*,dashboard=False):
    raw=scenario.strip().upper()
    canonical=cfg.normalize_scenario_id(scenario)
    if canonical not in cfg.CANONICAL_SCENARIO_IDS:raise ValueError(f'Unknown scenario {scenario!r}')
    reported = cfg.reported_scenario_id(raw) if dashboard else canonical
    if reported in cfg.DIRECTIONAL_PEAKS and node not in runtime.demand.demand_targets():
        raise ValueError(f'Giao lộ {node} không có nguồn cấp xe trực tiếp để áp dụng cao điểm.')
    if raw in cfg.RESEARCH_TRAFFIC_CONDITIONS:
        demand,disturbance=cfg.condition_profiles(raw)
    else:
        disturbance={'rain':'RAIN','incident':'ACCIDENT','construction':'CONSTRUCTION'}.get(canonical,'NONE')
        demand='NORMAL' if disturbance!='NONE' else None
    if disturbance!='NONE' and any(other!=node and profile in ('peak', *cfg.DIRECTIONAL_PEAKS)
            for other,profile in runtime.state.per_node_demand_profiles.items()):
        raise ValueError('combined peak+disturbance across target nodes is unsupported')
    # Retain the target-node wire contract without silently creating an
    # unsupported multi-node peak+disturbance or mixed-disturbance experiment.
    for other,active in runtime._condition_states.items():
        if other==node or active['phase']=='RECOVERY':continue
        other_dist=active['disturbance']
        if ((disturbance!='NONE' and active['demand'] in ('MORNING_PEAK','EVENING_PEAK'))
                or (demand in ('MORNING_PEAK','EVENING_PEAK') and other_dist!='NONE')
                or (disturbance!='NONE' and other_dist!='NONE' and
                    (disturbance!=other_dist or disturbance!='RAIN'))):
            raise ValueError('combined traffic disturbances or peak+disturbance conditions are unsupported')
    prior=runtime._condition_states.get(node)
    if prior and prior['condition']==raw and prior['phase']!='RECOVERY' and prior['result']['scenarioId']==reported:return copy.deepcopy(prior['result'])
    conf={}
    if disturbance!='NONE':
        conf=copy.deepcopy(get_registry().traffic_conditions()[disturbance.lower()])
        conf.update(runtime.condition_overrides.get(disturbance,{}))
        if disturbance!='RAIN':conf['lane_id']=_lane(runtime,t,node,disturbance,conf)
    clear_node_scenario_effects(runtime,t,node)
    result=dict(scenarioId=reported,affectedIntersections=[node],demandProfileChanged=True,
                overlayIds=[],incidentVehicles=[],failures=[])
    try:
        profile = reported if canonical == 'peak' else ('normal' if demand else canonical)
        runtime.set_demand_profile(profile,target_intersection=node)
        if demand:runtime.demand.set_traffic_condition(demand,target_node=node)
        if canonical in ('peak','oversaturated'):
            delta = runtime.demand.source_deltas_for_node(node)
            result['demandDeltaVphBySource']=delta
            if canonical=='oversaturated' and delta and min(delta.values())<60000:
                raise RuntimeError(f'oversaturated delta too low at {node}: min={min(delta.values())}')
        runtime._condition_states[node]=dict(condition=raw,demand=demand,disturbance=disturbance,dashboard=dashboard,
            phase='PRE_EVENT',start_s=sim_t+float(conf.get('start_s',0)),
            end_s=sim_t+float(conf.get('start_s',0))+float(conf['duration_s']) if 'duration_s' in conf else None,
            config=conf,result=result)
        _event(runtime,node,'PRE_EVENT',sim_t,demand=demand,disturbance=disturbance)
        tick_conditions(runtime,t,sim_t)
    except Exception as error:
        clear_node_scenario_effects(runtime,t,node)
        raise RuntimeError(f'SUMO scenario apply failed: {error}') from error
    runtime.state.per_node_scenarios[node]=reported
    return copy.deepcopy(result)


def tick_conditions(runtime,t,sim_t):
    for node,state in list(runtime._condition_states.items()):
        kind=state['disturbance'];phase=state['phase'];conf=state['config']
        if kind=='NONE' or phase=='RECOVERY':continue
        if state['end_s'] is not None and sim_t>=state['end_s']:
            runtime.capacity.set_rain(t,node,False)
            runtime.capacity.clear_workzone(t,node)
            runtime.incident.clear(t,node)
            runtime.state.nodes[node].operational_state['incident_active']=False
            _event(runtime,node,'CLEARED',sim_t,restored=True)
            _event(runtime,node,'RECOVERY',sim_t)
            continue
        if sim_t<state['start_s']:continue
        if phase=='PRE_EVENT':_event(runtime,node,'ACTIVATING',sim_t,config=copy.deepcopy(conf))
        if state['phase']!='ACTIVATING':continue
        if kind=='RAIN':
            runtime.capacity.set_rain(t,node,True,sim_t)
            _event(runtime,node,'ACTIVE',sim_t,modifiers=conf['modifiers'])
        elif kind=='ACCIDENT':
            lane=conf['lane_id']
            pos=float(conf.get('position_m',t.lane.getLength(lane)*conf['position_ratio']))
            vids=runtime.incident.stage_safe(t,node,lane,pos,max(.01,state['end_s']-sim_t))
            state['result']['incidentVehicles']=vids
            if vids and vids[0] in t.vehicle.getIDList() and t.vehicle.isStopped(vids[0]):
                runtime.state.nodes[node].operational_state['incident_active']=True
                _event(runtime,node,'ACTIVE',sim_t,lane=lane,position_m=pos,synthetic_vehicles=vids)
        elif kind=='CONSTRUCTION':
            runtime.capacity.start_workzone(t,node,conf['lane_id'],conf)
            if runtime.capacity.close_workzone_when_empty(t,node):
                _event(runtime,node,'ACTIVE',sim_t,lane=conf['lane_id'],approximation='full_lane_closure')
