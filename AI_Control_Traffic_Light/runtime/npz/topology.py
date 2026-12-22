"""Derive RL adjacency/corridors from the same SUMO edge/connection catalog."""
import json
from collections import defaultdict, deque
from AI_Control_Traffic_Light.utils.path_setup import visualize_dir

PHASE_NAMES = ["NS_GREEN", "NS_YELLOW", "EW_GREEN", "EW_YELLOW"]
ACTION_NAMES = ["KEEP_CURRENT_PHASE", "SWITCH_TO_NEXT_PHASE"]
NODE_TO_DISPLAY = {"A": "Node1", "B": "Node6", "C": "Node7", "D": "Node4", "M": "Node3"}
NODE_ALIASES = {label: node for node, label in NODE_TO_DISPLAY.items()}
NODE_ALIASES.update({label.lower(): node for label, node in list(NODE_ALIASES.items())})

def resolve_node_id(node_id):
    return NODE_ALIASES.get(node_id, node_id)

def display_node_id(node_id):
    return NODE_TO_DISPLAY.get(node_id, node_id)

def derive_corridors(catalog):
    successors = defaultdict(set)
    for c in catalog["connections"]:
        successors[c["from"]].add(c["to"])
    edges = {e["id"]: e for e in catalog["edges"]}
    approach_owner = {}
    for node, tls in catalog["node_to_tls"].items():
        for direction, edge in catalog["approach_edges"][tls].items():
            approach_owner[edge] = (node, direction)
    links = {}
    for source, tls in catalog["node_to_tls"].items():
        for first in catalog["outgoing_edges"][tls]:
            # The reverse approach identifies the compass side of this exit.
            side = next((d for d, e in catalog["approach_edges"][tls].items()
                         if edges[e]["from"] == edges[first]["to"]), None)
            queue = deque([(first, (first,))])
            visited = set()
            while queue:
                edge, path = queue.popleft()
                if edge in visited:
                    continue
                visited.add(edge)
                if edge in approach_owner:
                    target, approach = approach_owner[edge]
                    if target != source:
                        if side is None:
                            a, b = catalog["node_locations"][source], catalog["node_locations"][target]
                            dx, dy = b["x"] - a["x"], b["y"] - a["y"]
                            direction = ("East" if dx > 0 else "West") if abs(dx) > abs(dy) else ("North" if dy > 0 else "South")
                        else:
                            direction = side
                        key = (source, target, direction, approach)
                        links.setdefault(key, {"source": source, "target": target,
                            "direction": direction, "approach": approach, "edges": list(path)})
                    continue  # never infer a corridor through another controlled node
                for nxt in sorted(successors[edge]):
                    queue.append((nxt, path + (nxt,)))
    return list(links.values())

with (visualize_dir() / "generated/network_topology_catalog.json").open(encoding="utf-8") as stream:
    _CATALOG = json.load(stream)
CORRIDORS = derive_corridors(_CATALOG)
NEIGHBOR_GRAPH = {n: [] for n in _CATALOG["node_to_tls"]}
DOWNSTREAM_CORRIDORS = {n: [] for n in NEIGHBOR_GRAPH}
for link in CORRIDORS:
    a, b = link["source"], link["target"]
    DOWNSTREAM_CORRIDORS[a].append((link["direction"], b, link["approach"]))
    if b not in NEIGHBOR_GRAPH[a]:
        NEIGHBOR_GRAPH[a].append(b)
    if a not in NEIGHBOR_GRAPH[b]:
        NEIGHBOR_GRAPH[b].append(a)
for neighbors in NEIGHBOR_GRAPH.values():
    neighbors.sort()

def neighbors_of(node_id):
    return list(NEIGHBOR_GRAPH.get(resolve_node_id(node_id), []))
