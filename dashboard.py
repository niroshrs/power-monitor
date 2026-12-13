import hmac
import logging
import os
import re
import secrets
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import clickhouse_connect
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from csv_source import series_from_csv


logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("power-dashboard")

CLICKHOUSE_HOST = os.getenv("CLICKHOUSE_HOST", "").strip()
CLICKHOUSE_PORT = int(os.getenv("CLICKHOUSE_PORT", "8123"))
CLICKHOUSE_USER = os.getenv("CLICKHOUSE_USER", "default")
CLICKHOUSE_PASSWORD = os.getenv("CLICKHOUSE_PASSWORD", "")
CLICKHOUSE_DATABASE = os.getenv("CLICKHOUSE_DATABASE", "telemetry")
CLICKHOUSE_SECURE = os.getenv("CLICKHOUSE_SECURE", "false").lower() in {
    "1", "true", "yes", "on"
}
DATA_SOURCE = os.getenv("DATA_SOURCE", "clickhouse").strip().lower()
_csv_path = Path(os.getenv("CSV_PATH", "tf1ss*.csv")).expanduser()
CSV_PATH = _csv_path if _csv_path.is_absolute() else Path(__file__).resolve().parent / _csv_path
DASHBOARD_USER = os.getenv("DASHBOARD_USER", "")
DASHBOARD_PASSWORD = os.getenv("DASHBOARD_PASSWORD", "")
INGEST_TOKEN = os.getenv("INGEST_TOKEN", "")

if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", CLICKHOUSE_DATABASE):
    raise ValueError("CLICKHOUSE_DATABASE must be a simple SQL identifier")
if DATA_SOURCE not in {"clickhouse", "csv"}:
    raise ValueError("DATA_SOURCE must be 'clickhouse' or 'csv'")

TABLE = f"`{CLICKHOUSE_DATABASE}`.`power_meters`"
METRIC_FIELDS = [
    "power_total", "power_r", "power_y", "power_b",
    "pf_avg", "pf_r", "pf_y", "pf_b",
    "s_total", "s_r", "s_y", "s_b",
    "vl_avg", "v_ry", "v_yb", "v_br",
    "vln_avg", "v_r", "v_y", "v_b",
    "i_total", "i_r", "i_y", "i_b",
    "frequency", "energy", "vah",
]
AVERAGE_FIELDS = [field for field in METRIC_FIELDS if field not in {"energy", "vah"}]
RANGES = {
    "15m": (900, 2),
    "1h": (3600, 10),
    "6h": (21600, 30),
    "24h": (86400, 120),
    "7d": (604800, 600),
}

app = FastAPI(title="Power Telemetry", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory="static"), name="static")
basic_auth = HTTPBasic(auto_error=False)
SCHEMA_READY = False


class TelemetrySample(BaseModel):
    timestamp: datetime
    meter_id: int = Field(ge=1, le=247)
    power_total: float
    power_r: float
    power_y: float
    power_b: float
    pf_avg: float
    pf_r: float
    pf_y: float
    pf_b: float
    s_total: float
    s_r: float
    s_y: float
    s_b: float
    vl_avg: float
    v_ry: float
    v_yb: float
    v_br: float
    vln_avg: float
    v_r: float
    v_y: float
    v_b: float
    i_total: float
    i_r: float
    i_y: float
    i_b: float
    frequency: float
    energy: float
    vah: float


@lru_cache(maxsize=1)
def get_clickhouse_client():
    if not CLICKHOUSE_HOST:
        raise RuntimeError("CLICKHOUSE_HOST is not configured")
    return clickhouse_connect.get_client(
        host=CLICKHOUSE_HOST,
        port=CLICKHOUSE_PORT,
        username=CLICKHOUSE_USER,
        password=CLICKHOUSE_PASSWORD,
        secure=CLICKHOUSE_SECURE,
        database="default",
        connect_timeout=5,
        send_receive_timeout=10,
    )


def require_dashboard_auth(
    credentials: HTTPBasicCredentials | None = Depends(basic_auth),
):
    if not DASHBOARD_USER or not DASHBOARD_PASSWORD:
        if DATA_SOURCE == "csv":
            return
        raise HTTPException(status_code=503, detail="Dashboard login is not configured")
    valid = credentials is not None and hmac.compare_digest(
        credentials.username, DASHBOARD_USER
    ) and hmac.compare_digest(credentials.password, DASHBOARD_PASSWORD)
    if not valid:
        raise HTTPException(
            status_code=401,
            detail="Sign in to view power telemetry",
            headers={"WWW-Authenticate": "Basic"},
        )


@app.get("/health")
def health():
    return {"status": "ok"}


def require_ingest_token(authorization: str | None = Header(default=None)):
    if not INGEST_TOKEN:
        raise HTTPException(status_code=503, detail="Ingestion is not configured")
    scheme, separator, supplied = (authorization or "").partition(" ")
    if (
        not separator
        or scheme.lower() != "bearer"
        or not secrets.compare_digest(supplied.strip(), INGEST_TOKEN)
    ):
        raise HTTPException(status_code=401, detail="Invalid ingestion token")


def ensure_clickhouse_schema(client):
    global SCHEMA_READY
    if SCHEMA_READY:
        return
    client.command(f"CREATE DATABASE IF NOT EXISTS `{CLICKHOUSE_DATABASE}`")
    client.command(
        f"""CREATE TABLE IF NOT EXISTS {TABLE} (
            timestamp DateTime64(3, 'UTC'),
            meter_id UInt16,
            power_total Float64,
            power_r Float64,
            power_y Float64,
            power_b Float64,
            pf_avg Float64,
            pf_r Float64,
            pf_y Float64,
            pf_b Float64,
            s_total Float64,
            s_r Float64,
            s_y Float64,
            s_b Float64,
            vl_avg Float64,
            v_ry Float64,
            v_yb Float64,
            v_br Float64,
            vln_avg Float64,
            v_r Float64,
            v_y Float64,
            v_b Float64,
            i_total Float64,
            i_r Float64,
            i_y Float64,
            i_b Float64,
            frequency Float64,
            energy Float64,
            vah Float64
        ) ENGINE = MergeTree
        ORDER BY (meter_id, timestamp)"""
    )
    SCHEMA_READY = True


@app.post("/api/telemetry", status_code=202)
def ingest_samples(
    samples: list[TelemetrySample],
    _authorized: None = Depends(require_ingest_token),
):
    if not samples:
        raise HTTPException(status_code=422, detail="Send at least one sample")
    if len(samples) > 500:
        raise HTTPException(status_code=413, detail="A batch can contain at most 500 samples")

    columns = ["timestamp", "meter_id", *METRIC_FIELDS]
    rows = []
    for sample in samples:
        values = sample.model_dump()
        timestamp = values["timestamp"]
        if timestamp.tzinfo is None:
            values["timestamp"] = timestamp.replace(tzinfo=timezone.utc)
        rows.append([values[column] for column in columns])

    try:
        client = get_clickhouse_client()
        ensure_clickhouse_schema(client)
        client.insert(TABLE, rows, column_names=columns)
    except Exception as exc:
        log.warning("ClickHouse insert failed: %s", exc)
        raise HTTPException(status_code=503, detail="Could not store telemetry samples") from exc

    return {"accepted": len(rows), "latest_timestamp": samples[-1].timestamp}


@app.get("/", dependencies=[Depends(require_dashboard_auth)])
def index():
    return FileResponse("static/index.html")


def encode_row(columns, values):
    row = dict(zip(columns, values))
    for field in ("timestamp", "sample_time"):
        timestamp = row.get(field)
        if not isinstance(timestamp, datetime):
            continue
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        row[field] = timestamp.isoformat()
    return row


@app.get("/api/series", dependencies=[Depends(require_dashboard_auth)])
def series(
    range_name: str = Query("1h", alias="range"),
    meter_id: int = Query(1, ge=1, le=247),
):
    if range_name not in RANGES:
        raise HTTPException(status_code=422, detail="Choose 15m, 1h, 6h, 24h, or 7d")

    seconds, bucket_seconds = RANGES[range_name]
    if DATA_SOURCE == "csv":
        try:
            return series_from_csv(CSV_PATH, range_name, meter_id, seconds, bucket_seconds)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=503, detail=f"Could not read CSV file: {exc}") from exc

    average_expressions = [f"avg({field}) AS {field}" for field in AVERAGE_FIELDS]
    last_expressions = [f"argMax({field}, timestamp) AS {field}" for field in ("energy", "vah")]
    select_fields = ",\n                ".join(average_expressions + last_expressions)

    history_sql = f"""
        SELECT
            toStartOfInterval(timestamp, INTERVAL {bucket_seconds} SECOND) AS sample_time,
            {select_fields}
        FROM {TABLE}
        WHERE meter_id = {meter_id}
          AND timestamp >= now64(3, 'UTC') - INTERVAL {seconds} SECOND
        GROUP BY sample_time
        ORDER BY sample_time
    """
    latest_sql = f"""
        SELECT timestamp, {", ".join(METRIC_FIELDS)}
        FROM {TABLE}
        WHERE meter_id = {meter_id}
        ORDER BY timestamp DESC
        LIMIT 1
    """

    try:
        client = get_clickhouse_client()
        history = client.query(history_sql)
        latest = client.query(latest_sql)
    except Exception as exc:
        log.warning("ClickHouse query failed: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="ClickHouse is unavailable or the telemetry table is not ready",
        ) from exc

    rows = [encode_row(history.column_names, values) for values in history.result_rows]
    latest_row = None
    if latest.result_rows:
        latest_row = encode_row(latest.column_names, latest.result_rows[0])

    return {
        "meter_id": meter_id,
        "range": range_name,
        "bucket_seconds": bucket_seconds,
        "sample_count": len(rows),
        "latest": latest_row,
        "rows": rows,
    }
