// UNO Q MCU side:
//   TSL2591 (0x29)          on Wire  (header SDA/SCL next to AREF, 3.3 V)
//   Modulino Thermo         on Wire1 (Qwiic connector)
//     V0.5+ : GXHT30C at 0x45 (0x44 if SJ1 closed), SHT3x command set
//     older : HS3003  at 0x44
// Pushes each completed reading to the Linux side with Bridge.notify().
// Register-level drivers: no third-party libraries needed on the Zephyr core.
#include <Arduino_RouterBridge.h>
#include <Wire.h>
#include <math.h>

#define TSL_BUS  Wire          // change to Wire1 if your TSL2591 is on the Qwiic chain
#define ENV_BUS  Wire1         // Modulino Thermo via Qwiic
#define TSL_ADDR 0x29
#define TSL_CMD  0xA0          // command bit + normal transaction

enum EnvType : uint8_t { ENV_NONE, ENV_SHT3X, ENV_HS300X };
EnvType envType = ENV_NONE;
uint8_t envAddr = 0;

// --- SQM accumulation (mpsas + calibration are computed in main.py) ---
const uint32_t TARGET_COUNTS = 1000;   // ~0.03 mag shot noise
const uint8_t  MAX_SAMPLES   = 90;     // 90 x 0.62 s ~ 56 s max per reading (one per log minute on dark nights)

const uint8_t GAIN_BITS[] = {0x00, 0x10, 0x20, 0x30};       // LOW MED HIGH MAX
const float   GAIN_MULT[] = {1.0, 25.0, 428.0, 9876.0};
const uint8_t ATIME_600   = 0x05;
const float   INT_MS      = 600.0;

int8_t   gainIdx  = 3;
uint32_t visSum   = 0;
uint8_t  nSamples = 0;
bool     discardNext = true;               // first frame after a gain change
bool     tslOk = false;

// ---------------------------------------------------------------- TSL2591
bool tslWrite(uint8_t reg, uint8_t val) {
  TSL_BUS.beginTransmission(TSL_ADDR);
  TSL_BUS.write(TSL_CMD | reg);
  TSL_BUS.write(val);
  return TSL_BUS.endTransmission() == 0;
}

bool tslRead(uint8_t reg, uint8_t *buf, uint8_t n) {
  TSL_BUS.beginTransmission(TSL_ADDR);
  TSL_BUS.write(TSL_CMD | reg);
  if (TSL_BUS.endTransmission() != 0) return false;
  if (TSL_BUS.requestFrom((uint8_t)TSL_ADDR, n) != n) return false;
  for (uint8_t i = 0; i < n; i++) buf[i] = TSL_BUS.read();
  return true;
}

void tslApply() {
  tslWrite(0x01, GAIN_BITS[gainIdx] | ATIME_600);   // CONTROL
  discardNext = true;
}

bool tslInit() {
  uint8_t id;
  if (!tslRead(0x12, &id, 1) || id != 0x50) return false;
  tslWrite(0x00, 0x03);                             // ENABLE: PON | AEN
  tslApply();
  return true;
}

// ---------------------------------------------------------------- Modulino Thermo
uint8_t crc8(const uint8_t *d, uint8_t n) {
  uint8_t c = 0xFF;
  for (uint8_t i = 0; i < n; i++) {
    c ^= d[i];
    for (uint8_t b = 0; b < 8; b++) c = (c & 0x80) ? (c << 1) ^ 0x31 : (c << 1);
  }
  return c;
}

// GXHT30C / SHT3x: single shot, high repeatability, CRC-checked
bool sht3xRead(uint8_t addr, float &t, float &rh) {
  ENV_BUS.beginTransmission(addr);
  ENV_BUS.write(0x24); ENV_BUS.write(0x00);
  if (ENV_BUS.endTransmission() != 0) return false;
  delay(20);
  if (ENV_BUS.requestFrom(addr, (uint8_t)6) != 6) return false;
  uint8_t d[6];
  for (uint8_t i = 0; i < 6; i++) d[i] = ENV_BUS.read();
  if (crc8(d, 2) != d[2] || crc8(d + 3, 2) != d[5]) return false;
  t  = -45.0 + 175.0 * ((d[0] << 8) | d[1]) / 65535.0;
  rh = 100.0 * ((d[3] << 8) | d[4]) / 65535.0;
  return true;
}

// HS3003: measurement request = empty write, then 4 bytes (status in top 2 bits)
bool hs300xRead(uint8_t addr, float &t, float &rh) {
  ENV_BUS.beginTransmission(addr);
  if (ENV_BUS.endTransmission() != 0) return false;
  delay(40);
  if (ENV_BUS.requestFrom(addr, (uint8_t)4) != 4) return false;
  uint8_t d[4];
  for (uint8_t i = 0; i < 4; i++) d[i] = ENV_BUS.read();
  if (d[0] & 0xC0) return false;                    // stale or invalid
  rh = (((d[0] & 0x3F) << 8) | d[1]) * 100.0 / 16383.0;
  t  = (((d[2] << 8) | d[3]) >> 2) * 165.0 / 16383.0 - 40.0;
  return true;
}

bool envRead(float &t, float &rh) {
  if (envType == ENV_SHT3X)  return sht3xRead(envAddr, t, rh);
  if (envType == ENV_HS300X) return hs300xRead(envAddr, t, rh);
  return false;
}

void envDetect() {
  float t, rh;
  const uint8_t addrs[] = {0x45, 0x44};
  for (uint8_t a : addrs)
    if (sht3xRead(a, t, rh)) { envType = ENV_SHT3X; envAddr = a; return; }
  if (hs300xRead(0x44, t, rh)) { envType = ENV_HS300X; envAddr = 0x44; return; }
  envType = ENV_NONE;
}

// ---------------------------------------------------------------- GPS (NEO-7M on Serial1)
// GPS TX -> D0, GPS RX -> D1, 9600 baud. Complete NMEA sentences are
// forwarded unparsed; main.py parses them and re-serves them to the PC.
#define GPS_SERIAL Serial1
const unsigned long GPS_BAUD = 9600;
char    nmeaBuf[100];
uint8_t nmeaLen = 0;

void pollGps() {
  while (GPS_SERIAL.available()) {
    char c = GPS_SERIAL.read();
    if (c == '$') nmeaLen = 0;                     // resync on sentence start
    if (c == '\r') continue;
    if (c == '\n') {
      if (nmeaLen > 6 && nmeaBuf[0] == '$') {
        nmeaBuf[nmeaLen] = 0;
        Bridge.notify("nmea", String(nmeaBuf));
      }
      nmeaLen = 0;
      continue;
    }
    if (nmeaLen < sizeof(nmeaBuf) - 1) nmeaBuf[nmeaLen++] = c;
    else nmeaLen = 0;                              // overlong: drop
  }
}

// ---------------------------------------------------------------- publish
// Notifications to the Linux side (main.py):
//   tsl_frame (full, ir, gain_idx, saturated, ok)    every integration (~0.62 s)
//   sqm_update(counts, samples, gain_idx)            each completed SQM reading
//   env_update(temp_c, rh, ok)                       every ENV_PERIOD_MS
//   nmea      (sentence)                             each GPS sentence
// Calibration (zero point, offset, dark) is applied in Python, so it can be
// changed from the web page without reflashing this sketch.
// The loop never blocks for long, so the GPS UART buffer can't overflow.
const unsigned long ENV_PERIOD_MS = 10000;
const unsigned long FRAME_MS = (unsigned long)INT_MS + 20;
unsigned long lastEnv = 0, lastFrame = 0, lastRetry = 0;

void publishEnv() {
  float t = 0, rh = 0;
  if (envType == ENV_NONE) envDetect();             // hot-plug / retry
  bool ok = envRead(t, rh);
  if (!ok) envType = ENV_NONE;
  Bridge.notify("env_update", t, rh, ok);
}

void setup() {
  Bridge.begin();
  Wire.begin();
  Wire1.begin();
  GPS_SERIAL.begin(GPS_BAUD);
  tslOk = tslInit();
  envDetect();
  lastFrame = millis();
}

void loop() {
  pollGps();
  unsigned long now = millis();
  if (now - lastEnv >= ENV_PERIOD_MS) { lastEnv = now; publishEnv(); }

  if (!tslOk) {                       // keep retrying so a loose wire recovers
    if (now - lastRetry >= 2000) {
      lastRetry = now;
      tslOk = tslInit();
      lastFrame = millis();
      Bridge.notify("tsl_frame", 0, 0, (int)gainIdx, false, false);
    }
    return;
  }

  if (now - lastFrame < FRAME_MS) return;   // integration still running
  lastFrame = now;
  uint8_t b[4];
  if (!tslRead(0x14, b, 4)) { tslOk = false; return; }
  uint16_t full = b[0] | (b[1] << 8);
  uint16_t ir   = b[2] | (b[3] << 8);
  if (discardNext) { discardNext = false; return; }

  bool sat = full > 60000;
  Bridge.notify("tsl_frame", (int)full, (int)ir, (int)gainIdx, sat, true);

  if (sat) {                          // too bright: step gain down
    if (gainIdx > 0) { gainIdx--; tslApply(); }
    visSum = 0; nSamples = 0;
    return;
  }
  if (nSamples == 0 && full < 500 && gainIdx < 3) {   // too dark: step gain up
    gainIdx++; tslApply(); return;
  }

  visSum += (full > ir) ? (full - ir) : 0;
  nSamples++;

  if (visSum >= TARGET_COUNTS || nSamples >= MAX_SAMPLES) {
    Bridge.notify("sqm_update", (int)visSum, (int)nSamples, (int)gainIdx);
    visSum = 0; nSamples = 0;
  }
}
