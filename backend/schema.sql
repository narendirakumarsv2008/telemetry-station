-- ============================================================================
-- Team 1: Smart Weather / High-Altitude Telemetry Station
-- File: backend/schema.sql
-- Author: Narendra Kumar
-- Description:
--   MySQL database and table DDL for storing ESP32 / virtual telemetry packets
--   received via MQTT (topic: team1/telemetry/weather) or HTTP ingest.
--
-- Standard JSON Telemetry Contract:
--   {
--     "device_id":    "esp32-virtual-01",  -> VARCHAR(64)
--     "temp_c":       24.6,                -> DECIMAL(6, 2)  (Degrees Celsius)
--     "pressure_hpa": 985.4,               -> DECIMAL(7, 2)  (Hectopascals)
--     "humidity_pct": 61.2,                -> DECIMAL(5, 2)  (Relative Humidity %)
--     "altitude_m":   234.8                -> DECIMAL(8, 2)  (Barometric Altitude m)
--   }
-- ============================================================================

CREATE DATABASE IF NOT EXISTS telemetry_station
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE telemetry_station;

-- ----------------------------------------------------------------------------
-- Main telemetry readings table (Step 3 deliverable: telemetry_readings)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS telemetry_readings (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  device_id    VARCHAR(64)     NOT NULL,
  temp_c       DECIMAL(6, 2)   NOT NULL COMMENT 'Ambient temperature in degrees Celsius',
  pressure_hpa DECIMAL(7, 2)   NOT NULL COMMENT 'Barometric pressure in hPa',
  humidity_pct DECIMAL(5, 2)   NOT NULL COMMENT 'Relative humidity percentage (0-100)',
  altitude_m   DECIMAL(8, 2)   NOT NULL COMMENT 'Barometric altitude in meters (ISA P0=1013.25 hPa)',
  recorded_at  TIMESTAMP(3)    NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT 'UTC ingestion timestamp',

  PRIMARY KEY (id),
  INDEX idx_telemetry_device_time (device_id, recorded_at DESC),
  INDEX idx_telemetry_recorded_at (recorded_at DESC),

  CONSTRAINT chk_humidity_range CHECK (humidity_pct >= 0.00 AND humidity_pct <= 100.00),
  CONSTRAINT chk_pressure_positive CHECK (pressure_hpa > 0.00)
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_unicode_ci
  COMMENT='Time-series atmospheric telemetry packets from ESP32 nodes';

-- ----------------------------------------------------------------------------
-- View: Latest reading per device (used by web dashboard for live status)
-- ----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_latest_telemetry AS
SELECT t.id,
       t.device_id,
       t.temp_c,
       t.pressure_hpa,
       t.humidity_pct,
       t.altitude_m,
       t.recorded_at
FROM telemetry_readings t
INNER JOIN (
  SELECT device_id, MAX(id) AS max_id
  FROM telemetry_readings
  GROUP BY device_id
) latest ON t.id = latest.max_id;

-- ----------------------------------------------------------------------------
-- View: Recent 15-minute flight window summary per device
-- ----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_flight_window_stats AS
SELECT device_id,
       COUNT(*)                  AS packet_count,
       MIN(temp_c)               AS min_temp_c,
       MAX(temp_c)               AS max_temp_c,
       ROUND(AVG(temp_c), 2)     AS avg_temp_c,
       MIN(pressure_hpa)         AS min_pressure_hpa,
       MAX(pressure_hpa)         AS max_pressure_hpa,
       MIN(altitude_m)           AS min_altitude_m,
       MAX(altitude_m)           AS max_altitude_m,
       MIN(recorded_at)          AS window_start,
       MAX(recorded_at)          AS window_end
FROM telemetry_readings
WHERE recorded_at >= NOW() - INTERVAL 15 MINUTE
GROUP BY device_id;
