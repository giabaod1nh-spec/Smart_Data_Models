"""Read-only capacity boundaries; never sums serial segment capacities."""
import xml.etree.ElementTree as ET
from pathlib import Path


def capacity_inventory(asset_root, runtime_audit, registry):
    asset_root=Path(asset_root)
    root=ET.parse(asset_root/"intersection.net.xml").getroot()
    junctions={j.get("id"):dict(j.attrib) for j in root.findall("junction")}
    edges={}
    lanes={}
    for edge in root.findall("edge"):
        if edge.get("function")=="internal":
            continue
        row=dict(edge.attrib)
        row["lanes"]=[]
        for lane in edge.findall("lane"):
            lid=lane.get("id")
            data={**dict(lane.attrib),**runtime_audit["lanes"][lid]}
            data["edge"]=edge.get("id")
            data["length"]=float(lane.get("length"))
            lanes[lid]=data
            row["lanes"].append(lid)
        row["lane_count"]=len(row["lanes"])
        row["width_m"]=sum(lanes[l]["width"] for l in row["lanes"])
        row["usable_width_by_vclass_m"]={kind:sum(lanes[l]["width"] for l in row["lanes"]
            if (not lanes[l]["allowed"] or kind in lanes[l]["allowed"]) and kind not in lanes[l]["disallowed"])
            for kind in ("motorcycle","passenger","bus","truck")}
        row["downstream_junction_type"]=junctions.get(row.get("to"),{}).get("type")
        edges[edge.get("id")]=row
    connections=[dict(c.attrib) for c in root.findall("connection") if c.get("from") in edges and c.get("to") in edges]
    groups={}
    for c in connections:
        if not c.get("tl"):
            continue
        lid=c["from"]+"_"+c["fromLane"]
        key=c["tl"]+"/"+lid
        group=groups.setdefault(key,dict(tls=c["tl"],lane=lid,edge=c["from"],connections=[]))
        group["connections"].append(c)
    programs=[dict(id=p.get("id"),program_id=p.get("programID"),type=p.get("type"),
                   cycle_s=sum(float(ph.get("duration")) for ph in p.findall("phase")),
                   phases=[dict(ph.attrib) for ph in p.findall("phase")]) for p in root.findall("tlLogic")]
    cfg=ET.parse(asset_root/"intersection.sumocfg").getroot()
    detector_files=cfg.find("input/additional-files").get("value").split(",")
    detectors=[]
    for name in detector_files:
        detectors.extend(dict(tag=x.tag,**x.attrib) for x in ET.parse(asset_root/name.strip()).getroot())
    return dict(edges=edges,lanes=lanes,junction_types={j:v.get("type") for j,v in junctions.items()},
                connections=connections,lane_groups=groups,signal_programs=programs,detectors=detectors,
                boundary_sources=registry.boundary_sources(),
                scope="one row per directed SUMO edge; lane-group capacities must not be summed across serial roads")
