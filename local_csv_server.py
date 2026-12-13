"""Serve the power panel locally from a CSV using only Python's standard library."""

import json
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from csv_source import series_from_csv


ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
_csv_path = Path(os.getenv("CSV_PATH", "tf1ss*.csv")).expanduser()
CSV_PATH = _csv_path if _csv_path.is_absolute() else ROOT / _csv_path
HOST = os.getenv("LOCAL_DASHBOARD_HOST", "127.0.0.1")
PORT = int(os.getenv("LOCAL_DASHBOARD_PORT", "8000"))
RANGES = {"15m": (900, 2), "1h": (3600, 10), "6h": (21600, 30), "24h": (86400, 120), "7d": (604800, 600)}


class DashboardHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        request = urlsplit(self.path)
        if request.path == "/health":
            self.send_json(200, {"status": "ok"})
        elif request.path == "/api/series":
            self.serve_series(request.query)
        elif request.path == "/":
            self.serve_static("index.html")
        elif request.path.startswith("/static/"):
            self.serve_static(unquote(request.path[len("/static/"):]))
        else:
            self.send_error(404)

    def serve_series(self, query):
        params = parse_qs(query)
        range_name = params.get("range", ["1h"])[0]
        try:
            meter_id = int(params.get("meter_id", ["1"])[0])
            if not 1 <= meter_id <= 247:
                raise ValueError("meter_id must be between 1 and 247")
            if range_name not in RANGES:
                raise ValueError("Choose 15m, 1h, 6h, 24h, or 7d")
            seconds, bucket_seconds = RANGES[range_name]
            payload = series_from_csv(
                CSV_PATH, range_name, meter_id, seconds, bucket_seconds
            )
            self.send_json(200, payload)
        except FileNotFoundError as exc:
            self.send_json(503, {"detail": str(exc)})
        except ValueError as exc:
            self.send_json(422, {"detail": str(exc)})
        except OSError as exc:
            self.send_json(503, {"detail": f"Could not read CSV file: {exc}"})

    def serve_static(self, relative_path):
        target = (STATIC_DIR / relative_path).resolve()
        if STATIC_DIR not in target.parents or not target.is_file():
            self.send_error(404)
            return
        body = target.read_bytes()
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, payload):
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format_string, *args):
        print(f"[local-dashboard] {self.address_string()} {format_string % args}")


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), DashboardHandler)
    print(f"Serving {CSV_PATH} at http://{HOST}:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopping local dashboard.")
    finally:
        server.server_close()
