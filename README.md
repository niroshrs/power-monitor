# Power telemetry panel

The meter logger keeps its local CSV and sends each sample to the dashboard over HTTPS. The dashboard authenticates the logger, writes samples to ClickHouse over Coolify's private Docker network, and serves the graphs. The ClickHouse port stays private.

## Coolify deployment

The Coolify project `Power Telemetry` and production environment are already created. To create or update and deploy the dashboard in that project, run this from the project folder in fish. On first run, the script fetches the ClickHouse internal connection details through the Coolify API, creates the app on the same private Docker network, configures HTTPS at `power.nullchapter.org`, generates the dashboard and ingestion passwords, and queues deployment. On later runs, it updates the existing app's Dockerfile and redeploys without replacing its secrets. The logger settings are written to the ignored, owner-only `powerpanel.local.fish` file on first setup.

The API token needs `read`, `read:sensitive`, `write`, and `deploy` permissions. Give it access to the team that owns the `Power Telemetry` project and ClickHouse resource; if using selected resources, include both. The token owner must be allowed to read that database's secrets. For a 403, also check Coolify's API access and source-IP allowlist settings. These permissions follow Coolify's [token permission](https://coolify.io/docs/core/security/credentials/api-tokens) and [API authorization](https://coolify.io/docs/api/authorization) rules.

The deploy helper identifies itself with a descriptive `User-Agent`. If Cloudflare still returns Error 1010, it is blocking the request before Coolify sees it. In Cloudflare, allow the trusted client to reach `/api/v1/*` on `coolify.nullchapter.org`, or skip Browser Integrity Check for that API path (restrict to a trusted source IP when available). See [Cloudflare Error 1010](https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-1xxx-errors/error-1010/).

```fish
read --silent --prompt-str 'Coolify API token: ' COOLIFY_API_TOKEN
echo
env COOLIFY_API_TOKEN="$COOLIFY_API_TOKEN" python deploy_coolify.py
set -e COOLIFY_API_TOKEN
```

Keep the ClickHouse resource private. The dashboard uses its internal hostname and HTTP port 8123 over Coolify's private network; it does not publish the database port.

For manual setup instead, configure these application environment variables in Coolify:

| Variable | Value |
| --- | --- |
| `CLICKHOUSE_HOST` | Hostname from the ClickHouse **Internal URL** |
| `CLICKHOUSE_PORT` | ClickHouse HTTP port, normally `8123` |
| `CLICKHOUSE_USER` | ClickHouse user |
| `CLICKHOUSE_PASSWORD` | ClickHouse password |
| `CLICKHOUSE_DATABASE` | `telemetry` |
| `CLICKHOUSE_SECURE` | `false` for the internal network |
| `DASHBOARD_USER` | Login name for the panel |
| `DASHBOARD_PASSWORD` | Panel login password |
| `INGEST_TOKEN` | A random secret shared with the meter logger |

Generate the ingestion secret on a trusted machine with `python -c 'import secrets; print(secrets.token_urlsafe(32))'`. Set the same value in Coolify and the logger's `INGEST_TOKEN` environment variable.

Place the application and ClickHouse on the same Coolify destination. For a Docker Compose application, enable **Connect to predefined network** so the dashboard can resolve the database container name. Use the database's Internal URL for the hostname; keep its port unpublished. Coolify documents internal URLs for resources on the same destination and the predefined network for cross-resource communication. [Database connections](https://coolify.io/docs/databases/what-is-a-database), [Coolify networking](https://coolify.io/docs/services/configuration/networking)

In Coolify's Domains settings, route `https://power.nullchapter.org` to the app's internal port `8000`. Do not add `:8000` to the public URL. Point the `power.nullchapter.org` DNS record at the Coolify server if it is not already covered by a wildcard record.

The first uploaded batch creates `telemetry.power_meters`. The configured ClickHouse user needs permission to create that database and table, then insert and query rows.

## Meter logger

Install the project dependencies in the logger's virtual environment:

```fish
pip install -r requirements.txt
```

After deployment, run the meter logger on the machine connected to the USB/RS-485 adapter. Load the deployment-generated settings and start the logger:

```fish
source powerpanel.local.fish
python telemetry.py
```

The logger polls slave IDs 1–10 on each scan. If the dashboard is temporarily unreachable, it keeps up to 500 samples in memory and continues writing CSV locally.

## Local dashboard from CSV

Run the dashboard against the recorded meter CSV without connecting to ClickHouse or installing web packages:

```fish
set -gx CSV_PATH 'tf1ss*.csv'
python3 local_csv_server.py
```

Open `http://127.0.0.1:8000`. The dashboard reads `tf1ss*.csv` and refreshes when the logger appends readings. The logger writes a separate CSV for each slave, such as `tf1ss1.csv` through `tf1ss10.csv`. Set `CSV_PATH` to `abgf.csv` to graph another CSV instead. CSV time ranges are anchored to the latest sample, so older recordings still appear in the charts.

### Private access over Tailscale

On a Linux host with Tailscale installed, start and authenticate Tailscale once:

```sh
sudo systemctl enable --now tailscaled
sudo tailscale up
```

Leave the local dashboard running, then expose its loopback port only to your tailnet:

```sh
sudo tailscale serve --bg http://127.0.0.1:8000
sudo tailscale serve status
```

Open the `https://<device>.<tailnet>.ts.net` URL shown by `serve status` from a device connected to the same tailnet. Stop sharing with `sudo tailscale serve off`. This uses [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve), not public Funnel.

## Local dashboard with ClickHouse

Set the ClickHouse variables above along with `DASHBOARD_USER`, `DASHBOARD_PASSWORD`, and `INGEST_TOKEN`, then run:

```sh
uvicorn dashboard:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000`. The dashboard offers 15-minute, 1-hour, 6-hour, 24-hour, and 7-day views for every recorded parameter.
