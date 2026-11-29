"""Evaluate frozen pressure candidates against independent SUMO phase/trajectory references."""

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from contracts.observation_schedule import TICKS_PER_SECOND
from de.gold_runtime.stage_a_oracle import expected_windows, read_source

WEIGHTS = (25, 50, 75)
HIGH_THRESHOLDS = (50, 60, 70, 80)
FALSE_HIGH_LIMIT = 0.10
MISSED_LIMIT = 0.20


def evidence(outbox, reference, *, validate_identity=True, source_profiles=None, input_lineage=None):
    outbox = Path(outbox).resolve(strict=True)
    raw = reference.read_bytes()
    if len(raw) > 1024 * 1024:
        raise ValueError("Calibration reference exceeds its safety cap")
    document = json.loads(raw)
    schedule, cutoff, samples, counts = read_source(outbox)
    if (document["run_id"], document["manifest"]) != (schedule.run_id, schedule.manifest_digest):
        raise ValueError("Calibration reference belongs to another retained run")
    if validate_identity:
        from de.silver.archive_resolver import ArchiveResolver
        from de.silver.observation_archive import VerifiedObservationArchive

        context = ArchiveResolver(outbox.parent).resolve(schedule.run_id, schedule.topology_digest, schedule.generation)
        if context.manifest.get("stage_a_detector_profile", {}).get("version") == "stage_a_detector_geometry_v3_fixed_lane":
            raise ValueError("Legacy fixed lane profile has unqualified native units; do not calibrate it")
        if context.manifest.get("stage_a_detector_profile", {}).get("version") == "stage_a_detector_geometry_v2" and any(
                metrics.get("occupancy", (None, None))[1] == "lane_percent_v2"
                for _, directions in samples.values() for metrics in directions.values()):
            raise ValueError("Legacy SUMO lane Occupancy has unqualified native units; do not calibrate it")
        if (context.manifest_identity != schedule.manifest_digest or not context.manifest.get("stage_a_calibration_reference")
                or context.manifest.get("sumo_seed") != document["seed"]
                or context.manifest.get("demand_scale") != document["demand_scale"]
                or not context.manifest.get("stage_a_detector_profile")):
            raise ValueError("Calibration reference lacks the pinned source definition")
        archive = VerifiedObservationArchive(outbox.parent, context)
        with closing(sqlite3.connect(outbox.as_uri() + "?mode=ro", uri=True)) as db:
            measurement = db.execute("SELECT sequence,index_digest FROM observation_measurement_revision "
                                     "ORDER BY sequence DESC LIMIT 1").fetchone()
            journal = db.execute("SELECT sequence,digest FROM observation_schedule_journal "
                                 "ORDER BY sequence DESC LIMIT 1").fetchone()
        if (measurement != (counts["measurement_objects"], archive.head["measurementDigest"])
                or archive.head["measurementSequence"] != counts["measurement_objects"]
                or journal != (archive.head["sequence"], archive.head["segmentDigest"])):
            raise ValueError("Calibration source changed or has an unexported archive prefix")
        archive.revalidate()
        if input_lineage is not None:
            input_lineage.append(dict(run_id=schedule.run_id, generation=schedule.generation,
                manifest=schedule.manifest_digest, schedule_id=schedule.schedule_id,
                archive_head_digest=sha256(archive.head_bytes).hexdigest(),
                measurement_sequence=measurement[0], measurement_index_digest=measurement[1],
                schedule_sequence=journal[0], schedule_digest=journal[1]))
        if source_profiles is not None:
            profile = context.manifest["stage_a_detector_profile"]
            source_profiles[profile["digest"]] = profile.get("occupancy", {}).get("method")
    lookup = {(item["intersection"], item["direction"]): item["observations"] for item in document["measurements"]}
    rows = {}
    for duration in (60, 300):
        output = []
        for start, metrics in expected_windows(schedule, cutoff, samples, duration):
            lo, hi = start * TICKS_PER_SECOND, (start + duration) * TICKS_PER_SECOND
            for (grain, node, direction), window in metrics.items():
                if grain != "direction":
                    continue
                truth = [item["label"] for item in lookup.get((node, direction), ())
                         if lo <= item["started_tick"] < item["ended_tick"] <= hi]
                if "BOTTLENECK" in truth:
                    label = "BOTTLENECK"
                elif truth and set(truth) == {"NORMAL_RED"}:
                    label = "NORMAL_RED"
                else:
                    continue
                occ, ratio = window["occupancy_mean"], window["stopped_ratio"]
                values = ((occ["value"], ratio["value"]) if occ["status"] == ratio["status"] == "OK" else None)
                output.append((label, values))
        rows[duration] = output
    return document["seed"], document["demand_scale"], sha256(raw).hexdigest(), rows


def evaluate(rows, weight, high_threshold):
    counts = Counter()
    for label, values in rows:
        counts[label] += 1
        if values is None:
            counts["unavailable_" + label] += 1
            continue
        occupancy, ratio = values
        high = weight * occupancy + (100 - weight) * ratio >= 100 * high_threshold
        counts[("tp" if high else "fn") if label == "BOTTLENECK" else ("fp" if high else "tn")] += 1
    normal, bottleneck = counts["NORMAL_RED"], counts["BOTTLENECK"]
    false_high = counts["fp"] / normal if normal else None
    missed = (counts["fn"] + counts["unavailable_BOTTLENECK"]) / bottleneck if bottleneck else None
    # Both labels and fully scored reference windows are necessary for qualification.
    qualified = (false_high is not None and missed is not None and false_high <= FALSE_HIGH_LIMIT
                 and missed <= MISSED_LIMIT and not counts["unavailable_NORMAL_RED"]
                 and not counts["unavailable_BOTTLENECK"])
    return dict(counts=dict(counts), false_high=false_high, missed_bottleneck=missed, meets_targets=qualified)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calibration", nargs=2, action="append", required=True, metavar=("OUTBOX", "REFERENCE"))
    parser.add_argument("--holdout", nargs=2, action="append", required=True, metavar=("OUTBOX", "REFERENCE"))
    parser.add_argument("--candidate", nargs=2, metavar=("OCCUPANCY_WEIGHT", "HIGH_THRESHOLD"),
                        help="Evaluate one candidate fixed before a fresh holdout")
    parser.add_argument("--high-300", type=float, help="Owner-authorized 300s threshold for this fixed candidate")
    args = parser.parse_args()
    if args.high_300 is not None and (not args.candidate or not 0 < args.high_300 <= 100):
        parser.error("--high-300 requires a fixed candidate and a threshold in (0,100]")
    source_profiles = {}
    input_lineage = []
    calibration, holdout = [[evidence(*(Path(p).resolve(strict=True) for p in pair), source_profiles=source_profiles,
                                     input_lineage=input_lineage)
                            for pair in group]
                            for group in (args.calibration, args.holdout)]
    if len(source_profiles) != 1:
        raise ValueError("Calibration and holdout require the same pinned measurement profile")
    profile_digest, occupancy_method = next(iter(source_profiles.items()))
    if {item[0] for item in calibration} & {item[0] for item in holdout}:
        raise ValueError("Holdout must use an independent seed")
    result = []
    if args.candidate:
        try:
            candidate = int(args.candidate[0]), float(args.candidate[1])
        except ValueError:
            parser.error("Candidate requires an integer occupancy weight and a numeric high threshold")
        candidates = [candidate]
    else:
        candidates = [(w, h) for w in WEIGHTS for h in HIGH_THRESHOLDS]
    for weight, threshold in candidates:
        if not 0 <= weight <= 100 or not 0 < threshold <= 100:
            raise ValueError("Candidate is outside the evaluation contract")
        scores = {split: {duration: evaluate(
            [row for _, _, _, windows in group for row in windows[duration]], weight,
            args.high_300 if duration == 300 and args.high_300 is not None else threshold)
            for duration in (60, 300)} for split, group in (("calibration", calibration), ("holdout", holdout))}
        result.append(dict(occupancy_weight=weight, stopped_ratio_weight=100-weight, high_threshold=threshold,
                           **scores))
        if args.high_300 is not None:
            result[-1]["high_threshold_300"] = args.high_300
        if occupancy_method is not None:
            result[-1]["occupancy_method"] = occupancy_method
    print(json.dumps(dict(reference_inputs=[(seed, scale, digest) for seed, scale, digest, _ in calibration + holdout],
                          source_profile_digest=profile_digest,
                          source_input_lineage=input_lineage,
                          false_high_limit=FALSE_HIGH_LIMIT, missed_limit=MISSED_LIMIT, candidates=result), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
