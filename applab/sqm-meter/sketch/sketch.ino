// UNO Q MCU side. Every sensor is found at start-up (and looked for again now and then, so a
// loose or late-fitted one comes back), so the same sketch runs the original breakout build and
// the daughter board.
//
//   Wire  = the header SDA/SCL next to AREF (3.3 V). On the daughter board this bus carries:
//     TSL2591 (0x29)              light sensor (also the breakout build's)
//     BMP581 (0x47 or 0x46)       pressure; the same pads take a BMP388 / BMP390 (0x77 or 0x76)
//     MLX90614 (0x5A)             IR sky thermometer, for cloud detection
//     LSM9DS1 (0x6B + 0x1E)       optional accelerometer / gyro / compass, for telescope motion
//     Qwiic socket J4             optional LIS3DH / LIS2DH12 (0x18, 0x19), ADXL343 (0x53), or an
//                                 Arduino Modulino Movement (LSM6DSOX, 0x6A / 0x6B)
//   Wire1 = the UNO Q's own Qwiic connector:
//     Modulino Thermo             V0.5+: GXHT30C at 0x45 (0x44 if SJ1 closed), SHT3x commands;
//                                 older: HS3003 at 0x44
//     and, chained from it, a BMP388 / BMP390 breakout, a SparkFun Qwiic MLX90614 or a Qwiic
//     accelerometer, or the whole daughter board through its Qwiic socket J4 (then only the
//     GPS needs wires, to D0 / D1 / D2). Every I2C part, the TSL2591 too, is looked for on both
//     buses, and both run at 100 kHz.
//   Serial1 = GPS (NEO-7M breakout or the board's NEO-M8N), 9600 baud NMEA, TX -> D0, RX <- D1.
//
// Pushes readings to the Linux side with Bridge.notify(); main.py does the calibration and the
// cloud and motion maths, so those can change without reflashing this sketch.
// Register-level drivers: no third-party libraries needed on the Zephyr core.
#include <Arduino_RouterBridge.h>
#include <Wire.h>
#include <math.h>

#define ENV_BUS  Wire1         // Modulino Thermo via Qwiic
#define TSL_ADDR 0x29
#define TSL_CMD  0xA0          // command bit + normal transaction

// The MLX90614 needs a repeated START between the command byte and the read (SMBus "read
// word"). The Zephyr core's Wire always sends a STOP there, so the sketch asks Zephyr's I2C
// driver for a write-then-read directly. If a future core renames Wire's device pointer and
// this stops compiling, set this to 0: everything else still works, and the MLX90614 may too.
#define MLX_REPEATED_START 1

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

// ---------------------------------------------------------------- generic register access
bool regRead(TwoWire *bus, uint8_t addr, uint8_t reg, uint8_t *buf, uint8_t n) {
  bus->beginTransmission(addr);
  bus->write(reg);
  if (bus->endTransmission() != 0) return false;
  if (bus->requestFrom(addr, n) != n) return false;
  for (uint8_t i = 0; i < n; i++) buf[i] = bus->read();
  return true;
}

bool regWrite(TwoWire *bus, uint8_t addr, uint8_t reg, uint8_t val) {
  bus->beginTransmission(addr);
  bus->write(reg); bus->write(val);
  return bus->endTransmission() == 0;
}

int16_t le16(const uint8_t *d) { return (int16_t)(d[0] | (d[1] << 8)); }

TwoWire *const BUSES[] = {&Wire, &Wire1};
const char *busName(TwoWire *b) { return b == &Wire ? "header" : "qwiic"; }

// ---------------------------------------------------------------- TSL2591
TwoWire *tslBus = &Wire;                // whichever bus the TSL2591 answered on

bool tslWrite(uint8_t reg, uint8_t val) {
  tslBus->beginTransmission(TSL_ADDR);
  tslBus->write(TSL_CMD | reg);
  tslBus->write(val);
  return tslBus->endTransmission() == 0;
}

bool tslRead(uint8_t reg, uint8_t *buf, uint8_t n) {
  tslBus->beginTransmission(TSL_ADDR);
  tslBus->write(TSL_CMD | reg);
  if (tslBus->endTransmission() != 0) return false;
  if (tslBus->requestFrom((uint8_t)TSL_ADDR, n) != n) return false;
  for (uint8_t i = 0; i < n; i++) buf[i] = tslBus->read();
  return true;
}

void tslApply() {
  tslWrite(0x01, GAIN_BITS[gainIdx] | ATIME_600);   // CONTROL
  discardNext = true;
}

bool tslInit() {                                  // header bus first, then the Qwiic chain
  for (TwoWire *bus : BUSES) {
    tslBus = bus;
    uint8_t id;
    if (!tslRead(0x12, &id, 1) || id != 0x50) continue;
    tslWrite(0x00, 0x03);                           // ENABLE: PON | AEN
    tslApply();
    return true;
  }
  tslBus = &Wire;
  return false;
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

// ---------------------------------------------------------------- pressure: BMP388 / BMP390 / BMP581
// BMP388 / BMP390: forced mode, pressure oversampling x8, compensated with the datasheet's
// floating-point formulas (BMP388 datasheet section 9.3; the BMP390 uses the same ones).
// BMP581 / BMP585: forced mode, pressure x8; the chip compensates its own output.
enum BaroType : uint8_t { BARO_NONE, BARO_BMP3, BARO_BMP5 };
BaroType baroType = BARO_NONE;
TwoWire *baroBus = nullptr;
uint8_t baroAddr = 0, baroId = 0;
double baroP[11], baroT[3];                    // par_p1..p11, par_t1..t3 (double: the terms span 30 orders of magnitude)

bool baroReadRegs(uint8_t reg, uint8_t *d, uint8_t n) { return regRead(baroBus, baroAddr, reg, d, n); }
bool baroWrite(uint8_t reg, uint8_t val) { return regWrite(baroBus, baroAddr, reg, val); }

bool bmp3Setup() {
  uint8_t c[21];
  if (!baroReadRegs(0x31, c, 21)) return false;     // calibration NVM
  #define U16(i) (uint16_t)(c[i] | (c[i + 1] << 8))
  #define S16(i) (int16_t)(c[i] | (c[i + 1] << 8))
  baroT[0] = U16(0) * 256.0;                     // T1 / 2^-8
  baroT[1] = U16(2) / 1073741824.0;              // T2 / 2^30
  baroT[2] = (int8_t)c[4] / 281474976710656.0;   // T3 / 2^48
  baroP[0] = (S16(5) - 16384) / 1048576.0;       // (P1 - 2^14) / 2^20
  baroP[1] = (S16(7) - 16384) / 536870912.0;     // (P2 - 2^14) / 2^29
  baroP[2] = (int8_t)c[9] / 4294967296.0;        // P3 / 2^32
  baroP[3] = (int8_t)c[10] / 137438953472.0;     // P4 / 2^37
  baroP[4] = U16(11) * 8.0;                      // P5 / 2^-3
  baroP[5] = U16(13) / 64.0;                     // P6 / 2^6
  baroP[6] = (int8_t)c[15] / 256.0;              // P7 / 2^8
  baroP[7] = (int8_t)c[16] / 32768.0;            // P8 / 2^15
  baroP[8] = S16(17) / 281474976710656.0;        // P9 / 2^48
  baroP[9] = (int8_t)c[19] / 281474976710656.0;  // P10 / 2^48
  baroP[10] = (int8_t)c[20] / 36893488147419103232.0;   // P11 / 2^65
  #undef U16
  #undef S16
  baroWrite(0x1C, 0x03);                        // OSR: pressure x8, temperature x1
  baroWrite(0x1F, 0x00);                        // IIR filter off (forced mode)
  return true;
}

bool bmp5Setup() {
  baroWrite(0x7E, 0xB6);                        // soft reset
  delay(4);
  uint8_t st = 0;
  if (!baroReadRegs(0x28, &st, 1) || !(st & 0x02) || (st & 0x04)) return false;   // NVM ready, no NVM error
  baroWrite(0x37, 0x80);                        // ODR_CONFIG: deep standby off, standby
  delay(2);
  baroWrite(0x31, 0x00);                        // IIR filters off
  return baroWrite(0x36, 0x58);                 // OSR_CONFIG: pressure on, pressure x8, temperature x1
}

bool baroDetect() {
  for (TwoWire *bus : BUSES) {
    baroBus = bus;
    const uint8_t bmp3[] = {0x77, 0x76}, bmp5[] = {0x47, 0x46};
    for (uint8_t a : bmp3) {
      baroAddr = a;
      uint8_t id = 0;
      if (!baroReadRegs(0x00, &id, 1) || (id != 0x50 && id != 0x60)) continue;   // BMP388 / BMP390
      if (bmp3Setup()) { baroType = BARO_BMP3; baroId = id; return true; }
    }
    for (uint8_t a : bmp5) {
      baroAddr = a;
      uint8_t id = 0;
      if (!baroReadRegs(0x01, &id, 1) || (id != 0x50 && id != 0x51)) continue;   // BMP581 / BMP585
      if (bmp5Setup()) { baroType = BARO_BMP5; baroId = id; return true; }
    }
  }
  baroType = BARO_NONE; baroAddr = 0; baroBus = nullptr;
  return false;
}

bool bmp3Read(float &pa, float &tc) {
  if (!baroWrite(0x1B, 0x13)) return false;      // forced mode, pressure + temperature on
  uint8_t st = 0;
  for (uint8_t i = 0; i < 10; i++) {            // conversion ~20 ms at these settings
    delay(5);
    if (baroReadRegs(0x03, &st, 1) && (st & 0x60) == 0x60) break;
  }
  if ((st & 0x60) != 0x60) return false;
  uint8_t d[6];
  if (!baroReadRegs(0x04, d, 6)) return false;
  double up = (uint32_t)d[0] | ((uint32_t)d[1] << 8) | ((uint32_t)d[2] << 16);
  double ut = (uint32_t)d[3] | ((uint32_t)d[4] << 8) | ((uint32_t)d[5] << 16);
  double pd1 = ut - baroT[0], pd2 = pd1 * baroT[1];
  double t = pd2 + pd1 * pd1 * baroT[2];
  double t2 = t * t, t3 = t2 * t;
  double po1 = baroP[4] + baroP[5] * t + baroP[6] * t2 + baroP[7] * t3;
  double po2 = up * (baroP[0] + baroP[1] * t + baroP[2] * t2 + baroP[3] * t3);
  double up2 = up * up;
  double po3 = up2 * (baroP[8] + baroP[9] * t) + up2 * up * baroP[10];
  pa = po1 + po2 + po3; tc = t;
  return true;
}

bool bmp5Read(float &pa, float &tc) {
  if (!baroWrite(0x37, 0x82)) return false;      // forced mode (deep standby stays off)
  uint8_t m = 0xFF;
  for (uint8_t i = 0; i < 12; i++) {            // back to standby when the conversion is done (~10 ms)
    delay(4);
    if (baroReadRegs(0x37, &m, 1) && (m & 0x03) == 0) break;
  }
  if ((m & 0x03) != 0) return false;
  uint8_t d[6];
  if (!baroReadRegs(0x1D, d, 6)) return false;   // temperature xlsb lsb msb, pressure xlsb lsb msb
  int32_t traw = (int32_t)(((uint32_t)d[2] << 24) | ((uint32_t)d[1] << 16) | ((uint32_t)d[0] << 8)) >> 8;
  uint32_t praw = (uint32_t)d[3] | ((uint32_t)d[4] << 8) | ((uint32_t)d[5] << 16);
  tc = traw / 65536.0;
  pa = praw / 64.0;
  return true;
}

bool baroRead(float &pa, float &tc) {
  bool ok = baroType == BARO_BMP3 ? bmp3Read(pa, tc) : baroType == BARO_BMP5 ? bmp5Read(pa, tc) : false;
  return ok && pa > 30000 && pa < 115000;        // plausible station pressure
}

// ---------------------------------------------------------------- MLX90614 IR thermometer
// RAM 0x06 = ambient (the sensor's own body), RAM 0x07 = object (the sky in its field of view),
// each 0.02 K per count, with an SMBus PEC byte. SMBus runs at 100 kHz at most, which is why
// setup() slows the header bus to 100 kHz.
#if MLX_REPEATED_START
#include <zephyr/drivers/i2c.h>
// Reach Wire's Zephyr device pointer (a private member) the standard-conforming way: an
// explicit template instantiation may name a private member.
template <typename Tag, typename Tag::type M> struct Rob { friend typename Tag::type robbed(Tag) { return M; } };
struct WireDevTag { typedef const struct device *arduino::ZephyrI2C::*type; friend type robbed(WireDevTag); };
template struct Rob<WireDevTag, &arduino::ZephyrI2C::i2c_dev>;
#endif

const uint8_t MLX_ADDR = 0x5A;
TwoWire *mlxBus = nullptr;

uint8_t crc8smbus(const uint8_t *d, uint8_t n) {     // CRC-8, polynomial x^8 + x^2 + x + 1
  uint8_t c = 0;
  for (uint8_t i = 0; i < n; i++) {
    c ^= d[i];
    for (uint8_t b = 0; b < 8; b++) c = (c & 0x80) ? (c << 1) ^ 0x07 : (c << 1);
  }
  return c;
}

bool mlxWord(TwoWire *bus, uint8_t cmd, uint16_t &v) {
  uint8_t d[3];
#if MLX_REPEATED_START
  const struct device *dev = bus->*robbed(WireDevTag());
  if (!dev || i2c_write_read(dev, MLX_ADDR, &cmd, 1, d, 3) != 0) return false;
#else
  bus->beginTransmission(MLX_ADDR);
  bus->write(cmd);
  if (bus->endTransmission(false) != 0) return false;
  if (bus->requestFrom(MLX_ADDR, (uint8_t)3) != 3) return false;
  for (uint8_t i = 0; i < 3; i++) d[i] = bus->read();
#endif
  const uint8_t pk[5] = {(uint8_t)(MLX_ADDR << 1), cmd, (uint8_t)((MLX_ADDR << 1) | 1), d[0], d[1]};
  if (crc8smbus(pk, 5) != d[2]) return false;
  v = d[0] | (d[1] << 8);
  return !(v & 0x8000);                              // bit 15 = error flag
}

bool mlxRead(float &obj, float &amb) {
  uint16_t a, o;
  if (!mlxBus || !mlxWord(mlxBus, 0x06, a) || !mlxWord(mlxBus, 0x07, o)) return false;
  amb = a * 0.02 - 273.15;
  obj = o * 0.02 - 273.15;
  return amb > -45 && amb < 130 && obj > -75 && obj < 385;
}

bool mlxDetect() {
  for (TwoWire *bus : BUSES) {
    mlxBus = bus;
    float o, a;
    if (mlxRead(o, a)) return true;
  }
  mlxBus = nullptr;
  return false;
}

// ---------------------------------------------------------------- accelerometer / IMU
// Sampled at 50 Hz; once a second main.py gets the mean (the direction of gravity, so the tilt),
// the spread (vibration), the biggest jolt, the zero crossings of the largest vibration (its
// frequency), and with the LSM9DS1 the mean and peak turn rate and the magnetic field.
enum ImuType : uint8_t { IMU_NONE, IMU_LSM9DS1, IMU_LIS3DH, IMU_ADXL343, IMU_LSM6DSOX };
ImuType imuType = IMU_NONE;
TwoWire *imuBus = nullptr;
uint8_t imuAddr = 0, magAddr = 0;
const char *const IMU_NAME[] = {"none", "LSM9DS1", "LIS3DH", "ADXL343", "LSM6DSOX"};

bool lsm9Init(TwoWire *bus, uint8_t a) {
  uint8_t id = 0;
  if (!regRead(bus, a, 0x0F, &id, 1) || id != 0x68) return false;   // WHO_AM_I accel/gyro
  regWrite(bus, a, 0x22, 0x05);                  // CTRL_REG8: software reset (address increment on)
  delay(10);
  regWrite(bus, a, 0x22, 0x44);                  // block data update, address increment
  regWrite(bus, a, 0x10, 0x60);                  // CTRL_REG1_G: 119 Hz, 245 dps
  regWrite(bus, a, 0x20, 0x60);                  // CTRL_REG6_XL: 119 Hz, +-2 g
  magAddr = 0;
  const uint8_t mags[] = {0x1E, 0x1C};
  for (uint8_t m : mags) {
    if (!regRead(bus, m, 0x0F, &id, 1) || id != 0x3D) continue;     // WHO_AM_I magnetometer
    regWrite(bus, m, 0x20, 0xFC);                // CTRL_REG1_M: temperature compensated, ultra-high performance XY, 80 Hz
    regWrite(bus, m, 0x21, 0x00);                // +-4 gauss
    regWrite(bus, m, 0x23, 0x0C);                // ultra-high performance Z
    regWrite(bus, m, 0x24, 0x40);                // block data update
    regWrite(bus, m, 0x22, 0x00);                // continuous conversion
    magAddr = m;
    break;
  }
  return true;
}

bool lsm6Init(TwoWire *bus, uint8_t a) {        // LSM6DSOX (Modulino Movement): accelerometer + gyro
  uint8_t id = 0;
  if (!regRead(bus, a, 0x0F, &id, 1) || id != 0x6C) return false;
  regWrite(bus, a, 0x12, 0x01);                  // CTRL3_C: software reset
  delay(10);
  regWrite(bus, a, 0x12, 0x44);                  // block data update, address increment
  regWrite(bus, a, 0x10, 0x40);                  // CTRL1_XL: 104 Hz, +-2 g
  return regWrite(bus, a, 0x11, 0x40);           // CTRL2_G: 104 Hz, 250 dps
}

bool lis3dhInit(TwoWire *bus, uint8_t a) {
  uint8_t id = 0;
  if (!regRead(bus, a, 0x0F, &id, 1) || id != 0x33) return false;   // LIS3DH and LIS2DH12
  regWrite(bus, a, 0x20, 0x47);                  // CTRL_REG1: 50 Hz, X Y Z on
  return regWrite(bus, a, 0x23, 0x88);           // CTRL_REG4: block data update, +-2 g, high resolution
}

bool adxlInit(TwoWire *bus, uint8_t a) {
  uint8_t id = 0;
  if (!regRead(bus, a, 0x00, &id, 1) || id != 0xE5) return false;   // ADXL343 / ADXL345
  regWrite(bus, a, 0x2C, 0x09);                  // BW_RATE: 50 Hz
  regWrite(bus, a, 0x31, 0x08);                  // DATA_FORMAT: full resolution, +-2 g
  return regWrite(bus, a, 0x2D, 0x08);           // POWER_CTL: measure
}

bool imuDetect() {
  for (TwoWire *bus : BUSES) {
    imuBus = bus;
    const uint8_t lsm[] = {0x6B, 0x6A}, lis[] = {0x18, 0x19};
    for (uint8_t a : lsm) if (lsm9Init(bus, a)) { imuType = IMU_LSM9DS1; imuAddr = a; return true; }
    for (uint8_t a : lsm) if (lsm6Init(bus, a)) { imuType = IMU_LSM6DSOX; imuAddr = a; return true; }
    for (uint8_t a : lis) if (lis3dhInit(bus, a)) { imuType = IMU_LIS3DH; imuAddr = a; return true; }
    if (adxlInit(bus, 0x53)) { imuType = IMU_ADXL343; imuAddr = 0x53; return true; }
  }
  imuType = IMU_NONE; imuBus = nullptr; magAddr = 0;
  return false;
}

// one sample: acceleration in mg, turn rate in deg/s (zero without a gyro)
bool imuSample(float a[3], float g[3]) {
  uint8_t d[9];
  g[0] = g[1] = g[2] = 0;
  if (imuType == IMU_LSM9DS1) {
    if (!regRead(imuBus, imuAddr, 0x28, d, 6)) return false;
    for (uint8_t i = 0; i < 3; i++) a[i] = le16(d + 2 * i) * 0.061f;
    if (!regRead(imuBus, imuAddr, 0x18, d, 6)) return false;
    for (uint8_t i = 0; i < 3; i++) g[i] = le16(d + 2 * i) * 0.00875f;
    return true;
  }
  if (imuType == IMU_LSM6DSOX) {                 // same scales as the LSM9DS1 at these ranges
    if (!regRead(imuBus, imuAddr, 0x28, d, 6)) return false;
    for (uint8_t i = 0; i < 3; i++) a[i] = le16(d + 2 * i) * 0.061f;
    if (!regRead(imuBus, imuAddr, 0x22, d, 6)) return false;
    for (uint8_t i = 0; i < 3; i++) g[i] = le16(d + 2 * i) * 0.00875f;
    return true;
  }
  if (imuType == IMU_LIS3DH) {
    if (!regRead(imuBus, imuAddr, 0x28 | 0x80, d, 6)) return false;   // bit 7: address increment
    for (uint8_t i = 0; i < 3; i++) a[i] = (le16(d + 2 * i) >> 4) * 1.0f;
    return true;
  }
  if (imuType == IMU_ADXL343) {
    if (!regRead(imuBus, imuAddr, 0x32, d, 6)) return false;
    for (uint8_t i = 0; i < 3; i++) a[i] = le16(d + 2 * i) * 3.9f;
    return true;
  }
  return false;
}

bool magRead(float m[3]) {                          // microtesla
  if (imuType != IMU_LSM9DS1 || !magAddr) return false;
  uint8_t d[6];
  for (uint8_t i = 0; i < 6; i++)                    // byte by byte: no address-increment question
    if (!regRead(imuBus, magAddr, 0x28 + i, d + i, 1)) return false;
  for (uint8_t i = 0; i < 3; i++) m[i] = le16(d + 2 * i) * 0.014f;
  return true;
}

const unsigned long IMU_SAMPLE_MS = 20, IMU_WINDOW_MS = 1000;
unsigned long lastImu = 0, imuWindowStart = 0, lastImuTry = 0;
struct {
  uint16_t n;
  double s[3], ss[3], gs[3];                // sums of (a - ref), (a - ref)^2, gyro
  float ref[3];                             // last window's mean: deviations are measured from it
  bool haveRef;
  float peak, gmax;
  uint16_t cross[3];
  int8_t sign[3];
  uint8_t fails;
} iw;

void imuReset(bool keepRef) {
  iw.n = 0; iw.peak = 0; iw.gmax = 0; iw.fails = 0;
  for (uint8_t i = 0; i < 3; i++) { iw.s[i] = iw.ss[i] = iw.gs[i] = 0; iw.cross[i] = 0; iw.sign[i] = 0; }
  if (!keepRef) iw.haveRef = false;
}

void imuPoll(unsigned long now) {
  if (imuType == IMU_NONE) {
    if (now - lastImuTry >= 10000) {
      lastImuTry = now;
      if (imuDetect()) { imuReset(false); imuWindowStart = now; }
    }
    return;
  }
  if (now - lastImu < IMU_SAMPLE_MS) return;
  lastImu = now;
  float a[3], g[3];
  if (!imuSample(a, g)) {
    if (++iw.fails > 20) { imuType = IMU_NONE; lastImuTry = now; }   // unplugged: look again later
    return;
  }
  if (!iw.haveRef) { for (uint8_t i = 0; i < 3; i++) iw.ref[i] = a[i]; iw.haveRef = true; }
  float dev2 = 0, gm2 = 0;
  for (uint8_t i = 0; i < 3; i++) {
    float d = a[i] - iw.ref[i];
    iw.s[i] += d; iw.ss[i] += (double)d * d; iw.gs[i] += g[i];
    dev2 += d * d; gm2 += g[i] * g[i];
    int8_t sg = d > 3.0f ? 1 : d < -3.0f ? -1 : 0;           // 3 mg dead band against noise
    if (sg && iw.sign[i] && sg != iw.sign[i]) iw.cross[i]++;
    if (sg) iw.sign[i] = sg;
  }
  iw.peak = fmaxf(iw.peak, sqrtf(dev2));
  iw.gmax = fmaxf(iw.gmax, sqrtf(gm2));
  iw.n++;

  if (now - imuWindowStart < IMU_WINDOW_MS || iw.n < 5) return;
  imuWindowStart = now;
  float mean[3], sd[3];
  uint8_t big = 0;
  for (uint8_t i = 0; i < 3; i++) {
    double m = iw.s[i] / iw.n;
    mean[i] = iw.ref[i] + m;
    double v = iw.ss[i] / iw.n - m * m;
    sd[i] = v > 0 ? sqrt(v) : 0;
    if (sd[i] > sd[big]) big = i;
  }
  float mg[3] = {NAN, NAN, NAN};
  bool haveMag = magRead(mg);
  // kind,n,ax,ay,az,sdx,sdy,sdz,peak,crossings,gx,gy,gz,gmax,mx,my,mz
  String s = String(IMU_NAME[imuType]) + "," + String(iw.n);
  for (uint8_t i = 0; i < 3; i++) s += "," + String(mean[i], 2);
  for (uint8_t i = 0; i < 3; i++) s += "," + String(sd[i], 3);
  s += "," + String(iw.peak, 2) + "," + String(iw.cross[big]);
  if (imuType == IMU_LSM9DS1 || imuType == IMU_LSM6DSOX) {
    for (uint8_t i = 0; i < 3; i++) s += "," + String(iw.gs[i] / iw.n, 4);
    s += "," + String(iw.gmax, 3);
  } else {
    s += ",,,,";
  }
  if (haveMag) for (uint8_t i = 0; i < 3; i++) s += "," + String(mg[i], 3);
  else s += ",,,";
  Bridge.notify("imu_update", s);
  for (uint8_t i = 0; i < 3; i++) iw.ref[i] = mean[i];
  imuReset(true);
}

// ---------------------------------------------------------------- GPS (Serial1)
// GPS TX -> D0, GPS RX -> D1, 9600 baud (the NEO-7M's and NEO-M8N's default). Complete NMEA
// sentences are forwarded unparsed; main.py parses them and re-serves them to the PC.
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
//   baro_update(pressure_pa, temp_c, ok)             every ENV_PERIOD_MS, when a pressure sensor is fitted
//   mlx_update(sky_c, sensor_c, ok)                  every ENV_PERIOD_MS, when an MLX90614 is fitted
//   imu_update("kind,n,ax,ay,az,...")                every second, when an accelerometer is fitted
//   hw        ("tsl=...;env=...;baro=...;mlx=...;imu=...")   every minute: what was found where
//   nmea      (sentence)                             each GPS sentence
// Calibration (zero point, offset, dark) is applied in Python, so it can be
// changed from the web page without reflashing this sketch.
// The loop never blocks for long, so the GPS UART buffer can't overflow.
const unsigned long ENV_PERIOD_MS = 10000, HW_PERIOD_MS = 60000;
const unsigned long FRAME_MS = (unsigned long)INT_MS + 20;
unsigned long lastEnv = 0, lastFrame = 0, lastRetry = 0, lastHw = 0;

String hex2(uint8_t v) {
  String h = v < 16 ? "0x0" : "0x";
  h += String(v, HEX);
  return h;
}

void publishHw() {
  String s = "tsl=";
  if (tslOk) { s += "TSL2591 0x29 "; s += busName(tslBus); }
  else s += "none";
  s += ";env=";
  if (envType == ENV_NONE) s += "none";
  else { s += envType == ENV_SHT3X ? "SHT3x " : "HS3003 "; s += hex2(envAddr); s += " qwiic"; }
  s += ";baro=";
  if (baroType == BARO_NONE) s += "none";
  else {
    s += baroType == BARO_BMP5 ? (baroId == 0x51 ? "BMP585 " : "BMP581 ") : (baroId == 0x60 ? "BMP390 " : "BMP388 ");
    s += hex2(baroAddr); s += " "; s += busName(baroBus);
  }
  s += ";mlx=";
  if (mlxBus) { s += "MLX90614 0x5a "; s += busName(mlxBus); }
  else s += "none";
  s += ";imu=";
  if (imuType == IMU_NONE) s += "none";
  else {
    s += IMU_NAME[imuType]; s += " "; s += hex2(imuAddr); s += " "; s += busName(imuBus);
    if (imuType == IMU_LSM9DS1) {
      if (magAddr) { s += " mag "; s += hex2(magAddr); }
      else s += " no-mag";
    }
  }
  Bridge.notify("hw", s);
}

void publishEnv() {
  float t = 0, rh = 0;
  if (envType == ENV_NONE) envDetect();             // hot-plug / retry
  bool ok = envRead(t, rh);
  if (!ok) envType = ENV_NONE;
  Bridge.notify("env_update", t, rh, ok);

  static uint8_t tries = 0;                         // look for missing parts now and then (hot-plug)
  bool look = (tries++ % 6) == 0;
  if (baroType == BARO_NONE && look) baroDetect();
  if (baroType != BARO_NONE) {
    float pa = 0, baroC = 0;
    bool bok = baroRead(pa, baroC);
    if (!bok) baroType = BARO_NONE;
    Bridge.notify("baro_update", pa, baroC, bok);
  }
  if (!mlxBus && look) mlxDetect();
  if (mlxBus) {
    float obj = 0, amb = 0;
    bool mok = mlxRead(obj, amb);
    if (!mok && !mlxRead(obj, amb)) mlxBus = nullptr;     // one retry before giving up on it
    Bridge.notify("mlx_update", obj, amb, mlxBus != nullptr);
  }
}

void setup() {
  Bridge.begin();
  Wire.begin();
  Wire1.begin();
  Wire.setClock(100000);            // the MLX90614 (SMBus) can't go faster, on either bus;
  Wire1.setClock(100000);           // plenty for everything else
  GPS_SERIAL.begin(GPS_BAUD);
  tslOk = tslInit();
  envDetect();
  baroDetect();
  delay(250);                       // the MLX90614's first reading is ready 0.25 s after power-up
  mlxDetect();
  if (imuDetect()) imuReset(false);
  lastFrame = imuWindowStart = millis();
  lastHw = millis() - HW_PERIOD_MS + 3000;          // first report a few seconds after start
}

void loop() {
  pollGps();
  unsigned long now = millis();
  imuPoll(now);
  if (now - lastEnv >= ENV_PERIOD_MS) { lastEnv = now; publishEnv(); }
  if (now - lastHw >= HW_PERIOD_MS) { lastHw = now; publishHw(); }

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
