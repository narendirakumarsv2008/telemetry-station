"""
Team 1: Smart Weather / High-Altitude Telemetry Station
File: backend/plot_telemetry.py
Author: Sudhanshu
Description:
  Generates Matplotlib analytical charts from MySQL (telemetry_readings) or
  the backup CSV log (telemetry_log.csv):
    1. Time-series panel: Temperature, Pressure, Humidity, Altitude vs. Time
    2. Aerospace profile: Barometric Pressure vs. Altitude with ISA standard curve
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime
import os
from pathlib import Path
from typing import Any

import matplotlib
import matplotlib.dates as mdates

try:
    import mysql.connector
    from mysql.connector import Error as MySQLError
except ImportError:  # pragma: no cover
    mysql = None  # type: ignore[assignment]
    MySQLError = Exception  # type: ignore[assignment,misc]

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_CSV_PATH = BASE_DIR / "telemetry_log.csv"
DEFAULT_OUT_DIR = BASE_DIR / "plots"


def parse_timestamp(raw_ts: Any) -> datetime:
    if isinstance(raw_ts, datetime):
        return raw_ts
    text = str(raw_ts).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return datetime.now()


def load_from_mysql(limit: int) -> list[dict[str, Any]]:
    if mysql is None:
        raise RuntimeError("mysql-connector-python is not installed")
    conn = mysql.connector.connect(
        host=os.getenv("MYSQL_HOST", "localhost"),
        port=int(os.getenv("MYSQL_PORT", "3306")),
        user=os.getenv("MYSQL_USER", "root"),
        password=os.getenv("MYSQL_PASSWORD", ""),
        database=os.getenv("MYSQL_DB", "telemetry_station"),
        connection_timeout=5,
    )
    try:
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
            (limit,),
        )
        rows = cursor.fetchall()
        cursor.close()
        rows.reverse()
        for row in rows:
            row["recorded_at"] = parse_timestamp(row["recorded_at"])
        return rows
    finally:
        if conn.is_connected():
            conn.close()


def load_from_csv(csv_path: Path, limit: int) -> list[dict[str, Any]]:
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV log not found at {csv_path}")

    rows: list[dict[str, Any]] = []
    with csv_path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for raw in reader:
            try:
                rows.append(
                    {
                        "device_id": raw["device_id"],
                        "temp_c": float(raw["temp_c"]),
                        "pressure_hpa": float(raw["pressure_hpa"]),
                        "humidity_pct": float(raw["humidity_pct"]),
                        "altitude_m": float(raw["altitude_m"]),
                        "recorded_at": parse_timestamp(raw["recorded_at"]),
                    }
                )
            except (KeyError, ValueError):
                continue

    return rows[-limit:]


def load_records(source: str, csv_path: Path, limit: int) -> tuple[list[dict[str, Any]], str]:
    if source == "mysql":
        return load_from_mysql(limit), "MySQL (telemetry_readings)"
    if source == "csv":
        return load_from_csv(csv_path, limit), f"CSV ({csv_path.name})"

    try:
        rows = load_from_mysql(limit)
        if rows:
            return rows, "MySQL (telemetry_readings)"
    except (MySQLError, RuntimeError) as exc:
        print(f"[INFO] MySQL unavailable ({exc}); falling back to CSV log.")

    return load_from_csv(csv_path, limit), f"CSV ({csv_path.name})"


def isa_pressure_hpa(alt_m: float) -> float:
    ratio = max(0.05, 1.0 - alt_m / 44330.0)
    return 1013.25 * (ratio ** (1.0 / 0.1903))


def generate_plots(records: list[dict[str, Any]], source_label: str, out_dir: Path, show: bool) -> list[Path]:
    if not show:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # noqa: E402

    out_dir.mkdir(parents=True, exist_ok=True)
    times = [r["recorded_at"] for r in records]
    temps = [r["temp_c"] for r in records]
    pressures = [r["pressure_hpa"] for r in records]
    humidities = [r["humidity_pct"] for r in records]
    altitudes = [r["altitude_m"] for r in records]
    device_id = records[-1]["device_id"]

    # 1. Four-channel atmospheric time-series figure
    fig, axes = plt.subplots(4, 1, figsize=(11, 10), sharex=True)
    fig.suptitle(
        f"Team 1 Atmospheric Telemetry Time-Series ({device_id})\nSource: {source_label}",
        fontsize=13,
        fontweight="bold",
    )

    series = [
        (axes[0], temps, "Temperature (°C)", "#f59e0b"),
        (axes[1], pressures, "Pressure (hPa)", "#0ea5e9"),
        (axes[2], humidities, "Humidity (%)", "#10b981"),
        (axes[3], altitudes, "Altitude (m)", "#6366f1"),
    ]
    for ax, values, ylabel, color in series:
        ax.plot(times, values, color=color, linewidth=1.8, marker="o", markersize=2.5)
        ax.set_ylabel(ylabel, fontsize=10)
        ax.grid(True, linestyle="--", alpha=0.35)

    axes[-1].set_xlabel("Timestamp")
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%H:%M:%S"))
    fig.autofmt_xdate()
    fig.tight_layout(rect=[0, 0, 1, 0.95])

    ts_path = out_dir / "telemetry_timeseries.png"
    fig.savefig(ts_path, dpi=150)

    # 2. Aerospace Pressure vs. Altitude figure (with ISA standard curve)
    fig2, ax2 = plt.subplots(figsize=(9, 6))
    max_alt = max(1400.0, max(altitudes) * 1.08)
    isa_alts = [max_alt * i / 80.0 for i in range(81)]
    isa_press = [isa_pressure_hpa(h) for h in isa_alts]

    ax2.plot(isa_alts, isa_press, linestyle="--", color="#f59e0b", linewidth=2.0, label="ISA Standard Model")
    ax2.plot(altitudes, pressures, color="#0ea5e9", linewidth=1.6, alpha=0.75, label="Flight Trajectory")
    ax2.scatter(altitudes, pressures, color="#0284c7", s=20, zorder=3)

    ax2.set_title(f"Aerospace Pressure vs. Barometric Altitude ({device_id})", fontsize=13, fontweight="bold")
    ax2.set_xlabel("Barometric Altitude (m)")
    ax2.set_ylabel("Atmospheric Pressure (hPa)")
    ax2.grid(True, linestyle="--", alpha=0.35)
    ax2.legend()
    fig2.tight_layout()

    pa_path = out_dir / "pressure_vs_altitude.png"
    fig2.savefig(pa_path, dpi=150)

    if show:
        plt.show()
    else:
        plt.close(fig)
        plt.close(fig2)

    return [ts_path, pa_path]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate Matplotlib weather & altitude telemetry charts")
    parser.add_argument(
        "--source",
        choices=["auto", "mysql", "csv"],
        default="auto",
        help="Data source (default: auto tries MySQL then falls back to CSV)",
    )
    parser.add_argument("--csv-path", type=Path, default=DEFAULT_CSV_PATH, help="Path to CSV telemetry log")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Directory for output PNG plots")
    parser.add_argument("--limit", type=int, default=500, help="Maximum recent packets to plot")
    parser.add_argument("--show", action="store_true", help="Display interactive Matplotlib windows")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    records, source_label = load_records(args.source, args.csv_path, args.limit)
    if not records:
        print("[WARN] No telemetry records found. Start receiver.py or run virtual_esp32.py first.")
        return 1

    output_paths = generate_plots(records, source_label, args.out_dir, args.show)
    for path in output_paths:
        print(f"[PLOT] Saved {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
