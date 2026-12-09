# Team 1: Smart Weather & High-Altitude Telemetry Station

End-to-end virtual telemetry station simulating an ESP32 sensor node streaming temperature, barometric pressure, humidity, and barometric altitude over Wi-Fi/MQTT into a Python + MySQL backend, visualized with Matplotlib plots and a live aerospace web dashboard.

## Repository Structure & Team Ownership

```text
telemetry-station/
├── firmware/                  # Farhan Ash
│   ├── sketch.ino             # ESP32 DHT22 + simulated pressure/altitude MQTT publisher
│   ├── diagram.json           # Wokwi virtual ESP32 + DHT22 wiring
│   └── libraries.txt          # Required Arduino libraries
├── backend/
│   ├── schema.sql             # Narendra Kumar: MySQL telemetry_station DDL & views
│   ├── receiver.py            # Sudhanshu: MQTT + Flask ingest API, MySQL & CSV logger
│   ├── plot_telemetry.py      # Sudhanshu: Matplotlib time-series & pressure-altitude plots
│   ├── virtual_esp32.py       # Sudhanshu: Backup Python virtual sensor generator
│   └── requirements.txt       # Python dependencies
└── dashboard/                 # Narendra Kumar
    ├── index.html             # Live MQTT / MySQL API / Virtual Flight Sim dashboard
    └── styles.css             # Aerospace mission-control UI styling
```

## Live Simulation & Data Contract

- **Wokwi Project:** [telemetry-station](https://wokwi.com/projects/482829629095101441)
- **MQTT Broker:** `broker.hivemq.com` (`1883` TCP for ESP32/Python, `8884` WSS `/mqtt` for browser dashboard)
- **Topic:** `team1/telemetry/weather`
- **Publish Interval:** `2 seconds`

```json
{
  "device_id": "esp32-virtual-01",
  "temp_c": 24.6,
  "pressure_hpa": 985.4,
  "humidity_pct": 61.2,
  "altitude_m": 234.8
}
```

## Quick Start

### 1. MySQL Database Setup (Narendra)
```bash
mysql -u root -p < backend/schema.sql
```

### 2. Python Backend & Plots (Sudhanshu)
```bash
cd backend
pip install -r requirements.txt

# Start MQTT subscriber + Flask API (http://localhost:5000/api/telemetry)
python receiver.py
```

Optional environment variables for `receiver.py` / `plot_telemetry.py`:
- `MYSQL_HOST` (default `localhost`), `MYSQL_PORT` (`3306`), `MYSQL_USER` (`root`), `MYSQL_PASSWORD` (empty), `MYSQL_DB` (`telemetry_station`)

To run the backup Python virtual ESP32 generator (Option B):
```bash
# Publish to HiveMQ MQTT
python backend/virtual_esp32.py --mode mqtt

# Or test offline via HTTP / CSV
python backend/virtual_esp32.py --mode http
python backend/virtual_esp32.py --mode csv --count 60 --interval 0
```

To generate Matplotlib plots (`backend/plots/telemetry_timeseries.png` & `pressure_vs_altitude.png`):
```bash
python backend/plot_telemetry.py
```

### 3. Web Dashboard (Narendra)
Open `dashboard/index.html` in any modern browser (or serve `dashboard/`):
- **Live MQTT (HiveMQ):** Connects directly to `wss://broker.hivemq.com:8884/mqtt` for live Wokwi or `virtual_esp32.py` packets.
- **MySQL API Poll:** Queries `http://localhost:5000/api/telemetry` from `backend/receiver.py`.
- **Virtual Flight Sim:** Built-in browser simulation for standalone demos.
