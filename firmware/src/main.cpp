#include <Arduino.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <Wire.h>
#include <Adafruit_BME280.h>
#include <math.h>
#include "secrets.h"

#ifndef TANK_ID
#define TANK_ID "tank01"
#endif

const char* WIFI_SSID   = SECRET_WIFI_SSID;
const char* WIFI_PASS   = SECRET_WIFI_PASS;
const char* MQTT_SERVER = "mqtt.home.arpa";
const int   MQTT_PORT   = 8883;
const char* MQTT_CLIENT = "tanklab-" TANK_ID;

#define ONE_WIRE_BUS  4
#define TDS_PIN       5
#define PH_PIN        6
#define READ_INTERVAL 5000

// TDS calibration -- VALIDATED 6/12: S3 ADC, handheld TDS-3 @ 140ppm, tank water @ 22C
#define TDS_K 0.976

// pH two-point calibration -- VALIDATED 6/12: gidigi buffers, naked probe (cap off!), settled tails
#define PH_RAW_AT_7  1505.0
#define PH_RAW_AT_4  1246.0

// --- TDS<->pH coupling: SOLVED in readADC() via 64-sample MEAN (see note there) ---
// History (6/14): the SEN0244 CD4060 excitation couples into the pH input as a
// CONTINUOUS symmetric square wave. Time-multiplexing (reading pH in a "quiet
// window" after TDS) was tried and DID NOT WORK -- the oscillator free-runs, so
// there is no quiet window. The mean filter in readADC() is the actual fix
// (in-tank: +/-0.02 pH with TDS energized). The TDS_PWR_PIN scaffold below is
// retained as optional HARDWARE hardening: on the perfboard/PCB build, wire a
// high-side MOSFET on the SEN0244 3V3 to a free GPIO (10/11/12/13) and set
// TDS_PWR_PIN to that GPIO. tdsPower() in the read loop will then physically cut
// the oscillator during pH reads -- belt-and-suspenders on top of the mean.
#define TDS_PWR_PIN   -1     // -1 = no MOSFET (breadboard). Set to GPIO when fitted.
#define TDS_QUIET_MS  10     // MOSFET settle time (only used when TDS_PWR_PIN >= 0)

OneWire oneWire(ONE_WIRE_BUS);
DallasTemperature sensors(&oneWire);
WiFiClientSecure espClient;
PubSubClient mqtt(espClient);
Adafruit_BME280 bme;
bool bmeFound = false;
unsigned long lastRead = 0;

inline void tdsPower(bool on) {
  if (TDS_PWR_PIN >= 0) digitalWrite(TDS_PWR_PIN, on ? HIGH : LOW);
}
int readADC(int pin) {
  // MEAN of many samples. The SEN0244 TDS board's CD4060 excitation couples
  // into the high-Z pH input as a SYMMETRIC square wave (~+/-35 counts about
  // the true value, confirmed 6/14 via 60-sample raw capture). A MEAN averages
  // the square wave back to its true midline; a median fails here because it
  // lands on whichever half (hi/lo) wins a given batch -> bimodal hopping.
  // 64 samples over ~32ms spans many oscillator cycles so hi/lo cancel.
  // In clean water (no coupling) mean == reading, so calibration is unaffected.
  const int N = 64;
  long sum = 0; int n = 0;
  for (int i = 0; i < N; i++) {
    int val = analogRead(pin);
    if (val > 10) { sum += val; n++; }
    delayMicroseconds(500);
  }
  if (n == 0) return 0;
  return (int)(sum / n);
}

float rawToTDS(int raw, float tempC) {
  if (tempC < -100) tempC = 25.0;
  float voltage = raw * 3.3 / 4095.0;
  float comp    = 1.0 + 0.02 * (tempC - 25.0);
  float v       = voltage / comp;
  float ppm     = (133.42*v*v*v - 255.86*v*v + 857.39*v) * 0.5;
  return ppm * TDS_K;
}

float rawToPH(int raw) {
  // Disable switch: set PH_RAW_AT_4 negative to turn pH off (returns -1 so
  // callers, which gate on ph >= 0, skip it). Not dead code — a config gate.
  if (PH_RAW_AT_4 < 0) return -1.0;
  float slope = (7.0 - 4.0) / (PH_RAW_AT_7 - PH_RAW_AT_4);
  return 7.0 + slope * (raw - PH_RAW_AT_7);
}

// --- Non-blocking reconnect timing (replaces the old delay()-based loops) ---
// Every wait below is millis()-driven so loop() never stalls: sensor sampling
// keeps its 5s cadence even while WiFi or the broker is down. Elapsed-to-reboot
// is preserved from the old blocking code (see the per-#define notes).
#define WIFI_ATTEMPT_MS   20000   // bound one WiFi association attempt (was the 20s blocking wait)
#define WIFI_FAIL_REBOOT  5       // consecutive failed attempts -> reboot (~5 x 20s = 100s, unchanged)
#define NTP_WAIT_MS       20000   // bound the post-connect NTP sync wait (was the 20s blocking wait)
#define MQTT_RETRY_MS     2000    // min spacing between MQTT connect attempts (replaces delay(2000))
#define MQTT_FAIL_REBOOT  90      // failed attempts -> reboot (~90 x 2s = 180s; old: 30 cycles x 3 tries)

// NTP gate, shared with connectMQTT(): TLS cert-date validation needs a valid
// wall clock, so MQTT must not connect until time is synced. ntpGaveUp mirrors
// the old 20s-timeout escape hatch — once we stop waiting, MQTT is allowed to
// try (and fail) so the sustained-MQTT-failure reboot can still clear a stale
// time/TLS wedge instead of leaving the node stuck with a connected radio.
bool timeSynced = false;
bool ntpGaveUp  = false;

// Non-blocking WiFi link + NTP manager. Call every loop(); always returns fast.
// One bounded association attempt at a time; reboot after WIFI_FAIL_REBOOT
// consecutive failures to recover a wedged radio without a human power-cycle.
void connectWiFi() {
  static uint8_t  failStreak   = 0;       // consecutive failed attempts -> reboot
  static bool     attempting   = false;   // a WiFi.begin() window is in progress
  static bool     wasConnected = false;   // edge-detect the up transition
  static unsigned long attemptStart = 0;  // millis() this attempt's window opened
  static unsigned long ntpStart     = 0;  // millis() the NTP wait opened
  static unsigned long lastDot      = 0;  // throttle the "." progress dots
  unsigned long now = millis();

  if (WiFi.status() == WL_CONNECTED) {
    if (!wasConnected) {                   // rising edge: link just came up
      wasConnected = true;
      attempting   = false;
      failStreak   = 0;
      Serial.println("\r\nWiFi connected: " + WiFi.localIP().toString());
      configTzTime("CST6CDT,M3.2.0,M11.1.0", "pool.ntp.org", "time.nist.gov");
      // TLS needs valid wall-clock time for cert date validation — wait for NTP sync
      Serial.print("Waiting for NTP time sync");
      timeSynced = false;
      ntpGaveUp  = false;
      ntpStart   = now;
      lastDot    = now;
    }
    // Poll NTP without blocking; hold MQTT until it resolves (synced or gave up).
    if (!timeSynced && !ntpGaveUp) {
      struct tm tmnow;
      if (getLocalTime(&tmnow, 10)) {                 // brief poll, not a 20s block
        timeSynced = true;
        Serial.println("\r\nTime synced: " + String(asctime(&tmnow)));
      } else if (now - ntpStart >= NTP_WAIT_MS) {
        ntpGaveUp = true;
        Serial.println("\r\nWARNING: NTP sync timed out — TLS may fail on cert dates");
      } else if (now - lastDot >= 1000) {             // ~1 dot/sec, as before
        lastDot = now;
        Serial.print(".");
      }
    }
    return;
  }

  // --- Not connected ---
  wasConnected = false;
  if (!attempting) {                       // open a fresh bounded attempt
    Serial.print("Connecting to WiFi");
    WiFi.begin(WIFI_SSID, WIFI_PASS);
    attemptStart = now;
    lastDot      = now;
    attempting   = true;
    return;
  }
  if (now - attemptStart < WIFI_ATTEMPT_MS) {         // still waiting on this attempt
    if (now - lastDot >= 500) { lastDot = now; Serial.print("."); }  // ~1 dot/0.5s, as before
    return;
  }
  // Window expired without a link -> count one failure (== one failed call before).
  Serial.printf("\r\nWiFi connect failed (streak %u)\r\n", (unsigned)++failStreak);
  attempting = false;                      // next loop() opens a new attempt
  // Recover a wedged radio/router without a human power-cycle.
  if (failStreak >= WIFI_FAIL_REBOOT) { Serial.println("Too many WiFi failures — rebooting"); delay(100); ESP.restart(); }
}

// Non-blocking MQTT connect. Call when !mqtt.connected(); always returns fast.
// At most one connect attempt per MQTT_RETRY_MS (no delay()), NTP-gated, with a
// reboot after MQTT_FAIL_REBOOT failed attempts to clear a stale-TLS/time wedge.
bool connectMQTT() {
  static uint16_t failStreak = 0;
  static unsigned long lastAttempt = 0;
  if (WiFi.status() != WL_CONNECTED) return false;       // let connectWiFi() recover first
  if (!timeSynced && !ntpGaveUp)     return false;       // NTP gate: hold MQTT until time is valid
  unsigned long now = millis();
  if (now - lastAttempt < MQTT_RETRY_MS) return false;   // backoff: at most one attempt / ~2s
  lastAttempt = now;
  Serial.print("Connecting to MQTT...");
  if (mqtt.connect(MQTT_CLIENT)) {
    Serial.println("connected");
    failStreak = 0;
    return true;
  }
  Serial.print("failed, rc=");
  Serial.println(mqtt.state());
  // Broker reachable-but-refusing for a long time (e.g. stale TLS/time) -> reboot.
  if (++failStreak >= MQTT_FAIL_REBOOT) {
    Serial.println("MQTT down too long — rebooting");
    delay(100); ESP.restart();
  }
  return false;
}

float dewPoint(float T, float RH) {
  float g = log(RH / 100.0) + (17.625 * T) / (243.04 + T);
  return (243.04 * g) / (17.625 - g);
}

String ts() {
  struct tm t;
  if (!getLocalTime(&t, 50)) return "---------- --:--:--";
  char buf[20];
  strftime(buf, sizeof(buf), "%Y-%m-%d %H:%M:%S", &t);
  return String(buf);
}

// --- Psychrometric helpers: WMO Magnus (valid -45..+60 C over water); AH via ideal gas ---
static float svpHpa(float tC) { return 6.112f * expf(17.62f * tC / (243.12f + tC)); }
static float dewPointC(float tC, float rh) {
  float g = logf(rh / 100.0f) + (17.62f * tC) / (243.12f + tC);
  return (243.12f * g) / (17.62f - g);
}
static float absHumidityGm3(float tC, float rh) {
  float ePa = svpHpa(tC) * (rh / 100.0f) * 100.0f;
  return 2.16679f * ePa / (tC + 273.15f);
}
static float vpdKpa(float tC, float rh) { return svpHpa(tC) * (1.0f - rh / 100.0f) / 10.0f; }

uint32_t BOOT_ID = 0;   // random per-boot id; a change across a data gap = node rebooted (power loss vs network blip)

void setup() {
  Serial.begin(115200);
  unsigned long t0 = millis();
  while (!Serial && millis() - t0 < 5000) delay(10);
  delay(300);
  Serial.println("\r\n=== ShrimpLab boot ===");
  BOOT_ID = esp_random();
  Serial.printf("boot_id=%u\r\n", BOOT_ID);
  sensors.begin();
  if (TDS_PWR_PIN >= 0) { pinMode(TDS_PWR_PIN, OUTPUT); digitalWrite(TDS_PWR_PIN, HIGH); }
  Wire.begin(8, 9);
  if (bme.begin(0x76) || bme.begin(0x77)) {
    bmeFound = true;
    Serial.println("BME280 found");
    Serial.printf("Sensor ID: 0x%02X\r\n", bme.sensorID());
  } else {
    Serial.println("BME280 not found - check wiring");
  }
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);   // keep the radio awake — modem-sleep adds MQTT latency / drops
  connectWiFi();
  // Load mutual-TLS credentials into the secure client (certs in secrets.h)
  espClient.setCACert(CA_CERT);
  espClient.setCertificate(CLIENT_CERT);
  espClient.setPrivateKey(CLIENT_KEY);
  mqtt.setServer(MQTT_SERVER, MQTT_PORT);
  mqtt.setBufferSize(1024);
  connectMQTT();
}

void loop() {
  connectWiFi();                          // non-blocking: drives WiFi assoc + NTP sync, detects drops
  if (!mqtt.connected()) connectMQTT();   // non-blocking: NTP-gated, ~2s backoff, no delay()
  mqtt.loop();
  unsigned long now = millis();
  if (now - lastRead >= READ_INTERVAL) {
    lastRead = now;
    if (!bmeFound && (bme.begin(0x76) || bme.begin(0x77))) {
      bmeFound = true;
      Serial.printf("BME280 detected (0x%02X) - air data now live\r\n", bme.sensorID());
    }
    sensors.requestTemperatures();
    float tempC  = sensors.getTempCByIndex(0);
    int tdsRaw   = readADC(TDS_PIN);   // read TDS first
    tdsPower(false);                   // cut TDS power -- NO-OP until a MOSFET is wired (TDS_PWR_PIN)
    if (TDS_PWR_PIN >= 0) delay(TDS_QUIET_MS);  // MOSFET settle; skipped entirely on breadboard
    int phRaw    = readADC(PH_PIN);    // pH coupling handled by the 64-sample MEAN in readADC()
    tdsPower(true);                    // restore TDS power -- NO-OP until MOSFET wired
    float tdsPPM = rawToTDS(tdsRaw, tempC);
    float ph     = rawToPH(phRaw);

    // Read the BME280 once per cycle; /state and the per-topic feeds below reuse these.
    float airT = NAN, airRH = NAN, airP = NAN;
    if (bmeFound) {
      airT  = bme.readTemperature();
      airRH = bme.readHumidity();
      airP  = bme.readPressure() / 100.0F;
    }

    if (tempC > -100) mqtt.publish("tanklab/" TANK_ID "/temp", String(tempC).c_str());
    mqtt.publish("tanklab/" TANK_ID "/tds_raw", String(tdsRaw).c_str());
    mqtt.publish("tanklab/" TANK_ID "/tds_ppm", String(tdsPPM).c_str());
    mqtt.publish("tanklab/" TANK_ID "/ec_us", String(tdsPPM / 0.5).c_str());
    mqtt.publish("tanklab/" TANK_ID "/ph_raw",  String(phRaw).c_str());
    if (ph >= 0) mqtt.publish("tanklab/" TANK_ID "/ph", String(ph).c_str());
      // combined JSON state snapshot for storage (one record per reading).
      // Invalid reads are OMITTED (not shipped as -127 / negative) so /state
      // agrees with the per-topic feeds. Every append clamps to the remaining
      // buffer, so sn can never run past state[] — guards the size_t underflow
      // that snprintf's size argument would otherwise hit near a full buffer.
      time_t epoch = time(nullptr);
      char state[384];
      int sn = snprintf(state, sizeof(state), "{\"tank\":\"" TANK_ID "\"");
      #define STATE_APPEND(...) do { \
        if (sn < 0 || sn >= (int)sizeof(state)) break; \
        sn += snprintf(state + sn, sizeof(state) - sn, __VA_ARGS__); \
      } while (0)
      if (epoch > 1700000000) STATE_APPEND(",\"ts\":%ld", (long)epoch);
      if (tempC > -100)       STATE_APPEND(",\"water_temp_c\":%.2f", tempC);
      STATE_APPEND(",\"tds_raw\":%d,\"tds_ppm\":%.0f,\"ec_us\":%.0f,\"ph_raw\":%d",
                   tdsRaw, tdsPPM, tdsPPM / 0.5, phRaw);
      if (ph >= 0)            STATE_APPEND(",\"ph\":%.2f", ph);
      if (bmeFound) {
        STATE_APPEND(",\"air_temp_c\":%.2f,\"humidity_pct\":%.1f,\"pressure_hpa\":%.1f,\"dew_point_c\":%.2f,\"abs_humidity_gm3\":%.2f,\"vpd_kpa\":%.2f",
          airT, airRH, airP, dewPointC(airT, airRH), absHumidityGm3(airT, airRH), vpdKpa(airT, airRH));
      }
      STATE_APPEND(",\"boot_id\":%u,\"uptime_s\":%lu", BOOT_ID, (unsigned long)(millis() / 1000));
      STATE_APPEND("}");
      #undef STATE_APPEND
      mqtt.publish("tanklab/" TANK_ID "/state", state);

    if (bmeFound) {
      mqtt.publish("tanklab/" TANK_ID "/ambient_temp", String(airT).c_str());
      mqtt.publish("tanklab/" TANK_ID "/humidity",     String(airRH).c_str());
      mqtt.publish("tanklab/" TANK_ID "/pressure",     String(airP).c_str());
      float dpC = dewPointC(airT, airRH);
      Serial.printf("[%s]  [AIR]   %5.2fC / %5.2fF | RH %4.1f%% | Pres %6.1f hPa  ::  DP %5.2fC / %5.2fF | AH %5.2f g/m3 | VPD %4.2f kPa\r\n",
                    ts().c_str(), airT, airT * 1.8 + 32, airRH, airP,
                    dpC, dpC * 1.8 + 32,
                    absHumidityGm3(airT, airRH), vpdKpa(airT, airRH));
    }

    Serial.printf("[%s]  [TANK]  %5.2fC / %5.2fF | TDS %4.0f mV | pH %4.0f mV    ::  TDS %3.0f ppm | EC %3.0f uS | pH %4.2f\r\n\r\n",
                  ts().c_str(), tempC, tempC * 1.8 + 32, tdsRaw * 3300.0 / 4095.0, phRaw * 3300.0 / 4095.0, tdsPPM, tdsPPM / 0.5, ph);
  }
}
