"""Internal equivalence analytics from R07; independent of PCU and SUMO insertion."""
import math

# ASCE primary abstract verified 2026-11-29. Motorcycle is the reference unit.
REFERENCE_ID="R07"
COEFFICIENTS={"motorcycle":1.0,"bicycle":1.4,"car":3.4,"minibus":8.3,"bus":10.5,"truck":None}


def meu_flow(counts, duration_s):
    if not math.isfinite(duration_s) or duration_s <= 0:
        raise ValueError("measurement duration must be positive and finite")
    if any(not isinstance(n,int) or isinstance(n,bool) or n<0 for n in counts.values()):
        raise ValueError("vehicle counts must be nonnegative integers")
    total=sum(counts.values())
    unknown={kind:n for kind,n in counts.items() if n and COEFFICIENTS.get(kind) is None}
    known_count=sum(n for kind,n in counts.items() if COEFFICIENTS.get(kind) is not None)
    partial=sum(n*COEFFICIENTS[kind] for kind,n in counts.items() if COEFFICIENTS.get(kind) is not None)*3600/duration_s
    return dict(vehicle_count=total,vehicle_counts_by_type=dict(counts),flow_veh_per_h=total*3600/duration_s,
                partial_flow_meu_per_h=partial,complete_flow_meu_per_h=None if unknown else partial,
                coefficient_coverage=known_count/total if total else None,unknown_counts=unknown,
                reference_id=REFERENCE_ID,coefficient_status="PRIMARY_ABSTRACT_VERIFIED")
