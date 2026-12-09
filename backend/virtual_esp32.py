"""
Team 1: Smart Weather / High-Altitude Telemetry Station
File: backend/virtual_esp32.py
Author: Sudhanshu
Description:
  Backup Python virtual sensor generator (Option B in Virtual Project Guide).
  Emits realistic ascent/descent atmospheric telemetry packets every 2 seconds
  matching the firmware/sketch.ino barometric curve and JSON contract.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import time
import urllib.error
import urllib.request

try:
    import paho.mqtt.client as mqtt
except ImportError:  # pragma: no cover - allow --mode http/csv without paho-mqtt installed
    mqtt = None  # type: ignore[assignment]

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_BROKER = "broker.hivemq.com"
DEFAULT_PORT = 1883
DEFAULT_TOPIC = "team1/telemetry/weather"
DEFAULT_DEVICE_ID = "esp32-virtual-01"
DEFAULT_HTTP_URL = "http://localhost:5000/api/ingest"
DEFAULT_CSV_PATH = BASE_DIR / "telemetry_log.csv"
CSV_HEADERS = [
    "recorded_at",
    "device_id",
    "temp_c",
    "pressure_hpa",
    "humidity_pct",
    "altitude_m",
]


def generate_packet(elapsed_sec: float, device_id: str) -> dict[str, object]:
    """Generate one synthetic telemetry packet matching firmware/sketch.ino."""
    pressure_hpa = 1013.25 - 150.0 * (0.5 - 0.5 * math.cos(elapsed_sec * 0.01))
    altitude_m = 44330.0 * (1.0 - (pressure_hpa / 1013.25) ** 0.1903)
    temp_c = 24.5 - (altitude_m / 1000.0) * 6.5 + 0.4 * math.sin(elapsed_sec * 0.05)
    humidity_pct = max(
        0.0,
        min(100.0, 62.0 - (altitude_m / 1350.0) * 18.0 + 1.2 * math.cos(elapsed_sec * 0.04)),
    )

    return {
        "device_id": device_id,
        "temp_c": round(temp_c, 1),
        "pressure_hpa": round(pressure_hpa, 1),
        "humidity_pct": round(humidity_pct, 1),
        "altitude_m": round(altitude_m, 1),
    }


def create_mqtt_client(client_id: str) -> mqtt.Client:
    """Create paho-mqtt Client compatible with both v1.x and v2.x."""
    callback_api = getattr(mqtt, "CallbackAPIVersion", None)
    if callback_api is not None:
        return mqtt.Client(callback_api.VERSION2, client_id=client_id)
    return mqtt.Client(client_id=client_id)


def post_http(url: str, packet: dict[str, object]) -> None:
    """Send a single telemetry JSON packet over HTTP POST."""
    data = json.dumps(packet).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        if resp.status >= 400:
            raise RuntimeError(f"HTTP ingest returned status {resp.status}")


def append_csv(csv_path: Path, packet: dict[str, object]) -> None:
    """Append one packet directly to the local CSV log for offline testing."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not csv_path.exists() or csv_path.stat().st_size == 0
    row = {
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        **packet,
    }
    with csv_path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_HEADERS)
        if write_header:
            writer.writeheader()
        writer.writerow(row)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Virtual ESP32 sensor simulator for Team 1 telemetry")
    parser.add_argument(
        "--mode",
        choices=["mqtt", "http", "csv"],
        default="mqtt",
        help="Output target: mqtt (HiveMQ), http (Flask /api/ingest), or csv (offline log)",
    )
    parser.add_argument("--broker", default=DEFAULT_BROKER, help="MQTT broker hostname")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="MQTT broker port")
    parser.add_argument("--topic", default=DEFAULT_TOPIC, help="MQTT topic")
    parser.add_argument("--http-url", default=DEFAULT_HTTP_URL, help="HTTP ingest endpoint URL")
    parser.add_argument("--csv-path", type=Path, default=DEFAULT_CSV_PATH, help="Offline CSV file path")
    parser.add_argument("--device-id", default=DEFAULT_DEVICE_ID, help="Simulated node device_id")
    parser.add_argument("--interval", type=float, default=2.0, help="Seconds between packets")
    parser.add_argument("--step-sec", type=float, default=2.0, help="Simulated curve step per packet (s)")
    parser.add_argument("--count", type=int, default=0, help="Number of packets to emit (0 = infinite)")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    mqtt_client: mqtt.Client | None = None

    if args.mode == "mqtt":
        if mqtt is None:
            raise SystemExit("paho-mqtt is required for --mode mqtt. Install via: pip install -r requirements.txt")
        mqtt_client = create_mqtt_client(f"{args.device_id}-pysim")
        mqtt_client.connect(args.broker, args.port, keepalive=60)
        mqtt_client.loop_start()
        print(f"[SIM] Publishing to mqtt://{args.broker}:{args.port}/{args.topic}")
    elif args.mode == "http":
        print(f"[SIM] Posting telemetry to {args.http_url}")
    else:
        print(f"[SIM] Writing offline telemetry to {args.csv_path}")

    emitted = 0
    elapsed_sec = 0.0

    try:
        while args.count <= 0 or emitted < args.count:
            packet = generate_packet(elapsed_sec, args.device_id)
            if args.mode == "mqtt" and mqtt_client is not None:
                info = mqtt_client.publish(args.topic, json.dumps(packet))
                info.wait_for_publish(timeout=5)
            elif args.mode == "http":
                try:
                    post_http(args.http_url, packet)
                except (urllib.error.URLError, RuntimeError) as exc:
                    print(f"[WARN] HTTP POST failed: {exc}")
            else:
                append_csv(args.csv_path, packet)

            emitted += 1
            print(f"[{emitted}] {json.dumps(packet)}")
            elapsed_sec += args.step_sec

            if args.count > 0 and emitted >= args.count:
                break
            if args.interval > 0:
                time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\n[SIM] Stopped by user.")
    finally:
        if mqtt_client is not None:
            mqtt_client.loop_stop()
            mqtt_client.disconnect()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
