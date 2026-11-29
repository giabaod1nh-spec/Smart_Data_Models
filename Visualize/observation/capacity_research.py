"""Passive edge/stop-line accounting and conservative saturation-window screening."""
from collections import Counter, defaultdict
import math
import statistics
from observation.meu import meu_flow
from observation.discharge_estimation import estimate_cycle


class CapacityResearch:
    def __init__(self,traci,inventory,types,*,warmup=60,interval=10,sample=.5):
        import traci.constants as tc
        self.t,self.inv,self.types,self.tc=traci,inventory,types,tc
        self.warmup,self.interval,self.sample=warmup,interval,sample
        self.next_sample=0
        self.previous={}
        self.entries,self.exits,self.arrived=set(),set(),set()
        self.active_teleports=set()
        self.events=[]
        self.series=defaultdict(lambda:dict(n=0,speed=0,queue=0,length=0,waiting=0,samples=0))
        self.bins=defaultdict(lambda:dict(queue_min=math.inf,crossings=Counter(),reasons=set(),green=True))
        self.cycles=[]
        self.open={}
        self.last_green_start={}
        self.green_state={}
        self.collision_episodes=[]
        self.last_collision={}
        self.clock=0
        self.crossings=Counter()
        self.quality=Counter()
        self.synthetic_ids=set()
        self.connection_via={}
        self.direct={}
        self.static_programs=defaultdict(list)
        for program in inventory.get("signal_programs",[]):
            if program["type"]=="static": self.static_programs[program["id"]].append(program)
        for c in inventory["connections"]:
            lane=c["from"]+"_"+c["fromLane"]
            if c.get("via"): self.connection_via[(lane,c["via"])]=c
            self.direct[(lane,c["to"]+"_"+c["toLane"])]=c
        for tls in {g["tls"] for g in inventory["lane_groups"].values()}:
            traci.trafficlight.subscribe(tls,(tc.TL_RED_YELLOW_GREEN_STATE,))

    def _event(self,now,kind,vid,vtype,edge=None,movement=None,group=None):
        self.events.append(dict(time=now,kind=kind,vehicle=vid,vtype=vtype,edge=edge,movement=movement,group=group))

    def tick(self,now,requests,synthetic_ids=()):
        t,tc=self.t,self.tc
        self.synthetic_ids.update(synthetic_ids)
        dt=now-self.clock
        starting=set(t.simulation.getStartingTeleportIDList())
        ending=set(t.simulation.getEndingTeleportIDList())
        self.active_teleports.update(starting)
        for vid in starting:
            self._event(now,"teleport_start",vid,self.types.get(vid,"UNKNOWN"))
        for vid in t.simulation.getDepartedIDList():
            kind=t.vehicle.getTypeID(vid)
            self.types[vid]=kind
            t.vehicle.subscribe(vid,(tc.VAR_SPEED,tc.VAR_LANE_ID,tc.VAR_ROAD_ID,
                                    tc.VAR_LANEPOSITION,tc.VAR_ACCUMULATED_WAITING_TIME))
            if vid not in self.entries:
                self.entries.add(vid)
                self._event(now,"synthetic_entry" if vid in self.synthetic_ids else "network_entry",vid,kind,requests[vid].origin if vid in requests else None)
        collision_groups=set()
        for collision in t.simulation.getCollisions():
            pair=tuple(sorted((collision.collider,collision.victim)))
            if now-self.last_collision.get(pair,-math.inf)>dt+1e-6:
                self.collision_episodes.append(dict(time=now,pair=pair,lane=collision.lane))
            self.last_collision[pair]=now
            junction=collision.lane[1:].split("_")[0] if collision.lane.startswith(":") else None
            for key,g in self.inv["lane_groups"].items():
                if g["lane"]==collision.lane or g["tls"]==junction:
                    collision_groups.add(key)
        raw=t.vehicle.getAllSubscriptionResults()
        states={}
        lanes=defaultdict(list)
        for vid,data in raw.items():
            if not data or not data.get(tc.VAR_LANE_ID): continue
            state=dict(edge=data[tc.VAR_ROAD_ID],lane=data[tc.VAR_LANE_ID],pos=data[tc.VAR_LANEPOSITION],
                       speed=data[tc.VAR_SPEED],wait=data[tc.VAR_ACCUMULATED_WAITING_TIME])
            states[vid]=state
            lanes[state["lane"]].append((vid,state))
        crossed=[]
        for vid,state in states.items():
            if vid in self.synthetic_ids:continue
            previous=self.previous.get(vid)
            if state["edge"] in self.inv["edges"] and (not previous or previous["edge"]!=state["edge"]):
                if vid not in starting and vid not in self.active_teleports:
                    self._event(now,"edge_arrival",vid,self.types[vid],state["edge"])
            if previous and previous["lane"]!=state["lane"] and previous["edge"]!=state["edge"]:
                if vid in starting or vid in self.active_teleports: continue
                connection=self.connection_via.get((previous["lane"],state["lane"])) or self.direct.get((previous["lane"],state["lane"]))
                if connection:
                    tls=connection.get("tl")
                    group=tls+"/"+previous["lane"] if tls else None
                    self._event(now,"stopline_crossing" if tls else "priority_crossing",vid,self.types[vid],previous["edge"],connection.get("dir"),group)
                    crossed.append((group,vid,self.types[vid]))
                elif previous["edge"] in self.inv["edges"]:
                    self.quality["unclassified_noninternal_boundary_transition"]+=1
        for vid in t.simulation.getArrivedIDList():
            if vid in self.synthetic_ids:
                self._event(now,"synthetic_arrival",vid,self.types.get(vid,"UNKNOWN"))
                continue
            if vid in self.arrived: continue
            self.arrived.add(vid)
            previous=self.previous.get(vid)
            physical=False
            if previous and previous["lane"] in self.inv["lanes"] and vid not in starting and vid not in self.active_teleports:
                lane=self.inv["lanes"][previous["lane"]]
                physical=lane["length"]-previous["pos"]<=max(previous["speed"]*dt*2,.5)
            self._event(now,"completed_trip",vid,self.types.get(vid,"UNKNOWN"),previous["edge"] if previous else None)
            if physical and vid not in self.exits:
                self.exits.add(vid)
                self._event(now,"physical_exit",vid,self.types.get(vid,"UNKNOWN"),previous["edge"])
        tls_states=t.trafficlight.getAllSubscriptionResults()
        bin_start=math.floor(now)*1.0
        previous_queues=Counter(v["lane"] for vid,v in self.previous.items() if v["speed"]<.1 and vid not in self.synthetic_ids)
        for key,group in self.inv["lane_groups"].items():
            chars=tls_states.get(group["tls"],{}).get(tc.TL_RED_YELLOW_GREEN_STATE,"")
            permitted=[chars[int(c["linkIndex"])] in "gG" for c in group["connections"] if int(c["linkIndex"])<len(chars)]
            green=bool(permitted) and all(permitted)
            mixed=bool(permitted) and any(permitted) and not all(permitted)
            vehicles=lanes.get(group["lane"],[])
            queue=sum(v["speed"]<.1 for vid,v in vehicles if vid not in self.synthetic_ids)
            before=previous_queues[group["lane"]]
            if green and not self.green_state.get(key,False):
                cycle=dict(group=key,start=now,end=None,initial_queue=before,residual_queue=None,
                           first_crossing=None,queue_clearance=None,cycle_s=now-self.last_green_start[key] if key in self.last_green_start else None)
                programs=self.static_programs[group["tls"]]
                if len(programs)==1: cycle["expected_cycle_s"]=programs[0]["cycle_s"]
                self.last_green_start[key]=now
                self.open[key]=cycle
            if not green and self.green_state.get(key,False) and key in self.open:
                cycle=self.open.pop(key)
                cycle.update(end=now,residual_queue=before)
                self.cycles.append(cycle)
            cycle=self.open.get(key)
            if cycle and queue==0 and cycle["queue_clearance"] is None:
                cycle["queue_clearance"]=now
            record=self.bins[(key,bin_start)]
            record["queue_min"]=min(record["queue_min"],queue)
            record["green"] &= green
            if mixed: record["reasons"].add("shared_lane_mixed_signal_states")
            if key in collision_groups: record["reasons"].add("collision")
            if starting: record["reasons"].add("teleport_in_network")
            for c in group["connections"]:
                outgoing=c["to"]+"_"+c["toLane"]
                if any(v["pos"]<=10 and v["speed"]<.1 for _,v in lanes.get(outgoing,[])):
                    record["reasons"].add("downstream_stopped_within_10m")
            for crossing_group,vid,kind in crossed:
                if crossing_group==key:
                    record["crossings"][kind]+=1
                    if cycle and cycle["first_crossing"] is None: cycle["first_crossing"]=now
            if cycle and (cycle["initial_queue"]<2 or cycle["first_crossing"] is None):
                record["reasons"].add("no_initial_queue_or_startup")
            self.green_state[key]=green
        if now+1e-8>=self.next_sample:
            self.next_sample=now+self.sample
            if now>=self.warmup:
                bucket=math.floor((now-self.warmup)/self.interval)
                for edge,meta in self.inv["edges"].items():
                    on_edge=[(vid,v) for lane in meta["lanes"] for vid,v in lanes.get(lane,[]) if vid not in self.synthetic_ids]
                    record=self.series[(bucket,edge)]
                    record["samples"]+=1
                    record["n"]+=len(on_edge)
                    record["speed"]+=sum(v["speed"] for _,v in on_edge)
                    stopped=[(vid,v) for vid,v in on_edge if v["speed"]<.1]
                    record["queue"]+=len(stopped)
                    record["waiting"]+=sum(v["wait"] for _,v in on_edge)
                    record["length"]+=max((self.inv["lanes"][v["lane"]]["length"]-v["pos"] for _,v in stopped),default=0)
        self.active_teleports.difference_update(ending)
        self.previous=states
        self.clock=now

    def export(self,end,actuator):
        duration=end-self.warmup
        # Index once rather than scanning the entire event log for every
        # edge/interval and every lane-group/cycle during export.
        event_counts=Counter();counts_by_kind=defaultdict(Counter)
        arrivals_by_interval=defaultdict(Counter);crossings_by_interval=defaultdict(Counter)
        group_times=defaultdict(list);movement_counts=defaultdict(Counter)
        for e in self.events:
            if e["kind"]=="stopline_crossing":group_times[e["group"]].append(e["time"])
            if not self.warmup<=e["time"]<end:continue
            event_counts[e["kind"]]+=1;counts_by_kind[e["kind"]][e["vtype"]]+=1
            bucket=math.floor((e["time"]-self.warmup)/self.interval)
            if e["kind"]=="edge_arrival":arrivals_by_interval[(bucket,e["edge"])][e["vtype"]]+=1
            if e["kind"] in ("stopline_crossing","priority_crossing"):
                crossings_by_interval[(bucket,e["edge"])][e["vtype"]]+=1
                movement_counts[(bucket,e["edge"],e["movement"])][e["vtype"]]+=1
        flows={kind:meu_flow(counts_by_kind[kind],duration)
               for kind in ("network_entry","physical_exit","completed_trip","stopline_crossing","priority_crossing")}
        data=[]
        for (bucket,edge),record in sorted(self.series.items()):
            start=self.warmup+bucket*self.interval
            if start>=end: continue
            span=min(self.interval,end-start)
            arrivals=arrivals_by_interval[(bucket,edge)]
            crossings=crossings_by_interval[(bucket,edge)]
            length=sum(self.inv["lanes"][l]["length"] for l in self.inv["edges"][edge]["lanes"])
            data.append(dict(start_s=start,end_s=start+span,edge=edge,mean_vehicle_count=record["n"]/record["samples"],
                density_veh_per_lane_km=record["n"]/record["samples"]*1000/length,
                mean_speed_mps=record["speed"]/record["n"] if record["n"] else None,
                mean_queue_count=record["queue"]/record["samples"],queue_extent_proxy_m=record["length"]/record["samples"],
                active_wait_mean_s=record["waiting"]/record["n"] if record["n"] else None,
                arrival=meu_flow(arrivals,span),discharge=meu_flow(crossings,span)))
        saturation=[]
        for key in self.inv["lane_groups"]:
            valid=[];excluded=Counter();excluded_windows=[]
            for (group,start),record in self.bins.items():
                if group!=key or start<self.warmup or start+1>end: continue
                reasons=set(record["reasons"])
                if not record["green"]: reasons.add("not_full_green_bin")
                if record["queue_min"]<2: reasons.add("standing_queue_below_2")
                if reasons:
                    excluded.update(reasons)
                    excluded_windows.append(dict(start_s=start,end_s=start+1,reasons=sorted(reasons)))
                else: valid.append(dict(start_s=start,counts=dict(record["crossings"])))
            cycles=[c for c in self.cycles if c["group"]==key and c["start"]>=self.warmup]
            per_cycle=[]
            for cycle in cycles:
                subset=[v for v in valid if cycle["start"]<=v["start_s"] and v["start_s"]+1<=cycle["end"]]
                if subset: per_cycle.append(sum(sum(v["counts"].values()) for v in subset)*3600/len(subset))
            enough=len(valid)>=10 and len(per_cycle)>=3 and sum(sum(v["counts"].values()) for v in valid)>=10
            rate=sum(sum(v["counts"].values()) for v in valid)*3600/len(valid) if valid else None
            estimates=[estimate_cycle(c,group_times[key],
                                      [v["start_s"] for v in valid]) for c in cycles]
            accepted=[e for e in estimates if e["status"]=="CONDITIONAL_ESTIMATE"]
            capacity=statistics.mean(e["capacity_veh_per_h"] for e in accepted) if enough and len(accepted)>=3 else None
            saturation.append(dict(group=key,status="PASS" if enough else "NOT VERIFIED",valid_saturated_seconds=len(valid),
                saturation_flow_veh_per_h=rate if enough else None,observed_saturated_flow_candidate_veh_per_h=rate,
                cycle_mean_ci95_halfwidth=1.96*statistics.stdev(per_cycle)/math.sqrt(len(per_cycle)) if len(per_cycle)>=3 else None,
                reference_capacity_veh_per_h=capacity,
                effective_green_s=statistics.mean(e["estimated_effective_green_s"] for e in accepted) if capacity is not None else None,
                cycle_estimates=estimates,
                capacity_exclusion="startup lost time/effective green not independently established; no capacity inferred from raw green ratio",
                excluded_bins=dict(excluded),excluded_windows=excluded_windows,cycles=cycles,valid_bins=valid))
        requested=[(vid,r) for vid,r in actuator._requests.items() if self.warmup<=r.scheduled_departure<end]
        movements=[dict(start_s=self.warmup+bucket*self.interval,edge=edge,movement=movement,
                        flow=meu_flow(counts,min(self.interval,end-(self.warmup+bucket*self.interval))))
                   for (bucket,edge,movement),counts in sorted(movement_counts.items())]
        demand={sid:dict(requested=sum(r.source_id==sid for _,r in requested),
                        routable=sum(r.source_id==sid and vid in actuator._route_validated for vid,r in requested))
                for sid in actuator._buckets}
        return dict(window=dict(start_s=self.warmup,end_s=end,duration_s=duration),flows=flows,event_counts=dict(event_counts),
            requested_in_window=len(requested),routable_requested_in_window=sum(vid in actuator._route_validated for vid,_ in requested),
            unassessed_or_unroutable_in_window=sum(vid not in actuator._route_validated for vid,_ in requested),
            series=data,movement_flows=movements,demand_by_source_window=demand,
            saturation=saturation,events=self.events,collision_episodes=self.collision_episodes,
            lifecycle=actuator.research_snapshot(),boundary_quality=dict(self.quality),reference_network_capacity=None,
            synthetic_vehicle_ids=sorted(self.synthetic_ids),
            scope="normal traffic, excluding explicitly identified synthetic obstructions; edge flows are not additive network throughput")
