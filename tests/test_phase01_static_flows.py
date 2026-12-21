"""Verify turn mix ratios implied by generated rou.xml flows."""
from __future__ import annotations

import re
import sys
from collections import defaultdict
from pathlib import Path

VIS = Path(__file__).resolve().parents[1] / "Visualize"
if str(VIS) not in sys.path:
    sys.path.insert(0, str(VIS))

from configuration.model_params import get_registry, reset_registry_for_tests

ROU = VIS / "Visualize" / "intersection.rou.xml"
FLOW_RE = re.compile(
    r'<flow id="(?P<id>[^"]+)" type="[^"]+" from="(?P<fr>[^"]+)" to="(?P<to>[^"]+)" '
    r'[^>]*probability="(?P<probability>[\d.eE+-]+)"[^>]*/>'
)
TRUNK_FLOW_RE = re.compile(r"^(?P<source>[a-z_]+)_(?P<movement>left|straight|right)_(?P<vtype>.+)$")

def _parse_trunk_flows(text: str) -> list[dict]:
    flows = []
    for line in text.splitlines():
        m = FLOW_RE.match(line.strip())
        if not m:
            continue
        fid = m.group("id")
        tm = TRUNK_FLOW_RE.match(fid)
        if not tm:
            continue
        flows.append(
            {
                "id": fid,
                "source": tm.group("source"),
                "movement": tm.group("movement"),
                "to": m.group("to"),
                "vph": float(m.group("probability")) * 3600.0,
            }
        )
    return flows


def test_generated_rou_has_diverse_turn_mix_at_all_tls():
    reset_registry_for_tests()
    sources = get_registry(reload=True).boundary_sources()
    text = ROU.read_text(encoding="utf-8")
    flows = _parse_trunk_flows(text)

    by_tls_turn: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for f in flows:
        tls = sources[f["source"]]["turn_at_junction"]
        by_tls_turn[tls][f["movement"]] += f["vph"]

    for source in sources.values():
        tls = source["turn_at_junction"]
        counts = by_tls_turn[tls]
        total = sum(counts.values())
        assert total > 0, f"{tls}: no inbound turn flows"
        turn_share = (counts.get("left", 0) + counts.get("right", 0)) / total
        assert turn_share >= 0.25, f"{tls}: turn share {turn_share:.2%} too low"


def test_trunk_flows_use_full_od_not_hop_only():
    reset_registry_for_tests()
    reg = get_registry(reload=True)
    sources = reg.boundary_sources()
    text = ROU.read_text(encoding="utf-8")
    flows = _parse_trunk_flows(text)
    assert flows, "expected trunk turn-split flows in rou.xml"

    for f in flows:
        expected = next(
            str(d["to_edge"])
            for d in sources[f["source"]]["destinations"]
            if d["movement"] == f["movement"]
        )
        assert f["to"] == expected, f"flow {f['id']}: expected to={expected!r}, got {f['to']!r}"
