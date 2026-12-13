"""CSV reader and chart aggregation shared by local and FastAPI servers."""

import csv
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path


CSV_COLUMN_MAP = {
    "power_total": "P_total", "power_r": "P_r", "power_y": "P_y", "power_b": "P_b",
    "pf_avg": "Pf_avg", "pf_r": "Pf_r", "pf_y": "Pf_y", "pf_b": "Pf_b",
    "s_total": "S_t", "s_r": "S_r", "s_y": "S_y", "s_b": "S_b",
    "vl_avg": "Vl_avg", "v_ry": "V_ry", "v_yb": "V_yb", "v_br": "V_br",
    "vln_avg": "Vln_avg", "v_r": "V_r", "v_y": "V_y", "v_b": "V_b",
    "i_total": "I_t", "i_r": "I_r", "i_y": "I_y", "i_b": "I_b",
    "frequency": "Freq", "energy": "Energy", "vah": "Vah",
}
AVERAGE_FIELDS = [field for field in CSV_COLUMN_MAP if field not in {"energy", "vah"}]
_CACHE = {}


def read_samples(csv_path):
    path = Path(csv_path).expanduser()
    if any(char in path.name for char in "*?["):
        paths = sorted(candidate.resolve() for candidate in path.parent.glob(path.name))
    else:
        paths = [path.resolve()] if path.is_file() else []
    if not paths:
        raise FileNotFoundError(f"No CSV file found for: {path}")

    signature = tuple(
        (str(candidate), candidate.stat().st_mtime_ns, candidate.stat().st_size)
        for candidate in paths
    )
    cache_key = str(path)
    cached = _CACHE.get(cache_key)
    if cached and cached[0] == signature:
        return cached[1]

    rows = []
    for candidate in paths:
        with candidate.open("r", newline="", encoding="utf-8-sig") as csv_file:
            reader = csv.DictReader(csv_file)
            required = {"Timestamp", "MeterID", *CSV_COLUMN_MAP.values()}
            missing = required.difference(reader.fieldnames or [])
            if missing:
                raise ValueError(
                    f"{candidate.name} is missing columns: {', '.join(sorted(missing))}"
                )

            for raw in reader:
                try:
                    timestamp = datetime.fromisoformat(raw["Timestamp"].strip())
                    if timestamp.tzinfo is None:
                        timestamp = timestamp.astimezone()
                    sample = {
                        "timestamp": timestamp.astimezone(timezone.utc),
                        "meter_id": int(raw["MeterID"]),
                    }
                    sample.update({
                        field: float(raw[column])
                        for field, column in CSV_COLUMN_MAP.items()
                    })
                    if all(math.isfinite(sample[field]) for field in CSV_COLUMN_MAP):
                        rows.append(sample)
                except (AttributeError, TypeError, ValueError):
                    # Ignore malformed or partial lines while the logger appends.
                    continue

    rows.sort(key=lambda row: row["timestamp"])
    _CACHE[cache_key] = (signature, rows)
    return rows


def series_from_csv(csv_path, range_name, meter_id, seconds, bucket_seconds):
    samples = [row for row in read_samples(csv_path) if row["meter_id"] == meter_id]
    if not samples:
        return {
            "meter_id": meter_id,
            "range": range_name,
            "bucket_seconds": bucket_seconds,
            "sample_count": 0,
            "latest": None,
            "rows": [],
        }

    # Anchor offline CSV ranges to the newest sample so older recordings graph.
    cutoff = samples[-1]["timestamp"] - timedelta(seconds=seconds)
    buckets = {}
    for sample in samples:
        if sample["timestamp"] < cutoff:
            continue
        bucket_start = int(sample["timestamp"].timestamp()) // bucket_seconds * bucket_seconds
        bucket = buckets.setdefault(
            bucket_start,
            {"count": 0, "sums": {field: 0.0 for field in AVERAGE_FIELDS}, "last": {}},
        )
        bucket["count"] += 1
        for field in AVERAGE_FIELDS:
            bucket["sums"][field] += sample[field]
        bucket["last"] = {field: sample[field] for field in ("energy", "vah")}

    rows = []
    for bucket_start, bucket in sorted(buckets.items()):
        rows.append({
            "sample_time": datetime.fromtimestamp(bucket_start, timezone.utc).isoformat(),
            **{
                field: bucket["sums"][field] / bucket["count"]
                for field in AVERAGE_FIELDS
            },
            **bucket["last"],
        })

    latest = dict(samples[-1])
    latest["timestamp"] = latest["timestamp"].isoformat()
    return {
        "meter_id": meter_id,
        "range": range_name,
        "bucket_seconds": bucket_seconds,
        "sample_count": len(rows),
        "latest": latest,
        "rows": rows,
    }
