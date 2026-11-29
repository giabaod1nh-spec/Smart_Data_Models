"""Conditional cumulative-discharge estimator; assumptions are explicit outputs."""
import math


def estimate_cycle(cycle,crossing_times,valid_bin_starts):
    if cycle.get("cycle_s") is None or cycle["initial_queue"]<2 or cycle["end"] is None:
        return {"status":"NOT VERIFIED","reason":"incomplete_cycle_or_no_initial_queue"}
    if cycle.get("expected_cycle_s") is not None and abs(cycle["cycle_s"]-cycle["expected_cycle_s"])>.02:
        return {"status":"NOT VERIFIED","reason":"green_episode_recurrence_is_not_full_signal_cycle"}
    starts=sorted(t for t in valid_bin_starts if cycle["start"]<=t and t+1<=cycle["end"])
    block=[]
    for t in starts:
        if block and abs(t-block[-1]-1)>1e-6: break
        block.append(t)
    if len(block)<5:
        return {"status":"NOT VERIFIED","reason":"less_than_5_contiguous_saturated_seconds"}
    x=[t+1-cycle["start"] for t in block]
    y=[sum(cycle["start"]<=c<t+1 for c in crossing_times) for t in block]
    mx,my=sum(x)/len(x),sum(y)/len(y)
    variance=sum((v-mx)**2 for v in x)
    slope=sum((a-mx)*(b-my) for a,b in zip(x,y))/variance
    intercept=my-slope*mx
    residual=sum((b-(slope*a+intercept))**2 for a,b in zip(x,y))
    total=sum((b-my)**2 for b in y)
    r2=1-residual/total if total else 0
    loss=-intercept/slope if slope>0 else math.inf
    green=cycle["end"]-cycle["start"]
    if slope<=0 or r2<.9 or not 0<=loss<green:
        return {"status":"NOT VERIFIED","reason":"unstable_discharge_fit_or_invalid_startup_intercept","r_squared":r2}
    effective=green-loss
    return dict(status="CONDITIONAL_ESTIMATE",method="cumulative_count_linear_extrapolation",
                saturation_flow_veh_per_h=slope*3600,actual_green_s=green,
                estimated_startup_loss_s=loss,estimated_effective_green_s=effective,
                capacity_veh_per_h=slope*3600*effective/cycle["cycle_s"],r_squared=r2,
                assumption="no amber end gain; fixed-time lane group; not an empirical calibration")
