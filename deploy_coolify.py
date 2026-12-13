"""Create and deploy the Power Telemetry panel to the existing Coolify project.

Run from this directory after setting COOLIFY_API_TOKEN in the local shell.
The script fetches ClickHouse credentials from Coolify, transfers them only to
the new app's protected environment, and writes the logger/dashboard secrets to
powerpanel.local.fish with owner-only permissions.
"""

import base64
import io
import json
import os
import secrets
import tarfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parent
COOLIFY_URL = os.getenv("COOLIFY_URL", "https://coolify.nullchapter.org").rstrip("/")
COOLIFY_TOKEN = os.getenv("COOLIFY_API_TOKEN", "")
API = f"{COOLIFY_URL}/api/v1"

PROJECT_UUID = "fqxgscmewcyqh9h1f9zbpadz"
SERVER_UUID = "edknxpd63q9lwqhtzno3bvzu"
DESTINATION_UUID = "2mf44y6ubzlchfuukhvxmsoz"
CLICKHOUSE_UUID = "sigbw4rqce8b9nrkj5mpqo82"
APP_NAME = "Power Telemetry Panel"
APP_DOMAIN = "https://power.nullchapter.org"


def api(method, path, body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        f"{API}{path}",
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {COOLIFY_TOKEN}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "PowerTelemetryDeploy/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            payload = json.loads(raw)
        except Exception:
            payload = None
        if isinstance(payload, dict):
            details = payload.get("message") or payload.get("error")
            validation_errors = payload.get("errors")
            if payload.get("error_code") == 1010 or payload.get("error_name") == "browser_signature_banned":
                detail = payload.get("detail") or payload.get("title") or "Browser signature blocked"
                ray_id = payload.get("ray_id")
                details = f"Cloudflare Error 1010: {detail}"
                if ray_id:
                    details += f" (Ray ID {ray_id})"
            if not details:
                details = payload.get("detail") or payload.get("title") or json.dumps(payload)[:400]
            if validation_errors:
                details += f"; field errors: {json.dumps(validation_errors, sort_keys=True)[:1200]}"
        else:
            details = raw.decode("utf-8", errors="replace").strip()[:400]
        if not details:
            details = "empty response body"
        if exc.code == 403 and not (
            isinstance(payload, dict)
            and (payload.get("error_code") == 1010 or payload.get("error_name") == "browser_signature_banned")
        ):
            details += (
                ". Check that the token has read, read:sensitive, write, and deploy; "
                "covers this project and ClickHouse resource; belongs to their team; "
                "and is allowed by Coolify's IP restrictions."
            )
        raise RuntimeError(f"Coolify API {method} {path}: HTTP {exc.code}: {details}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Coolify API is unreachable: {exc.reason}") from None
    if not raw:
        return {}
    return json.loads(raw)


def embedded_dockerfile():
    source_files = [
        "dashboard.py",
        "static/index.html",
        "static/dashboard.css",
        "static/dashboard.js",
    ]
    archive_buffer = io.BytesIO()
    with tarfile.open(fileobj=archive_buffer, mode="w:gz") as archive:
        for relative in source_files:
            archive.add(ROOT / relative, arcname=relative)
    packed_source = base64.b64encode(archive_buffer.getvalue()).decode("ascii")

    extract = (
        "import base64,io,tarfile; "
        f"tarfile.open(fileobj=io.BytesIO(base64.b64decode('{packed_source}')),mode='r:gz')"
        ".extractall('/app',filter='data')"
    )
    dockerfile = "\n".join(
        [
            "FROM python:3.12-slim",
            "ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000",
            "WORKDIR /app",
            "RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*",
            "RUN pip install --no-cache-dir clickhouse-connect fastapi uvicorn",
            f'RUN python -c "{extract}"',
            "EXPOSE 8000",
            "HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)\"",
            'CMD ["uvicorn", "dashboard:app", "--host", "0.0.0.0", "--port", "8000"]',
            "",
        ]
    )
    # This Coolify API endpoint validates `dockerfile` as base64 content.
    return base64.b64encode(dockerfile.encode("utf-8")).decode("ascii")


def add_environment(app_uuid, key, value, secret=False):
    return api(
        "POST",
        f"/applications/{app_uuid}/envs",
        {
            "key": key,
            "value": str(value),
            "is_preview": False,
            "is_literal": True,
            "is_multiline": False,
            "is_shown_once": secret,
        },
    )


def main():
    if not COOLIFY_TOKEN:
        raise SystemExit("Set COOLIFY_API_TOKEN in the shell before running this script.")

    existing = api("GET", "/applications")
    existing_app = next(
        (item for item in existing if item.get("name") == APP_NAME), None
    )

    if existing_app:
        app_uuid = existing_app.get("uuid")
        if not app_uuid:
            raise RuntimeError("Coolify found the existing app without returning its UUID.")
        api(
            "PATCH",
            f"/applications/{app_uuid}",
            {"dockerfile": embedded_dockerfile()},
        )
        action = "Updated existing Coolify app"
    else:
        database = api("GET", f"/databases/{CLICKHOUSE_UUID}")
        if "clickhouse_admin_password" not in database:
            raise SystemExit("Coolify did not return ClickHouse credentials to this API token.")
        db_url = urllib.parse.urlsplit(database.get("internal_db_url", ""))
        if not db_url.hostname:
            raise SystemExit("Coolify did not return a usable ClickHouse internal hostname.")

        dashboard_user = "operator"
        dashboard_password = secrets.token_urlsafe(24)
        ingest_token = secrets.token_urlsafe(32)
        app = api(
            "POST",
            "/applications/dockerfile",
            {
                "project_uuid": PROJECT_UUID,
                "server_uuid": SERVER_UUID,
                "environment_name": "production",
                "destination_uuid": DESTINATION_UUID,
                "name": APP_NAME,
                "description": "Authenticated power telemetry dashboard and HTTPS meter ingestion API.",
                "dockerfile": embedded_dockerfile(),
                "build_pack": "dockerfile",
                "ports_exposes": "8000",
                "domains": APP_DOMAIN,
                "instant_deploy": False,
                "connect_to_docker_network": True,
                "autogenerate_domain": False,
                "is_force_https_enabled": True,
                "health_check_enabled": True,
                "health_check_path": "/health",
                "health_check_port": "8000",
                "health_check_method": "GET",
                "health_check_return_code": 200,
                "health_check_scheme": "http",
                "redact_all_env_values_in_logs": True,
                "is_env_sorting_enabled": True,
            },
        )
        app_uuid = app.get("uuid")
        if not app_uuid:
            raise RuntimeError("Coolify created no application UUID.")

        values = [
            ("CLICKHOUSE_HOST", db_url.hostname, False),
            ("CLICKHOUSE_PORT", "8123", False),
            ("CLICKHOUSE_USER", database["clickhouse_admin_user"], False),
            ("CLICKHOUSE_PASSWORD", database["clickhouse_admin_password"], True),
            ("CLICKHOUSE_DATABASE", "telemetry", False),
            ("CLICKHOUSE_SECURE", "false", False),
            ("DASHBOARD_USER", dashboard_user, False),
            ("DASHBOARD_PASSWORD", dashboard_password, True),
            ("INGEST_TOKEN", ingest_token, True),
        ]
        for key, value, secret in values:
            add_environment(app_uuid, key, value, secret=secret)

        fish_settings = "\n".join(
            [
                "# Generated by deploy_coolify.py. Keep this file private.",
                f"set -gx DASHBOARD_INGEST_URL '{APP_DOMAIN}/api/telemetry'",
                f"set -gx INGEST_TOKEN '{ingest_token}'",
                f"set -gx DASHBOARD_USER '{dashboard_user}'",
                f"set -gx DASHBOARD_PASSWORD '{dashboard_password}'",
                "",
            ]
        )
        local_secrets = ROOT / "powerpanel.local.fish"
        local_secrets.write_text(fish_settings, encoding="utf-8")
        local_secrets.chmod(0o600)
        action = "Created Coolify project resource"

    deployment = api("POST", f"/applications/{app_uuid}/start?instant_deploy=true")
    print(f"{action}: {APP_NAME} ({app_uuid})")
    print(f"Deployment: {deployment.get('message', 'queued')}")
    print(f"Dashboard: {APP_DOMAIN}")
    print("Login user: operator; credentials are in powerpanel.local.fish.")
    print("Source the fish file before running telemetry.py to enable HTTPS ingestion.")


if __name__ == "__main__":
    main()
