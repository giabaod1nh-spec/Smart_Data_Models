"""Small, visual-only warning triangles placed inside the affected SUMO lane."""
from __future__ import annotations

import logging
import math

log = logging.getLogger(__name__)


def _geometry(t, lane, position):
    points = t.lane.getShape(lane)
    lengths = [0.0]
    for a, b in zip(points, points[1:]):
        lengths.append(lengths[-1] + math.dist(a, b))
    if len(points) < 2 or lengths[-1] <= 0:
        raise ValueError(f"No lane geometry for marker: {lane}")
    distance = max(0.0, min(1.0, position / t.lane.getLength(lane))) * lengths[-1]
    for i in range(1, len(points)):
        if lengths[i] >= distance and lengths[i] > lengths[i - 1]:
            a, b = points[i - 1], points[i]
            ratio = (distance - lengths[i - 1]) / (lengths[i] - lengths[i - 1])
            heading = math.atan2(b[1] - a[1], b[0] - a[0])
            return (a[0] + ratio * (b[0] - a[0]),
                    a[1] + ratio * (b[1] - a[1]), heading)
    raise ValueError(f"No usable lane segment for marker: {lane}")


class EventMarkers:
    """Own compact lane annotations; display failures never change traffic."""

    def __init__(self, kind):
        self.kind = kind
        self.by_node = {}

    def clear(self, t, node):
        state = self.by_node.pop(node, None)
        if not state:
            return
        for marker_id in state["polygons"]:
            try:
                t.polygon.remove(marker_id)
            except Exception as error:
                log.warning("Cannot remove marker %s: %s", marker_id, error)

    def show(self, t, node, lane):
        if node in self.by_node:
            return
        state = {"polygons": [], "lane": lane}
        self.by_node[node] = state
        try:
            x, y, heading = _geometry(t, lane, t.lane.getLength(lane) / 2)
            # At most 2.4 m; never wider than the affected lane.
            size = min(2.4, t.lane.getWidth(lane) * .8)
            ux, uy = math.cos(heading), math.sin(heading)
            vx, vy = -uy, ux

            def shape(points):
                return [(x + size * (a * ux + b * vx),
                         y + size * (a * uy + b * vy)) for a, b in points]

            def polygon(name, points, color, layer):
                marker_id = f"event_{self.kind}_{node}_{name}"
                t.polygon.add(marker_id, shape(points), color=color, fill=True,
                              polygonType=f"{self.kind}_marker", layer=layer)
                state["polygons"].append(marker_id)

            polygon("border", [(.55, 0), (-.4, -.5), (-.4, .5)], (220, 38, 38, 255), 112)
            polygon("fill", [(.36, 0), (-.29, -.34), (-.29, .34)], (255, 232, 120, 255), 113)
            polygon("bang", [(.2, -.045), (.2, .045), (-.1, .035), (-.1, -.035)],
                    (25, 25, 25, 255), 114)
            polygon("dot", [(-.17, -.045), (-.17, .045), (-.25, .045), (-.25, -.045)],
                    (25, 25, 25, 255), 114)
        except Exception as error:
            self.clear(t, node)
            log.warning("%s visual marker skipped at %s: %s", self.kind, node, error)
