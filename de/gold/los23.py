"""Isolated Gold batch for completed LOS23 mixed studies. No live-run writes."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
from urllib.request import Request, urlopen

from de.gold.delay import motor_los
from de.los23.model import inventory

TABLE = "smart_traffic.gold_los23_studies_v1"
MODES = dict(strict="STRICT_TCCS", floor="ESTIMATED_TCCS", fit="KASA_ESTIMATE", report="EXTENDED_STUDY")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def snapshot(folder):
    def read(stem):
        return json.loads((folder / (stem + ".json")).read_text(encoding="utf8"))
    reports = {k: read(k) for k in MODES}
    final = reports["report"]
    demand = read("observed-demand")
    targets = read("demand-profile")
    require(demand["profile"] == targets["profile"] == "mixed" and
            demand["target_vph"] == sum(targets["targets"].values()) == 4800 and
            min(targets["targets"].values()) >= 0 and demand["route_failures"] == 0, "Invalid mixed demand")
    net = folder / "intersection.net.xml"
    network = hashlib.sha256(net.read_bytes()).hexdigest()
    require(network == final["inputs"][net.name], "Network mismatch")
    lanes = {x["lane_id"]: x for x in inventory(net)["lanes"]}
    require(final["cycles"] > 0 and final["seconds"] == 60 * final["cycles"] and
            final["g14_enabled"] and final["collision_quality"]["status"] in ("CLEAR", "WARNING_RETAINED"),
            "Incomplete study")
    rows = {}
    for key, expected in MODES.items():
        report = reports[key]
        require(report["radius_mode"] == expected and report["actuator"] == demand and
                report["measured"] == len(lanes) == len(report["rows"]) and
                all(report[k] == final[k] for k in ("seconds", "cycles", "inputs", "collision_quality", "step_s")) and
                not any((report["baseline_differences"] or {}).values()), "Mismatched study")
        seen = set()
        for r in report["rows"]:
            lid = r["lane"]
            require(lid in lanes and lid not in seen and r["measured"] and
                    (r["node"], r["approach"]) == (lanes[lid]["intersection_id"], lanes[lid]["approach_id"]),
                    "Unexpected lane")
            seen.add(lid)
            grade = r["los"]
            if grade is not None:
                require(r["q"] > 0 and not r["reasons"] and math.isfinite(r["delay_s"]) and
                        motor_los(r["delay_s"])["value"] == grade, "Invalid LOS")
            obs = [(m["id"], m["counts"], m["phases"]) for m in r["movements"]]
            lane = rows.setdefault(lid, dict(id=lid, node=r["node"], approach=r["approach"],
                                   served=r["research"]["served"], q=r["q"], obs=obs, stages={}))
            require(lane["obs"] == obs and lane["q"] == r["q"], "Different observations")
            lane["stages"][key] = dict(los=grade, delay=r["delay_s"], reasons=r["reasons"],
                                        floor=r["uses_radius_floor"], fit=r["uses_fit"], g14=r.get("uses_g14", False))
        require(sum(bool(r["los"]) for r in report["rows"]) == report["valid"] ==
                final["coverage_stages"][key], "Coverage mismatch")
    for lane in rows.values():
        del lane["obs"]
    windows = final.get("lane_windows", [])
    for window in windows:
        require(0 <= window["start"] < window["end"] <= final["seconds"] and
                window["end"]-window["start"] in (60, 300) and
                len(window["lanes"]) == len(lanes) and {l["id"] for l in window["lanes"]} == lanes.keys(),
                "Invalid LOS window")
        for lane in window["lanes"]:
            require((lane["node"], lane["approach"]) == (rows[lane["id"]]["node"], rows[lane["id"]]["approach"])
                    and (lane["los"] is None or (lane["q"] > 0 and not lane["reasons"]
                         and lane["los"] == motor_los(lane["delay"])["value"])), "Invalid window grade")
    return dict(schema="los23.v1", windows=windows, name=demand.get("simulation_run_id") or folder.resolve().name, network=network,
                seconds=final["seconds"], cycles=final["cycles"], demand=demand,
                collisions=final["collision_quality"]["count"], coverage=final["coverage_stages"],
                lanes=list(rows.values()))


def publish(folder):
    data = snapshot(folder)
    # Keep the validated study intact. Give Analytics the same operational
    # windows it saw live even when Spring switches to the final study.
    if (folder / f"minute-{data['seconds']}.json").is_file():
        from de.gold_runtime.los23_stream import snapshot as operational_snapshot
        data["operational"] = operational_snapshot(folder, data["seconds"])
    encode = lambda obj: json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    study_id = hashlib.sha256(encode(data)).hexdigest()
    host = os.getenv("CLICKHOUSE_HOST", "127.0.0.1")
    port = int(os.getenv("CLICKHOUSE_PORT", "8123"))
    headers = {"X-ClickHouse-User": os.getenv("GOLD_ANALYTICS_WRITER_USER", "gold_analytics_writer"),
               "X-ClickHouse-Key": os.getenv("GOLD_ANALYTICS_WRITER_PASSWORD", "")}

    def query(body):
        req = Request(f"http://{host}:{port}/", data=body, headers=headers)
        with urlopen(req, timeout=15) as response:
            return response.read().strip()

    payload = encode(data)
    (folder / "dashboard.json").write_bytes(payload)
    check = f"SELECT payload FROM {TABLE} WHERE study_id='{study_id}' LIMIT 1 FORMAT RawBLOB".encode()
    if not query(check):
        query(f"INSERT INTO {TABLE} (study_id,payload) FORMAT JSONEachRow\n".encode()
              + encode(dict(study_id=study_id, payload=payload.decode())))
    require(query(check) == payload, "Gold read-back mismatch")
    print("Verified Gold LOS23", study_id, data["coverage"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    publish(parser.parse_args().folder)
