"""Incremental LOS23 publication by the live Gold owner, separate from final studies."""
from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
from de.los23.operational import annotate
import json
import logging

from de.los23.actuated import fixed_plan
from de.los23.model import inventory, report
from de.los23.observe import buckets
from de.los23.windows import interval_counts, window_lanes

log = logging.getLogger(__name__)


def read_minutes(folder, model, end):
    boundaries = {}
    for second in range(60, end + 1, 60):
        record = json.loads((folder / f"minute-{second}.json").read_text(encoding="utf8"))
        if (record["run"] != folder.parent.name or record["end"] != second
                or record["network"] != model["network_sha256"]):
            raise ValueError("LOS23 boundary identity mismatch")
        record["counts"] = {k: {key: Counter(row[key]) for key in buckets()}
                            for k, row in record["counts"].items()}
        boundaries[second] = record
    return boundaries


def snapshot(folder, end):
    model = inventory(folder / "intersection.net.xml", estimate=True, fit=True)
    fixed_plan(model)
    boundaries = read_minutes(folder, model, end)

    @lru_cache(maxsize=None)
    def period(start, stop):
        errors, conditions = defaultdict(set), defaultdict(set)
        for t in range(start + 60, stop + 1, 60):
            for key, codes in boundaries[t]["errors"].items():
                errors[key].update(codes)
            for node, names in boundaries[t]["conditions"].items():
                conditions[node].update(names)
        before = boundaries[start]["counts"] if start else {}
        counts = interval_counts(before, boundaries[stop]["counts"])
        width = stop - start
        result = report(model, counts, errors, width, width // 60, g14=True)
        return dict(start=start, end=stop, lanes=window_lanes(result),
                    conditions={k: sorted(v) for k, v in conditions.items()})

    manifest = folder.parent / "run_manifest.json"
    measurement = json.loads(manifest.read_text(encoding="utf8")).get("measurement", {}) if manifest.is_file() else {}
    warmup = measurement.get("warmup_duration", 120)
    if not isinstance(warmup, (int, float)) or warmup < 0:
        warmup = 120

    windows = [period(t-width, t) for t in boundaries for width in (60, 300) if width <= t]
    total = period(0, end)
    for window in windows:
        annotate(window, boundaries, period, warmup_end=warmup)
    if end not in (60, 300):
        annotate(total, boundaries, period)
    total = dict(total, lanes=[dict(l) for l in total["lanes"]])
    for lane in total["lanes"]:
        lane["stages"] = {"report": {k: lane[k] for k in ("los", "delay", "reasons", "floor", "fit", "g14")}}
    return dict(schema="los23.v1", operationalVersion=2, progressive=True, seconds=end, cycles=end // 60,
                demand={"simulation_run_id": folder.parent.name}, network=model["network_sha256"],
                windows=windows, lanes=total["lanes"], conditions=total["conditions"],
                coverage={"report": sum(bool(l["los"]) for l in total["lanes"])})


class MinutePublisher:
    def __init__(self):
        self.published = {}

    def refresh(self, gold, run_dir, verify):
        folder = run_dir / "los23"
        run_id = run_dir.name
        try:
            end = self.published.get(run_id, 0)
            if not (folder / f"minute-{end+60}.json").is_file():
                return
            while (folder / f"minute-{end+60}.json").is_file():
                end += 60
            # One stable live row per run. Never overwrite a completed study.
            key = sha256(("los23-live:" + run_id).encode()).hexdigest()
            table = f"{gold.database}.gold_los23_studies_v1"
            found = gold.client.query(
                f"SELECT JSONExtractUInt(payload, 'seconds'), JSONExtractUInt(payload, 'operationalVersion') "
                f"FROM {table} FINAL WHERE study_id={{id:String}}", parameters={"id": key}).result_rows
            if not found or found[0][0] < end or (found[0][0] == end and found[0][1] < 2):
                data = snapshot(folder, end)
                payload = json.dumps(data, allow_nan=False, separators=(",", ":"))
                if not verify():
                    return
                gold.client.insert(table, [[key, payload]], column_names=["study_id", "payload"])
                log.info("LOS23 %s through %ss: %s/23", run_id, end, data["coverage"]["report"])
            self.published[run_id] = end
        except Exception:
            log.exception("LOS23 publication failed for %s; retrying next poll", run_id)
