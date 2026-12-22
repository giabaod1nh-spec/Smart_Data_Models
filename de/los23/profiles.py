"""Opt-in OD experiments, isolated from the shared demand registry."""
import json
from copy import deepcopy
from pathlib import Path
import runpy


# Each tuple is (controlled incoming edge, mandatory waypoint, exit).
# North C continues south through M and B. The reverse path starts south of B.
THROUGH = {
    "a_main": ("408246393#6", "408246393#7", "408246393#8"),
    "a_west_local": ("35114553#3", "694973742#5", "-35113201"),
    "b_main": ("654858471#8", "654858471#9", "1222962347#0"),
    "b_east_main": ("-694942823", "-694973742#0", "-35114553#0"),
    "b_south_west": ("-1179966753#0", "-35113721#5", "193616433#1"),
    "b_south_mid": ("654858471#8", "654858471#9", "1222962347#0"),
    "c_main": ("658328100#2", "658328100#3", "658328100#6"),
    "d_main": ("1267138238#1", "326771005#0", "326771005#3"),
    "d_north_local": ("-658328100#3", "-658328100#2", "-1184372244#1"),
    "c_north": ("35113721#4", "35113721#10", "1179966753#4"),
}


class StudyRegistry:
    def __init__(self, registry, profile):
        if profile not in {"mixed", "through", "corridors", "linked"}:
            raise ValueError("Unknown LOS study")
        self.profile = profile
        self.sources = deepcopy(registry.boundary_sources())
        self.targets = dict(registry.demand_profile("normal")["source_targets"])
        self.policy = registry.insertion_policy()
        self.composition = registry.export_effective_config()["composition"]
        if set(self.sources) != set(THROUGH) - {"c_north"} or sum(self.targets.values()) != 4800:
            raise ValueError("Expected the nine-source normal profile")
        self.sources["c_north"] = dict(source_edge="35113721#0", baseline_veh_per_hour=0,
                                       demand_scope_node="C")
        self.targets["c_main"] -= 120
        self.targets["c_north"] = 120
        if profile in {"through", "corridors", "linked"}:
            for sid in THROUGH:
                self.corridor(sid, sid)
            self.split("c_main", "d_main", 360)
            if profile == "linked":
                # At downstream junction 411926607, only the leftmost lane
                # continues to 1222962347#0. Lanes 0/1 lead towards A.
                self.corridor("b_south_mid", "b_south_mid", destination="408246393#8")
                self.corridor("c_main_branch", "d_main", via="654858471#5", destination="408246393#8")
            if profile == "corridors":
                # East B has a three-lane entry. Its existing feeder comes
                # from a single left turn. Add the boundary approach and
                # one right-hand feeder from D; leave lane choice to SUMO.
                self.targets["b_main"] -= 300
                self.targets["b_boundary"] = 300
                self.sources["b_boundary"] = dict(source_edge="654858471#4",
                    baseline_veh_per_hour=0, demand_scope_node="B")
                self.corridor("b_boundary", "b_main")
                self.corridor("c_main_branch", "d_main", via="654858471#5", destination="1222962347#0")
        else:
            self.corridor("c_north", "c_north")
            self.split("a_west_local", "a_west_local", 120)
            self.split("b_south_west", "b_south_west", 120)
        if (set(self.targets) != set(self.sources) or sum(self.targets.values()) != 4800
                or any(self.targets[k] < s["baseline_veh_per_hour"] for k, s in self.sources.items())):
            raise ValueError("Invalid LOS source budget")

    def split(self, donor, route, rate):
        sid = donor + "_branch"
        self.targets[donor] -= rate
        self.targets[sid] = rate
        self.sources[sid] = dict(source_edge=self.sources[donor]["source_edge"],
                                 baseline_veh_per_hour=0,
                                 demand_scope_node=self.sources[donor]["demand_scope_node"])
        self.corridor(sid, route)

    def corridor(self, sid, route, *, via=None, destination=None):
        incoming, default_via, exit_edge = THROUGH[route]
        via = via or default_via
        exit_edge = destination or exit_edge
        from configuration.network_topology import EDGE_BY_ID
        self.sources[sid].update(turn_from_edge=incoming,
            turn_at_junction=EDGE_BY_ID[incoming]["to"], to_edge=exit_edge,
            route_distribution={sid + "_straight": 1.},
            destinations=[dict(movement="straight", weight=1., turn_edge=via, to_edge=exit_edge)])

    def boundary_sources(self):
        return self.sources

    def demand_profile(self, name):
        if name != "normal":
            fallback = getattr(self, "_fallback_registry", None)
            if fallback is None:
                raise ValueError("Study only supports normal inputs")
            original = fallback.demand_profile(name)
            targets = {k: original["source_targets"].get(k, 0) for k in self.sources}
            if self.profile == "mixed" and name in ("morning_peak", "evening_peak"):
                # Keep the mixed feeders within each donor's configured budget.
                for feeder, donor in (("c_north", "c_main"), ("a_west_local_branch", "a_west_local"),
                                      ("b_south_west_branch", "b_south_west")):
                    targets[feeder] = self.targets[feeder]
                    targets[donor] -= targets[feeder]
            return {**original, "source_targets": targets}
        return dict(source_targets=self.targets)

    def export_effective_config(self):
        return dict(composition=self.composition)

    def insertion_policy(self):
        return self.policy

    def save(self, folder):
        (folder / "demand-profile.json").write_text(json.dumps({k: v for k, v in vars(self).items() if not k.startswith("_")}, indent=2), encoding="utf8")


def private_actuator(reg, *, fallback_registry=None):
    if fallback_registry is not None:
        reg._fallback_registry = fallback_registry
    # Load the unmodified actuator into its own namespace. Only this private
    # copy reads the study registry; the runtime singleton stays untouched.
    from actuators import demand
    module = runpy.run_path(str(Path(demand.__file__)))
    cls = module["ScenarioDemandActuator"]
    scope = cls.__init__.__globals__
    if scope is vars(demand):
        raise RuntimeError("Study actuator must not share the live registry")
    scope["get_registry"] = lambda: reg
    act = cls(seed=reg.policy["demand_seed"])
    act.set_profile("normal")
    act._baseline_owned = True
    return act
