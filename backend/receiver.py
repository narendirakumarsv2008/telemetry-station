"""
Team 1: Smart Weather / High-Altitude Telemetry Station
File: backend/receiver.py
Author: Sudhanshu
Description:
  Telemetry ingestion service combining:
    1. MQTT subscriber (broker.hivemq.com:1883, topic: team1/telemetry/weather)
    2. Flask HTTP ingest & dashboard query API (/api/ingest, /api/telemetry, /api/health)
    3. Dual persistence to backup CSV (telemetry_log.csv) and MySQL (telemetry_readings)
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import math
import os
import signal
import sys
import threading
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flask import Flask, Response, jsonify, request
import paho.mqtt.client as mqtt

try:
    import mysql.connector
    from mysql.connector import Error as MySQLError
except ImportError:  # pragma: no cover - allows offline CSV/HTTP mode without MySQL driver
    mysql = None  # type: ignore[assignment]
    MySQLError = Exception  # type: ignore[assignment,misc]

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("telemetry-receiver")

BASE_DIR = Path(__file__).resolve().parent
CSV_HEADERS = [
    "recorded_at",
    "device_id",
    "temp_c",
    "pressure_hpa",
    "humidity_pct",
    "altitude_m",
]

CONFIG = {
    "mqtt_broker": os.getenv("MQTT_BROKER", "broker.hivemq.com"),
    "mqtt_port": int(os.getenv("MQTT_PORT", "1883")),
    "mqtt_topic": os.getenv("MQTT_TOPIC", "team1/telemetry/weather"),
    "mysql_host": os.getenv("MYSQL_HOST", "localhost"),
    "mysql_port": int(os.getenv("MYSQL_PORT", "3306")),
    "mysql_user": os.getenv("MYSQL_USER", "root"),
    "mysql_password": os.getenv("MYSQL_PASSWORD", ""),
    "mysql_db": os.getenv("MYSQL_DB", "telemetry_station"),
    "csv_path": Path(os.getenv("CSV_PATH", str(BASE_DIR / "telemetry_log.csv"))),
    "http_host": os.getenv("HTTP_HOST", "0.0.0.0"),
    "http_port": int(os.getenv("HTTP_PORT", "5000")),
}


class TelemetryStore:
    """Thread-safe persistence manager for CSV, MySQL, and recent-packet memory."""

    def __init__(self, csv_path: Path, mysql_cfg: dict[str, Any], buffer_size: int = 200) -> None:
        self.csv_path = csv_path
        self.mysql_cfg = mysql_cfg
        self._lock = threading.Lock()
        self._recent: deque[dict[str, Any]] = deque(maxlen=buffer_size)
        self.packets_received = 0
        self.packets_rejected = 0
        self.mysql_connected = False
        self._ensure_csv_header()
        self._seed_buffer_from_csv()

    def _ensure_csv_header(self) -> None:
        self.csv_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.csv_path.exists() or self.csv_path.stat().st_size == 0:
            with self.csv_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=CSV_HEADERS)
                writer.writeheader()

    def _seed_buffer_from_csv(self) -> None:
        if not self.csv_path.exists():
            return
        try:
            with self.csv_path.open("r", newline="", encoding="utf-8") as handle:
                reader = csv.DictReader(handle)
                for row in reader:
                    parsed = validate_packet(row)
                    if parsed:
                        self._recent.append(parsed)
        except OSError as exc:
            logger.warning("Could not read existing CSV log: %s", exc)

    def _connect_mysql(self):
        if mysql is None:
            return None
        return mysql.connector.connect(
            host=self.mysql_cfg["mysql_host"],
            port=self.mysql_cfg["mysql_port"],
            user=self.mysql_cfg["mysql_user"],
            password=self.mysql_cfg["mysql_password"],
            database=self.mysql_cfg["mysql_db"],
            connection_timeout=5,
        )

    def save_packet(self, packet: dict[str, Any]) -> dict[str, bool]:
        """Persist a validated telemetry packet to memory, CSV, and MySQL."""
        csv_ok = False
        mysql_ok = False

        with self._lock:
            self._recent.append(packet)
            self.packets_received += 1

            try:
                with self.csv_path.open("a", newline="", encoding="utf-8") as handle:
                    writer = csv.DictWriter(handle, fieldnames=CSV_HEADERS)
                    writer.writerow({key: packet[key] for key in CSV_HEADERS})
                csv_ok = True
            except OSError as exc:
                logger.error("CSV write failed: %s", exc)

        conn = None
        try:
            conn = self._connect_mysql()
            if conn is not None:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    INSERT INTO telemetry_readings
                      (device_id, temp_c, pressure_hpa, humidity_pct, altitude_m)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        packet["device_id"],
                        packet["temp_c"],
                        packet["pressure_hpa"],
                        packet["humidity_pct"],
                        packet["altitude_m"],
                    ),
                )
                conn.commit()
                cursor.close()
                mysql_ok = True
                self.mysql_connected = True
        except MySQLError as exc:
            self.mysql_connected = False
            logger.warning("MySQL insert skipped (saved to CSV instead): %s", exc)
        finally:
            if conn is not None and conn.is_connected():
                conn.close()

        return {"csv": csv_ok, "mysql": mysql_ok}

    def fetch_recent(self, limit: int = 60) -> list[dict[str, Any]]:
        """Return latest records in chronological order (oldest -> newest)."""
        safe_limit = max(1, min(limit, 500))
        conn = None
        try:
            conn = self._connect_mysql()
            if conn is not None:
                cursor = conn.cursor(dictionary=True)
                cursor.execute(
                    """
                    SELECT device_id,
                           CAST(temp_c AS DOUBLE)       AS temp_c,
                           CAST(pressure_hpa AS DOUBLE) AS pressure_hpa,
                           CAST(humidity_pct AS DOUBLE) AS humidity_pct,
                           CAST(altitude_m AS DOUBLE)   AS altitude_m,
                           recorded_at
                    FROM telemetry_readings
                    ORDER BY id DESC
                    LIMIT %s
                    """,
                    (safe_limit,),
                )
                rows = cursor.fetchall()
                cursor.close()
                self.mysql_connected = True
                rows.reverse()
                for row in rows:
                    ts = row.get("recorded_at")
                    if isinstance(ts, datetime):
                        row["recorded_at"] = ts.replace(tzinfo=timezone.utc).isoformat()
                return rows
        except MySQLError:
            self.mysql_connected = False
        finally:
            if conn is not None and conn.is_connected():
                conn.close()

        with self._lock:
            return list(self._recent)[-safe_limit:]


def validate_packet(raw: Any) -> dict[str, Any] | None:
    """Validate and normalize an incoming telemetry JSON object."""
    if not isinstance(raw, dict):
        return None

    device_id = str(raw.get("device_id", "")).strip()
    if not device_id or len(device_id) > 64:
        return None

    try:
        temp_c = float(raw["temp_c"])
        pressure_hpa = float(raw["pressure_hpa"])
        humidity_pct = float(raw["humidity_pct"])
        altitude_m = float(raw["altitude_m"])
    except (KeyError, TypeError, ValueError):
        return None

    values = (temp_c, pressure_hpa, humidity_pct, altitude_m)
    if any(not math.isfinite(val) for val in values):
        return None

    if pressure_hpa <= 0.0 or not (0.0 <= humidity_pct <= 100.0):
        return None

    recorded_at = raw.get("recorded_at")
    if not recorded_at:
        recorded_at = datetime.now(timezone.utc).isoformat()

    return {
        "device_id": device_id,
        "temp_c": round(temp_c, 2),
        "pressure_hpa": round(pressure_hpa, 2),
        "humidity_pct": round(humidity_pct, 2),
        "altitude_m": round(altitude_m, 2),
        "recorded_at": str(recorded_at),
    }


def create_mqtt_client(client_id: str) -> mqtt.Client:
    """Instantiate paho-mqtt Client across both v1.x and v2.x releases."""
    callback_api = getattr(mqtt, "CallbackAPIVersion", None)
    if callback_api is not None:
        return mqtt.Client(callback_api.VERSION2, client_id=client_id)
    return mqtt.Client(client_id=client_id)


def create_flask_app(store: TelemetryStore) -> Flask:
    """Create the Flask HTTP ingest and dashboard API app."""
    app = Flask(__name__)

    @app.after_request
    def add_cors_headers(response: Response) -> Response:
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        return response

    @app.get("/api/health")
    def health() -> tuple[Response, int]:
        return (
            jsonify(
                {
                    "status": "ok",
                    "mysql_connected": store.mysql_connected,
                    "packets_received": store.packets_received,
                    "packets_rejected": store.packets_rejected,
                    "csv_path": str(store.csv_path),
                }
            ),
            200,
        )

    @app.get("/api/telemetry")
    def get_telemetry() -> tuple[Response, int]:
        raw_limit = request.args.get("limit", default="60")
        try:
            limit = int(raw_limit)
        except ValueError:
            limit = 60
        return jsonify(store.fetch_recent(limit=limit)), 200

    @app.route("/api/ingest", methods=["POST", "OPTIONS"])
    def ingest_http() -> tuple[Response, int]:
        if request.method == "OPTIONS":
            return Response(status=204), 204
        payload = request.get_json(silent=True)
        packet = validate_packet(payload)
        if packet is None:
            store.packets_rejected += 1
            return jsonify({"error": "Invalid telemetry payload"}), 400
        status = store.save_packet(packet)
        logger.info(
            "[HTTP] %s | T=%.1fC P=%.1fhPa H=%.1f%% Alt=%.1fm (csv=%s mysql=%s)",
            packet["device_id"],
            packet["temp_c"],
            packet["pressure_hpa"],
            packet["humidity_pct"],
            packet["altitude_m"],
            status["csv"],
            status["mysql"],
        )
        return jsonify({"status": "ingested", "stored": status, "packet": packet}), 201

    return app


def start_mqtt_loop(store: TelemetryStore, stop_event: threading.Event) -> mqtt.Client:
    """Connect to the HiveMQ MQTT broker and subscribe to telemetry topic."""
    client_id = f"team1-receiver-{os.getpid()}"
    client = create_mqtt_client(client_id)

    def on_connect(cli, _userdata, _flags, reason_code, _properties=None):
        code = getattr(reason_code, "value", reason_code)
        if code == 0:
            logger.info("Connected to MQTT broker %s:%s", CONFIG["mqtt_broker"], CONFIG["mqtt_port"])
            cli.subscribe(CONFIG["mqtt_topic"], qos=0)
            logger.info("Subscribed to topic: %s", CONFIG["mqtt_topic"])
        else:
            logger.error("MQTT connection failed with code=%s", reason_code)

    def on_message(_cli, _userdata, msg):
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            store.packets_rejected += 1
            logger.warning("Malformed JSON frame on %s: %s", msg.topic, exc)
            return

        packet = validate_packet(payload)
        if packet is None:
            store.packets_rejected += 1
            logger.warning("Schema validation failed: %s", payload)
            return

        status = store.save_packet(packet)
        logger.info(
            "[MQTT] %s | T=%.1fC P=%.1fhPa H=%.1f%% Alt=%.1fm (csv=%s mysql=%s)",
            packet["device_id"],
            packet["temp_c"],
            packet["pressure_hpa"],
            packet["humidity_pct"],
            packet["altitude_m"],
            status["csv"],
            status["mysql"],
        )

    def on_disconnect(_cli, _userdata, disconnect_flags, reason_code=None, _properties=None):
        if not stop_event.is_set():
            code = reason_code if reason_code is not None else disconnect_flags
            logger.warning("MQTT disconnected (reason=%s); auto-reconnecting...", code)

    client.on_connect = on_connect
    client.on_message = on_message
    client.on_disconnect = on_disconnect
    client.reconnect_delay_set(min_delay=2, max_delay=30)
    client.connect_async(CONFIG["mqtt_broker"], CONFIG["mqtt_port"], keepalive=60)
    client.loop_start()
    return client


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Team 1 Python telemetry receiver (MQTT + Flask + MySQL/CSV)")
    parser.add_argument(
        "--mode",
        choices=["both", "mqtt", "http"],
        default="both",
        help="Transport listeners to start (default: both)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    store = TelemetryStore(csv_path=CONFIG["csv_path"], mysql_cfg=CONFIG)
    stop_event = threading.Event()
    mqtt_client: mqtt.Client | None = None

    def shutdown_handler(_signum, _frame):
        logger.info("Shutting down telemetry receiver...")
        stop_event.set()
        if mqtt_client is not None:
            mqtt_client.loop_stop()
            mqtt_client.disconnect()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown_handler)
    signal.signal(signal.SIGTERM, shutdown_handler)

    if args.mode in ("both", "mqtt"):
        mqtt_client = start_mqtt_loop(store, stop_event)

    if args.mode in ("both", "http"):
        app = create_flask_app(store)
        logger.info(
            "Starting Flask API on http://%s:%s (/api/telemetry, /api/ingest, /api/health)",
            CONFIG["http_host"],
            CONFIG["http_port"],
        )
        app.run(host=CONFIG["http_host"], port=CONFIG["http_port"], threaded=True, use_reloader=False)
    else:
        stop_event.wait()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
