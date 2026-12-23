#include <Arduino.h>
#include <Wire.h>
#include <math.h>

const int PIN_SERVO_AZ = 18;
const int PIN_SERVO_EL = 19;
const int PIN_TRIG     = 5;
const int PIN_ECHO     = 17;
const int PIN_DOPPLER  = 34;
const int PIN_SDA      = 22;
const int PIN_SCL      = 21;

const int   AZ_MIN  = 30;
const int   AZ_MAX  = 150;
const int   AZ_STEP = 6;
const float TILT_DEG = 0.0f;
const bool  STAB_ON  = true;
const int   AZ_TRIM  = 0;
const int   EL_TRIM  = 0;
const float STAB_GAIN = 3.5f;
const bool  MPU_SWAP  = false;
const float EL_LIMIT  = 60.0f;

const int    N_FFT = 256;
const float  FS    = 1000.0f;
const float  F0    = 10.525e9f;
const float  C     = 3.0e8f;
const float  HZ_PER_MPS = 2.0f * F0 / C;
const int    K_MIN = 3;
const float  NOISE_DB = -10.0f;
const int    CAL_BEAMS = 20;
const float  QUIET_DB  = -15.0f;
float pOffset = 0;
float calBuf[CAL_BEAMS]; int calN = 0, beamNo = 0;

float re[N_FFT], im[N_FFT];

void servoAttach(int pin) { ledcAttach(pin, 50, 14); }
void servoWrite(int pin, int deg) {
  deg = constrain(deg, 0, 180);
  uint32_t us = 500 + (uint32_t)deg * (2400 - 500) / 180;
  ledcWrite(pin, us * 16383UL / 20000UL);
}

const uint8_t MPU = 0x68;
float roll = 0, pitch = 0;
unsigned long tPrevImu = 0;

int mpuFails = 0;
bool  mpuFlip = false;
float rollZero = 0, pitchZero = 0;
float gxBias = 0, gyBias = 0;
int mpuErr = 0;

bool mpuWrite(uint8_t reg, uint8_t val) {
  Wire.beginTransmission(MPU); Wire.write(reg); Wire.write(val);
  mpuErr = Wire.endTransmission();
  return mpuErr == 0;
}

bool mpuRead(uint8_t reg, uint8_t &val) {
  Wire.beginTransmission(MPU); Wire.write(reg);
  mpuErr = Wire.endTransmission(true);
  if (mpuErr != 0) return false;
  if (Wire.requestFrom(MPU, (uint8_t)1) != 1) { mpuErr = 9; return false; }
  val = Wire.read();
  return true;
}

bool mpuInit() {
  for (int attempt = 0; attempt < 5; attempt++) {
    Wire.end();
    Wire.begin(PIN_SDA, PIN_SCL, 50000);
    Wire.beginTransmission(MPU);
    mpuErr = Wire.endTransmission();
    if (mpuErr == 0 && mpuWrite(0x6B, 0)) {
      delay(10);
      return true;
    }
    delay(50);
  }
  return false;
}

void mpuUpdate() {
  uint8_t r[14];

  Wire.end();
  Wire.begin(PIN_SDA, PIN_SCL, 50000);
  bool ok = true;
  for (int i = 0; i < 14 && ok; i++) ok = mpuRead(0x3B + i, r[i]);
  if (!ok && mpuInit()) {
    ok = true;
    for (int i = 0; i < 14 && ok; i++) ok = mpuRead(0x3B + i, r[i]);
  }

  if (ok) {
    bool allFF = true;
    for (int i = 0; i < 6; i++) if (r[i] != 0xFF) allFF = false;
    if (allFF) { ok = false; mpuErr = 8; }
  }
  if (!ok) {
    if (++mpuFails % 10 == 0) {
      int e = mpuErr;
      bool w = mpuInit();
      Serial.printf("# MPU нет ответа (%d), код %d, перезапуск: %s\n", mpuFails, e, w ? "ok" : "нет");
    }
    tPrevImu = 0;
    return;
  }
  mpuFails = 0;
  int16_t ax = (int16_t)(r[0] << 8 | r[1]);
  int16_t ay = (int16_t)(r[2] << 8 | r[3]);
  int16_t az = (int16_t)(r[4] << 8 | r[5]);
  int16_t gx = (int16_t)(r[8] << 8 | r[9]);
  int16_t gy = (int16_t)(r[10] << 8 | r[11]);
  if (mpuFlip) { ay = -ay; az = -az; gy = -gy; }

  unsigned long t = micros();
  float dt = (tPrevImu == 0) ? 0.0f : (t - tPrevImu) * 1e-6f;
  tPrevImu = t;

  float rollAcc  = atan2f((float)ay, (float)az) * 57.2958f - rollZero;
  float pitchAcc = atan2f(-(float)ax, sqrtf((float)ay * ay + (float)az * az)) * 57.2958f - pitchZero;
  float gxs = (gx - gxBias) / 131.0f, gys = (gy - gyBias) / 131.0f;

  const float A = 0.96f;
  roll  = A * (roll  + gxs * dt) + (1 - A) * rollAcc;
  pitch = A * (pitch + gys * dt) + (1 - A) * pitchAcc;
}

float measureRangeCm() {
  digitalWrite(PIN_TRIG, LOW);  delayMicroseconds(2);
  digitalWrite(PIN_TRIG, HIGH); delayMicroseconds(10);
  digitalWrite(PIN_TRIG, LOW);
  unsigned long us = pulseIn(PIN_ECHO, HIGH, 25000UL);
  if (us == 0) return -1;
  return us * 0.0343f / 2.0f;
}

void fft(float *xr, float *xi, int n) {
  for (int i = 1, j = 0; i < n; i++) {
    int bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) { float t = xr[i]; xr[i] = xr[j]; xr[j] = t; t = xi[i]; xi[i] = xi[j]; xi[j] = t; }
  }
  for (int len = 2; len <= n; len <<= 1) {
    float ang = -2.0f * PI / len;
    float wr = cosf(ang), wi = sinf(ang);
    for (int i = 0; i < n; i += len) {
      float cr = 1, ci = 0;
      for (int k = 0; k < len / 2; k++) {
        int a = i + k, b = i + k + len / 2;
        float tr = xr[b] * cr - xi[b] * ci;
        float ti = xr[b] * ci + xi[b] * cr;
        xr[b] = xr[a] - tr; xi[b] = xi[a] - ti;
        xr[a] += tr;        xi[a] += ti;
        float ncr = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = ncr;
      }
    }
  }
}

void dopplerProcess(float &powerDb, float &velMps, float &widthMps) {
  const unsigned long Ts = (unsigned long)(1e6f / FS);
  unsigned long t0 = micros();
  float mean = 0;
  for (int i = 0; i < N_FFT; i++) {
    while (micros() - t0 < (unsigned long)i * Ts) {}
    re[i] = analogRead(PIN_DOPPLER);
    im[i] = 0;
    mean += re[i];
  }
  mean /= N_FFT;
  for (int i = 0; i < N_FFT; i++) {
    float w = 0.54f - 0.46f * cosf(2 * PI * i / (N_FFT - 1));
    re[i] = (re[i] - mean) * w / 4096.0f;
  }
  fft(re, im, N_FFT);

  float P0 = 0, P1 = 0, P2 = 0;
  for (int k = K_MIN; k < N_FFT / 2; k++) {
    float p = re[k] * re[k] + im[k] * im[k];
    float f = k * FS / N_FFT;
    P0 += p; P1 += p * f; P2 += p * f * f;
  }
  powerDb = 10.0f * log10f(P0 + 1e-12f);
  if (powerDb > -100) powerDb += pOffset;
  if (powerDb < NOISE_DB || P0 <= 0) { velMps = 0; widthMps = 0; return; }
  float fMean = P1 / P0;
  float fVar  = P2 / P0 - fMean * fMean;
  velMps   = fMean / HZ_PER_MPS;
  widthMps = sqrtf(fmaxf(fVar, 0)) / HZ_PER_MPS;
}

void mpuCalibrate() {
  float sr = 0, sp = 0, sgx = 0, sgy = 0; int n = 0;
  for (int k = 0; k < 50; k++) {
    uint8_t r[14]; bool ok = true;
    for (int i = 0; i < 14 && ok; i++) ok = mpuRead(0x3B + i, r[i]);
    if (ok && !(r[0] == 0xFF && r[2] == 0xFF && r[4] == 0xFF)) {
      int16_t ax = r[0] << 8 | r[1], ay = r[2] << 8 | r[3], az = r[4] << 8 | r[5];
      int16_t gx = r[8] << 8 | r[9], gy = r[10] << 8 | r[11];
      n++;
      if (n == 1) mpuFlip = (az < 0);
      if (mpuFlip) { ay = -ay; az = -az; gy = -gy; }
      sgx += gx; sgy += gy;
      sr += atan2f((float)ay, (float)az) * 57.2958f;
      sp += atan2f(-(float)ax, sqrtf((float)ay * ay + (float)az * az)) * 57.2958f;
    }
    delay(20);
  }
  if (n == 0) { Serial.println("# MPU: калибровка не удалась"); return; }
  rollZero = sr / n; pitchZero = sp / n;
  gxBias = sgx / n; gyBias = sgy / n;
  roll = 0; pitch = 0;
  Serial.printf("# MPU %s, ноль: крен %.1f, тангаж %.1f\n",
                mpuFlip ? "стоит чипом вниз (учла)" : "стоит чипом вверх", rollZero, pitchZero);
}

void setup() {
  Serial.begin(115200);
  delay(300);

  bool m = mpuInit();
  Serial.printf("# MPU %s (код %d)\n", m ? "ok" : "нет ответа", mpuErr);
  if (m) mpuCalibrate();
  pinMode(PIN_TRIG, OUTPUT);
  pinMode(PIN_ECHO, INPUT);
  analogReadResolution(12);
  analogSetPinAttenuation(PIN_DOPPLER, ADC_11db);
  servoAttach(PIN_SERVO_AZ);
  servoAttach(PIN_SERVO_EL);
  Serial.println("# meteoradar ready");
}

int az = AZ_MIN, dir = 1;

void loop() {
  for (int i = 0; i < 5; i++) { mpuUpdate(); delay(2); }
  float azRel = (az - 90) * DEG_TO_RAD;
  float el = TILT_DEG;
  float p = MPU_SWAP ? roll : pitch;
  float r = MPU_SWAP ? pitch : roll;
  if (STAB_ON) el -= STAB_GAIN * (p * cosf(azRel) + r * sinf(azRel));
  el = constrain(el, -EL_LIMIT, EL_LIMIT);
  servoWrite(PIN_SERVO_AZ, az + AZ_TRIM);
  servoWrite(PIN_SERVO_EL, (int)(90 + el) + EL_TRIM);
  delay(60);

  float rangeCm = measureRangeCm();
  float pDb, v, w;
  dopplerProcess(pDb, v, w);

  if (beamNo < CAL_BEAMS) {
    if (beamNo == 0) Serial.println("# калибровка шума: ~7 с не маши рукой перед антенной");
    if (pDb > -100) calBuf[calN++] = pDb;
    beamNo++;
    if (beamNo == CAL_BEAMS) {
      if (calN > 0) {
        for (int i = 1; i < calN; i++) for (int j = i; j > 0 && calBuf[j] < calBuf[j-1]; j--) {
          float t = calBuf[j]; calBuf[j] = calBuf[j-1]; calBuf[j-1] = t; }
        float floorDb = calBuf[calN / 2];
        pOffset = QUIET_DB - floorDb;
        Serial.printf("# шум %.1f дБ, поправка %+.1f дБ. Готово, можно махать рукой!\n", floorDb, pOffset);
      } else {
        Serial.println("# шум не измерен: проверь провод D34 и питание HB100");
      }
    }
    if (pDb > -100) pDb = -30.0f;
    v = 0; w = 0;
  }

  Serial.printf("D,%d,%.1f,%.1f,%.3f,%.3f,%.1f,%.1f,%.1f\n",
                az - 90, rangeCm, pDb, v, w, roll, pitch, el);

  az += dir * AZ_STEP;
  if (az >= AZ_MAX || az <= AZ_MIN) dir = -dir;
}
