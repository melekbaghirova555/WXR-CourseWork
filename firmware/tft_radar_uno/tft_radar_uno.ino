#include <Adafruit_GFX.h>
#include <MCUFRIEND_kbv.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

MCUFRIEND_kbv tft;

const float MAX_RANGE_CM = 200.0;
const int   AZ_STEP      = 6;
const int   AZ_LIM       = 60;
const float CELL_CM      = 16.0;
const float LVL_GREEN    = -8.0;
const float LVL_YELLOW   = 3.0;
const float LVL_RED      = 10.0;
const float TURB_WIDTH   = 2.5;
const float ALERT_RANGE  = 120.0;
const bool  SHOW_LEGEND  = true;

const int   ACX = 75;
const int   ACY = 118;
const int   AWX = 58;
const int   ARC = 68;
const float PPD = 2.2;

const int CX = 316;
const int CY = 304;
const int RW = 146;
const int RR = 176;

#define RGB(r, g, b) ((((r) & 0xF8) << 8) | (((g) & 0xFC) << 3) | ((b) >> 3))
#define C_BLACK   0x0000
#define C_WHITE   0xFFFF
#define C_GREY    RGB(90, 90, 90)
#define C_GREEN   RGB(0, 230, 0)
#define C_CYAN    RGB(0, 230, 255)
#define C_AMBER   RGB(255, 150, 0)
#define C_YEL     RGB(255, 255, 0)
#define C_WXG     RGB(0, 200, 0)
#define C_WXY     RGB(255, 226, 26)
#define C_WXR     RGB(255, 30, 30)
#define C_WXM     RGB(255, 60, 255)
#define C_SWEEP   RGB(0, 110, 40)
#define C_SKY     RGB(30, 130, 225)
#define C_GND     RGB(140, 85, 40)

const int NB = 2 * AZ_LIM / AZ_STEP + 1;
struct Beam { int16_t rng; uint16_t col; unsigned long t; };
Beam beams[NB];

char  buf[96];
uint8_t blen = 0;
unsigned long lastData = 0, lastBlink = 0;
bool  noData = true;
int   prevIdx = -1;
uint8_t alertKind = 0;
bool  bannerOn = false;

void pt(float r, float azDeg, int &x, int &y) {
  float a = azDeg * (float)M_PI / 180.0;
  x = CX + (int)lround(r * sin(a));
  y = CY - (int)lround(r * cos(a));
}

int idxOf(int az) { return (az + AZ_LIM) / AZ_STEP; }

void txt(int x, int y, uint8_t s, uint16_t fg, const char *t) {
  tft.setTextSize(s); tft.setTextColor(fg, C_BLACK); tft.setCursor(x, y); tft.print(t);
}

void txtF(int x, int y, uint8_t s, uint16_t fg, const __FlashStringHelper *t) {
  tft.setTextSize(s); tft.setTextColor(fg, C_BLACK); tft.setCursor(x, y); tft.print(t);
}

void num(int x, int y, uint8_t s, uint16_t fg, float v, int8_t w, uint8_t p) {
  char b[12];
  dtostrf(v, w, p, b);
  if (v >= 0) {
    int i = 0;
    while (b[i] == ' ') i++;
    if (i > 0) b[i - 1] = '+';
  }
  txt(x, y, s, fg, b);
}

void fillWedge(float r1, float r2, float a1, float a2, uint16_t col) {
  const int SUB = 3;
  for (int i = 0; i < SUB; i++) {
    float b1 = a1 + (a2 - a1) * i / SUB, b2 = a1 + (a2 - a1) * (i + 1) / SUB;
    int x1, y1, x2, y2, x3, y3, x4, y4;
    pt(r1, b1, x1, y1); pt(r2, b1, x2, y2); pt(r2, b2, x3, y3); pt(r1, b2, x4, y4);
    tft.fillTriangle(x1, y1, x2, y2, x3, y3, col);
    tft.fillTriangle(x1, y1, x3, y3, x4, y4, col);
  }
}

void drawRings(float a1, float a2) {
  int x1, y1, x2, y2;
  for (int i = 1; i <= 4; i++) {
    float r = RW * i / 4.0;
    for (float a = a1; a < a2 - 0.01; a += 1.0) {
      if (((int)floor(a + 100)) % 2) continue;
      pt(r, a, x1, y1); pt(r, a + 1.0, x2, y2);
      tft.drawLine(x1, y1, x2, y2, C_WHITE);
    }
  }
}

void drawPlane() {
  tft.fillRect(CX - 1, CY - 14, 3, 26, C_YEL);
  tft.fillRect(CX - 16, CY - 5, 33, 3, C_YEL);
  tft.fillRect(CX - 6, CY + 9, 13, 2, C_YEL);
}

void drawBeam(int idx, bool sweep) {
  int az = -AZ_LIM + idx * AZ_STEP;
  float a1 = az - AZ_STEP / 2.0, a2 = az + AZ_STEP / 2.0;
  if (a1 < -AZ_LIM) a1 = -AZ_LIM;
  if (a2 > AZ_LIM)  a2 = AZ_LIM;
  fillWedge(0, RW - 1, a1, a2, C_BLACK);
  drawRings(a1, a2);
  Beam &b = beams[idx];
  if (b.rng > 0 && b.col) {
    float rc1 = b.rng - CELL_CM / 2, rc2 = b.rng + CELL_CM / 2;
    if (rc1 < 0) rc1 = 0;
    if (rc2 > MAX_RANGE_CM) rc2 = MAX_RANGE_CM;
    if (rc1 < rc2) fillWedge(rc1 * RW / MAX_RANGE_CM, rc2 * RW / MAX_RANGE_CM - 1, a1 + 0.2, a2 - 0.2, b.col);
  }
  if (sweep) {
    int x, y; pt(RW - 2, az, x, y);
    tft.drawLine(CX, CY, x, y, C_SWEEP);
  }
  drawPlane();
}

void fmaCell(int col, uint8_t row, uint16_t c, const __FlashStringHelper *t) {
  int n = strlen_P((const char *)t);
  tft.fillRect(col * 96 + 2, 3 + row * 10, 92, 8, C_BLACK);
  txtF(col * 96 + (96 - n * 6) / 2, 3 + row * 10, 1, c, t);
}

void drawRollScale() {
  const int8_t ang[] = {-45, -30, -20, -10, 10, 20, 30, 45};
  for (int i = 0; i < 8; i++) {
    float a = ang[i] * (float)M_PI / 180.0, s = sin(a), c = cos(a);
    int r2 = (abs(ang[i]) == 30) ? 80 : 76;
    tft.drawLine(ACX + (int)lround(71 * s), ACY - (int)lround(71 * c),
                 ACX + (int)lround(r2 * s), ACY - (int)lround(r2 * c), C_WHITE);
  }
  for (int a = -45; a < 45; a += 3) {
    float b1 = a * (float)M_PI / 180.0, b2 = (a + 3) * (float)M_PI / 180.0;
    tft.drawLine(ACX + (int)lround(71 * sin(b1)), ACY - (int)lround(71 * cos(b1)),
                 ACX + (int)lround(71 * sin(b2)), ACY - (int)lround(71 * cos(b2)), C_WHITE);
  }
  tft.fillTriangle(ACX, ACY - 72, ACX - 6, ACY - 81, ACX + 6, ACY - 81, C_YEL);
}

void drawCompass() {
  int x1, y1, x2, y2;
  for (int a = -62; a < 62; a++) {
    pt(RR, a, x1, y1); pt(RR, a + 1, x2, y2);
    tft.drawLine(x1, y1, x2, y2, C_WHITE);
  }
  for (int a = -60; a <= 60; a += 5) {
    pt(RR, a, x1, y1); pt(RR - (a % 10 == 0 ? 9 : 5), a, x2, y2);
    tft.drawLine(x1, y1, x2, y2, C_WHITE);
  }
  const char *lab[] = {"30", "33", "0", "3", "6"};
  for (int i = 0; i < 5; i++) {
    pt(RR - 20, -60 + 30 * i, x1, y1);
    txt(x1 - strlen(lab[i]) * 6, y1 - 7, 2, C_WHITE, lab[i]);
  }
  tft.fillRect(CX - 1, CY - RR - 12, 3, 22, C_YEL);
  for (int i = 1; i <= 4; i++) {
    pt(RW * i / 4.0, -68, x1, y1);
    char s[6]; itoa((int)(MAX_RANGE_CM * i / 4), s, 10);
    txt(x1 - strlen(s) * 3, y1 - 4, 1, C_CYAN, s);
  }
}

void drawStatic() {
  tft.fillScreen(C_BLACK);
  for (int i = 1; i < 5; i++) tft.drawFastVLine(i * 96, 2, 19, C_WHITE);
  fmaCell(0, 0, C_GREEN, F("WXR"));  fmaCell(0, 1, C_CYAN, F("ON"));
  fmaCell(1, 0, C_GREEN, F("STAB")); fmaCell(1, 1, C_CYAN, F("ROLL/PTCH"));
  fmaCell(2, 0, C_GREEN, F("SCAN")); fmaCell(2, 1, C_CYAN, F("120 DEG"));
  fmaCell(3, 0, C_GREEN, F("TURB")); fmaCell(3, 1, C_CYAN, F("DET"));
  fmaCell(4, 0, C_GREEN, F("LINK"));
  tft.drawFastVLine(152, 26, 294, C_GREY);

  drawRollScale();
  const __FlashStringHelper *nm[] = {F("PWR"), F("VEL"), F("WID"), F("ROLL"), F("PTCH"), F("TILT")};
  const __FlashStringHelper *un[] = {F("dB"), F("m/s"), F("m/s"), F("DEG"), F("DEG"), F("DEG")};
  for (int i = 0; i < 6; i++) {
    txtF(4, 214 + i * 18, 1, C_WHITE, nm[i]);
    txtF(116, 214 + i * 18, 1, C_CYAN, un[i]);
  }

  for (int i = 0; i < NB; i++) drawBeam(i, false);
  drawCompass();
  txtF(158, 30, 1, C_WHITE, F("AZ"));
  txtF(158, 52, 1, C_WHITE, F("RNG"));
  txtF(256, 52, 1, C_CYAN, F("CM"));
  txtF(434, 284, 2, C_CYAN, F("WXR"));
  txtF(398, 306, 1, C_WHITE, F("TILT"));

  if (SHOW_LEGEND) {
    const uint16_t lc[] = {C_WXG, C_WXY, C_WXR, C_WXM};
    const __FlashStringHelper *ln[] = {F("LIGHT"), F("MODERATE"), F("HEAVY"), F("TURB")};
    for (int i = 0; i < 4; i++) {
      tft.fillRect(158, 272 + i * 12, 8, 8, lc[i]);
      txtF(170, 272 + i * 12, 1, C_WHITE, ln[i]);
    }
  }
}

bool inAdi(float x, float y, int m) {
  return fabs(x) <= AWX - m && x * x + y * y <= (float)(ARC - m) * (ARC - m);
}

void span(int a, int b, int y, uint16_t c) {
  if (b >= a) tft.drawFastHLine(ACX + a, y, b - a + 1, c);
}

void adiLine(float nx, float ny, float base, float w, uint16_t c) {
  float cx = nx * base, cy = ny * base;
  for (float u = -w / 2; u <= w / 2; u += 1.0) {
    float x = cx + u * ny, y = cy - u * nx;
    if (inAdi(x, y, 3)) tft.fillRect(ACX + (int)lround(x), ACY - (int)lround(y), 1, 2, c);
  }
}

void drawADI(float roll, float pitch) {
  float rr = roll * (float)M_PI / 180.0;
  float sn = sin(rr), cs = cos(rr);
  float off = -pitch * PPD;
  for (int yu = ARC; yu >= -ARC; yu--) {
    int sy = ACY - yu;
    float e = sqrt((float)ARC * ARC - (float)yu * yu);
    if (e > AWX) e = AWX;
    int xl = -(int)e, xr = (int)e;
    float k = cs * yu - off;
    if (fabs(sn) < 0.002) {
      span(xl, xr, sy, k >= 0 ? C_SKY : C_GND);
      continue;
    }
    float x0 = k / sn;
    int xi = x0 < xl - 1 ? xl - 1 : (x0 > xr ? xr : (int)lround(x0));
    if (sn > 0) { span(xl, xi, sy, C_SKY); span(xi + 1, xr, sy, C_GND); }
    else        { span(xl, xi, sy, C_GND); span(xi + 1, xr, sy, C_SKY); }
  }

  float nx = -sn, ny = cs;
  adiLine(nx, ny, off, 2 * ARC, C_WHITE);
  for (int p = -20; p <= 20; p += 5) {
    if (p == 0) continue;
    float w = (p % 10 == 0) ? 30 : 14;
    float base = off + p * PPD;
    adiLine(nx, ny, base, w, C_WHITE);
    if (p % 10 == 0) {
      char s[4]; itoa(abs(p), s, 10);
      for (int side = -1; side <= 1; side += 2) {
        float u = side * (w / 2 + 9);
        float x = nx * base + u * ny, y = ny * base - u * nx;
        if (inAdi(x, y, 9) && !(fabs(y) < 12 && fabs(x) > 12)) {
          tft.setTextSize(1); tft.setTextColor(C_WHITE);
          tft.setCursor(ACX + (int)lround(x) - 5, ACY - (int)lround(y) - 3);
          tft.print(s);
        }
      }
    }
  }

  float cl = roll; if (cl > 50) cl = 50; if (cl < -50) cl = -50;
  float pr = cl * (float)M_PI / 180.0, px = -sin(pr), py = cos(pr);
  tft.fillTriangle(ACX + (int)lround(px * 67), ACY - (int)lround(py * 67),
                   ACX + (int)lround(px * 59 + py * 6), ACY - (int)lround(py * 59 - px * 6),
                   ACX + (int)lround(px * 59 - py * 6), ACY - (int)lround(py * 59 + px * 6), C_YEL);

  tft.fillRect(ACX - 50, ACY - 2, 31, 5, C_BLACK);
  tft.fillRect(ACX - 49, ACY - 1, 29, 3, C_YEL);
  tft.fillRect(ACX - 23, ACY - 2, 5, 13, C_BLACK);
  tft.fillRect(ACX - 22, ACY - 1, 3, 11, C_YEL);
  tft.fillRect(ACX + 20, ACY - 2, 31, 5, C_BLACK);
  tft.fillRect(ACX + 21, ACY - 1, 29, 3, C_YEL);
  tft.fillRect(ACX + 18, ACY - 2, 5, 13, C_BLACK);
  tft.fillRect(ACX + 19, ACY - 1, 3, 11, C_YEL);
  tft.fillRect(ACX - 3, ACY - 3, 7, 7, C_YEL);
  tft.fillRect(ACX - 2, ACY - 2, 5, 5, C_BLACK);
}

void showPanel(int az, float rng, float p, float v, float w, float roll, float pitch, float el, uint16_t col) {
  drawADI(roll, pitch);
  if (p > -100) num(40, 210, 2, C_GREEN, p, 6, 1);
  else txtF(40, 210, 2, C_AMBER, F(" ---- "));
  num(40, 228, 2, C_GREEN, v, 6, 2);
  num(40, 246, 2, C_GREEN, w, 6, 2);
  num(40, 264, 2, C_GREEN, roll, 6, 1);
  num(40, 282, 2, C_GREEN, pitch, 6, 1);
  num(40, 300, 2, C_GREEN, el, 6, 1);

  num(182, 26, 2, C_GREEN, az, 4, 0);
  if (rng > 0) num(182, 48, 2, C_GREEN, rng, 5, 1);
  else txtF(182, 48, 2, C_AMBER, F("  ---"));
  num(428, 306, 1, C_CYAN, el, 5, 1);

  const __FlashStringHelper *lv = F("        ");
  if (col == C_WXG) lv = F("   LIGHT");
  else if (col == C_WXY) lv = F("MODERATE");
  else if (col == C_WXR) lv = F("   HEAVY");
  else if (col == C_WXM) lv = F("    TURB");
  txtF(378, 26, 2, col ? col : C_WHITE, lv);
}

void showLink(bool ok) {
  if (ok) fmaCell(4, 1, C_GREEN, F("OK"));
  else    fmaCell(4, 1, C_AMBER, F("NO DATA"));
}

void showBanner(bool on) {
  tft.fillRect(10, 191, 132, 16, C_BLACK);
  tft.fillRect(258, 82, 116, 16, C_BLACK);
  if (!on || alertKind == 0) return;
  if (alertKind == 2) {
    txtF(22, 191, 2, C_WXR, F("W/S AHEAD"));
    txtF(262, 82, 2, C_WXR, F("W/S AHEAD"));
  } else {
    txtF(28, 191, 2, C_AMBER, F("WX AHEAD"));
    txtF(268, 82, 2, C_AMBER, F("WX AHEAD"));
  }
}

uint16_t levelColor(float p, float w) {
  if (p < -100) return 0;
  if (w >= TURB_WIDTH && p >= LVL_YELLOW) return C_WXM;
  if (p >= LVL_RED)    return C_WXR;
  if (p >= LVL_YELLOW) return C_WXY;
  if (p >= LVL_GREEN)  return C_WXG;
  return 0;
}

void checkAlerts() {
  uint8_t k = 0;
  unsigned long now = millis();
  for (int i = 0; i < NB; i++) {
    int az = -AZ_LIM + i * AZ_STEP;
    Beam &b = beams[i];
    if (!b.col || b.rng <= 0 || b.rng > ALERT_RANGE || abs(az) > 30 || now - b.t > 3000) continue;
    if (b.col == C_WXM) k = 2;
    else if (b.col == C_WXR && k < 1) k = 1;
  }
  if (k != alertKind) { alertKind = k; bannerOn = true; showBanner(true); }
}

void handleLine(char *s) {
  if (s[0] != 'D' || s[1] != ',') return;
  float f[8];
  int n = 0;
  char *tok = strtok(s + 2, ",");
  while (tok && n < 8) { f[n++] = atof(tok); tok = strtok(NULL, ","); }
  if (n != 8) return;
  int az = (int)lround(f[0]);
  if (az < -AZ_LIM || az > AZ_LIM) return;
  int idx = idxOf(az);
  uint16_t col = levelColor(f[2], f[4]);
  beams[idx].rng = (int16_t)lround(f[1]);
  beams[idx].col = col;
  beams[idx].t = millis();
  if (prevIdx >= 0 && prevIdx != idx) drawBeam(prevIdx, false);
  drawBeam(idx, true);
  prevIdx = idx;
  showPanel(az, f[1], f[2], f[3], f[4], f[5], f[6], f[7], col);
  checkAlerts();
  lastData = millis();
  if (noData) { noData = false; showLink(true); }
}

void setup() {
  Serial.begin(115200);
  uint16_t ID = tft.readID();
  if (ID == 0xD3D3) ID = 0x9486;
  tft.begin(ID);
  tft.setRotation(1);
  memset(beams, 0, sizeof(beams));
  drawStatic();
  showPanel(0, -1, -120, 0, 0, 0, 0, 0, 0);
  showLink(false);
}

void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      if (blen) { buf[blen] = 0; handleLine(buf); blen = 0; }
    } else if (blen < sizeof(buf) - 1) {
      buf[blen++] = c;
    } else {
      blen = 0;
    }
  }
  unsigned long now = millis();
  if (alertKind && now - lastBlink > 500) {
    lastBlink = now; bannerOn = !bannerOn; showBanner(bannerOn);
  }
  if (!noData && now - lastData > 3000) { noData = true; showLink(false); }
}
