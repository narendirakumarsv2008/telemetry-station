#include <WiFi.h>
#include <PubSubClient.h>
#include <DHT.h>
#include <ArduinoJson.h>
#include <math.h>

#define DHTPIN 15
#define DHTTYPE DHT22

const char* WIFI_SSID   = "Wokwi-GUEST";
const char* WIFI_PASS   = "";
const char* MQTT_BROKER = "broker.hivemq.com";
const int   MQTT_PORT   = 1883;
const char* MQTT_TOPIC  = "team1/telemetry/weather";
const char* DEVICE_ID   = "esp32-virtual-01";

DHT dht(DHTPIN, DHTTYPE);
WiFiClient espClient;
PubSubClient mqtt(espClient);

unsigned long lastPublish = 0;
const unsigned long INTERVAL_MS = 2000;

void connectWiFi() {
  WiFi.begin(WIFI_SSID, WIFI_PASS, 6);
  Serial.print("Connecting to WiFi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(250);
    Serial.print(".");
  }
  Serial.println("\nWiFi connected.");
}

void connectMQTT() {
  while (!mqtt.connected()) {
    String clientId = String(DEVICE_ID) + "-" + String(random(0xffff), HEX);
    Serial.print("Connecting to MQTT...");
    if (mqtt.connect(clientId.c_str())) {
      Serial.println("connected.");
    } else {
      Serial.print("failed, rc=");
      Serial.println(mqtt.state());
      delay(2000);
    }
  }
}

void setup() {
  Serial.begin(115200);
  dht.begin();
  connectWiFi();
  mqtt.setServer(MQTT_BROKER, MQTT_PORT);
  mqtt.setBufferSize(512);
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) connectWiFi();
  if (!mqtt.connected()) connectMQTT();
  mqtt.loop();

  unsigned long now = millis();
  if (now - lastPublish >= INTERVAL_MS) {
    lastPublish = now;

    float temp = dht.readTemperature();
    float hum  = dht.readHumidity();
    if (isnan(temp) || isnan(hum)) {
      Serial.println("DHT22 read failed.");
      return;
    }

    float t_sec = now / 1000.0;
    float pressure = 1013.25 - 150.0 * (0.5 - 0.5 * cos(t_sec * 0.01));
    float altitude = 44330.0 * (1.0 - pow(pressure / 1013.25, 0.1903));

    JsonDocument doc;
    doc["device_id"]    = DEVICE_ID;
    doc["temp_c"]       = round(temp * 10.0) / 10.0;
    doc["pressure_hpa"] = round(pressure * 10.0) / 10.0;
    doc["humidity_pct"] = round(hum * 10.0) / 10.0;
    doc["altitude_m"]   = round(altitude * 10.0) / 10.0;

    char payload[256];
    serializeJson(doc, payload);

    bool ok = mqtt.publish(MQTT_TOPIC, payload);
    Serial.print(ok ? "[SENT] " : "[FAIL] ");
    Serial.println(payload);
  }
}
