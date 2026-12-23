MODE        = "radar"
ESP32_PORT  = "COM4"
SCREEN_PORT = "COM6"
SHOW_WINDOW = True
SOUND       = True
VOICE       = True
SHOW_SWEEP  = True
FULLSCREEN  = True
SHOW_LEGEND = True

LVL_GREEN   = -8.0
LVL_YELLOW  = 3.0
LVL_RED     = 10.0
TURB_WIDTH  = 2.5
ALERT_RANGE = 120

import argparse
import math
import queue
import sys
import threading
import time

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation
from matplotlib.patches import Wedge, Circle, Polygon, Rectangle, FancyBboxPatch
from matplotlib.transforms import Affine2D

MAX_RANGE_CM = 200
AZ_STEP = 6
AZ_LIM = 60
PERSIST_S = 6.0


PANEL_BG = "#2b3540"
BEZEL    = "#3a4652"
BEZEL_HI = "#566472"
SCREEN   = "#000000"
WHITE    = "#ffffff"
GREY     = "#a9b4bd"
CYAN     = "#29e6ff"
GREEN    = "#2cff3c"
AMBER    = "#ff9f00"
YELLOW   = "#ffee00"
MAGENTA  = "#ff3cff"
RED      = "#ff2020"
SKY      = "#1d8fe6"
GROUND   = "#8c5a2a"
TAPE     = "#4a4f55"
WX_GREEN = "#14c82a"
WX_YEL   = "#ffe600"
WX_RED   = "#ff1e1e"
WX_MAG   = "#ff2bff"
C_GREEN, C_YEL, C_RED, C_MAG = WX_GREEN, WX_YEL, WX_RED, WX_MAG
LEVELS = [(LVL_GREEN, C_GREEN, "СЛАБО"), (LVL_YELLOW, C_YEL, "УМЕРЕННО"), (LVL_RED, C_RED, "СИЛЬНО")]
FONT = "DejaVu Sans"
MONO = "DejaVu Sans Mono"

def classify(power_db, width):
    if power_db < -100:
        return None, ""
    if width >= TURB_WIDTH and power_db >= LVL_YELLOW:
        return C_MAG, "ТУРБУЛЕНТНОСТЬ"
    col, name = None, ""
    for thr, c, n in LEVELS:
        if power_db >= thr:
            col, name = c, n
    return col, name


def level(power_db):
    if power_db < LVL_YELLOW:
        return 1.0 + (power_db - LVL_GREEN) / (LVL_YELLOW - LVL_GREEN)
    if power_db < LVL_RED:
        return 2.0 + (power_db - LVL_YELLOW) / (LVL_RED - LVL_YELLOW)
    return min(3.8, 3.0 + (power_db - LVL_RED) / 5.0)


class Source:
    def __init__(self, port=None, baud=115200):
        self.ser = None
        self.t0 = time.time()
        self.demo_az = -AZ_LIM
        self.demo_dir = 1
        self.last_demo = 0.0
        self.demo = port is None
        if port:
            import serial
            self.ser = serial.Serial(port, baud, timeout=0.05)

    def lines(self):
        if self.ser:
            out = []
            while self.ser.in_waiting:
                out.append(self.ser.readline().decode(errors="ignore").strip())
            return out
        if time.time() - self.last_demo < 0.25:
            return []
        self.last_demo = time.time()
        return [self._demo_line()]

    def _demo_line(self, t=None):
        t = (time.time() - self.t0) if t is None else t
        az = self.demo_az
        self.demo_az += self.demo_dir * AZ_STEP
        if abs(self.demo_az) >= AZ_LIM:
            self.demo_dir *= -1
        rng, p, v, w = -1, -18 + np.random.randn(), 0.0, 1.5
        if abs(az + 24) <= 20:
            rng = 140 + 12 * math.sin(t / 2) - 0.6 * abs(az + 24)
            p = 16 - abs(az + 24) * 1.15 + np.random.randn()
            v, w = 1.2, 1.6
        elif abs(az - 18) <= 7:
            rng = 85 + 6 * math.sin(t / 3)
            p = 8 + np.random.randn()
            v, w = 3.5, 3.0 + 0.3 * np.random.rand()
        elif abs(az - 48) <= 6:
            rng = 175
            p = -5 + np.random.randn()
            v, w = 0.6, 1.0
        roll = 12 * math.sin(t / 3)
        pitch = 5 * math.sin(t / 5)
        el = -3.5 * (pitch * math.cos(math.radians(az)) + roll * math.sin(math.radians(az)))
        el = max(-60.0, min(60.0, el))
        return f"D,{az},{rng:.1f},{p:.1f},{v:.3f},{w:.3f},{roll:.1f},{pitch:.1f},{el:.1f}"


class Screen:
    def __init__(self, port, baud=115200):
        import serial
        self.ser = serial.Serial(port, baud, timeout=0)
        print(f"Экран UNO: порт {port} открыт, жду перезагрузку UNO...")
        time.sleep(2.5)

    def send(self, line):
        if line.startswith("D,"):
            self.ser.write((line + "\n").encode())


class Sound:
    def __init__(self, enabled=True, voice=True):
        self.q = queue.Queue()
        self.last = {}
        self.ok = False
        self.voice_ok = False
        if not enabled:
            return
        try:
            import winsound
            self.ok = True
        except ImportError:
            print("Звук: winsound нет (не Windows) — звук выключен")
            return
        if voice:
            try:
                import pyttsx3
                self.voice_ok = True
            except ImportError:
                print("Голос: pyttsx3 не установлен — будут только сигналы (pip install pyttsx3)")
        threading.Thread(target=self._worker, daemon=True).start()

    def alert(self, kind, every_s=5.0):
        if not self.ok:
            return
        now = time.time()
        if now - self.last.get(kind, 0) < every_s:
            return
        self.last[kind] = now
        if self.q.qsize() < 2:
            self.q.put(kind)

    def _worker(self):
        import winsound
        engine = None
        while True:
            kind = self.q.get()
            try:
                if kind == "windshear":
                    for _ in range(2):
                        winsound.Beep(1400, 140)
                        winsound.Beep(1000, 140)
                    if self.voice_ok:
                        if engine is None:
                            import pyttsx3
                            engine = pyttsx3.init()
                            engine.setProperty("rate", 165)
                        engine.say("Windshear ahead. Windshear ahead.")
                        engine.runAndWait()
                elif kind == "weather":
                    winsound.Beep(880, 220)
                    winsound.Beep(880, 220)
                elif kind == "ping":
                    winsound.Beep(1900, 25)
            except Exception as e:
                print("Звук:", e)


def pol(r, az_deg):
    a = math.radians(90 - az_deg)
    return r * math.cos(a), r * math.sin(a)


def smooth_noise(shape, passes=6, seed=7):
    rnd = np.random.default_rng(seed).standard_normal(shape)
    for _ in range(passes):
        rnd = (rnd + np.roll(rnd, 1, 0) + np.roll(rnd, -1, 0) + np.roll(rnd, 1, 1) + np.roll(rnd, -1, 1)) / 5
    return rnd / (np.abs(rnd).max() + 1e-9)


def hex_rgba(h, a=1.0):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)] + [a]


class Display:
    A_RES, R_RES = 1.0, 2.0
    IMG_W, IMG_H = 760, 380

    def __init__(self, src, screen, sound):
        self.src, self.screen, self.sound = src, screen, sound
        self.beams = {}
        self.state = dict(az=0, rng=-1, p=-99, v=0, w=0, roll=0, pitch=0, el=0)
        self.shown = dict(v=0.0, rng=0.0, roll=0.0, pitch=0.0, el=0.0)
        self.last_rx = 0.0
        self.prev_az = 0
        self.sweep_dir = 1
        self.alert = None

        self._prepare_wx_grid()

        plt.rcParams["toolbar"] = "None"
        plt.rcParams["font.family"] = FONT
        self.fig = plt.figure(figsize=(16, 9), facecolor=PANEL_BG)
        try:
            self.fig.canvas.manager.set_window_title("Метеорадар ВС — PFD / ND (макет WXR, стиль A320)")
        except Exception:
            pass
        self._build_cockpit()
        self._build_pfd()
        self._build_nd()

    def _prepare_wx_grid(self):
        R = MAX_RANGE_CM
        self.na = int(2 * AZ_LIM / self.A_RES) + 1
        self.nr = int(R / self.R_RES) + 1
        self.a_axis = np.linspace(-AZ_LIM, AZ_LIM, self.na)
        self.r_axis = np.linspace(0, R, self.nr)
        self.noise = smooth_noise((self.na, self.nr))
        xs = np.linspace(-R, R, self.IMG_W)
        ys = np.linspace(0, R, self.IMG_H)
        X, Y = np.meshgrid(xs, ys)
        rr = np.hypot(X, Y)
        aa = np.degrees(np.arctan2(X, Y))
        self.img_mask = (rr <= R) & (np.abs(aa) <= AZ_LIM)
        self.img_ai = np.clip(np.round((aa + AZ_LIM) / self.A_RES), 0, self.na - 1).astype(int)
        self.img_ri = np.clip(np.round(rr / self.R_RES), 0, self.nr - 1).astype(int)
        self.lut = np.array([[0, 0, 0, 0], hex_rgba(WX_GREEN), hex_rgba(WX_YEL), hex_rgba(WX_RED), hex_rgba(WX_MAG)])

    def _bezel(self, x, y, w, h, name):
        f = self.fig
        f.patches.append(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.012",
                                        transform=f.transFigure, fc=BEZEL, ec=BEZEL_HI, lw=2, zorder=-3))
        m = 0.011
        f.patches.append(FancyBboxPatch((x + m, y + m * 2.4), w - 2 * m, h - m * 3.6,
                                        boxstyle="round,pad=0,rounding_size=0.004", transform=f.transFigure,
                                        fc=SCREEN, ec="#0b0b0b", lw=3, zorder=-2))
        for cx, cy in ((x + 0.006, y + 0.011), (x + w - 0.006, y + 0.011),
                       (x + 0.006, y + h - 0.011), (x + w - 0.006, y + h - 0.011)):
            f.patches.append(Circle((cx, cy), 0.0032, transform=f.transFigure, fc="#6b7885", ec="#1b1e21", lw=1))
        f.text(x + w / 2, y + 0.0135, name, color="#dfe6ec", fontsize=9, ha="center", va="center", weight="bold")
        return x + m, y + m * 2.4, w - 2 * m, h - m * 3.6

    def _build_cockpit(self):
        f = self.fig
        self.src_txt = None
        bottom = 0.085 if SHOW_LEGEND else 0.02
        top = 0.985
        self.pfd_box = self._bezel(0.03, bottom, 0.435, top - bottom, "CAPT PFD")
        self.nd_box = self._bezel(0.49, bottom, 0.48, top - bottom, "CAPT ND")
        if not SHOW_LEGEND:
            return
        y = 0.04
        f.text(0.03, y, "ЦВЕТА:", color=GREY, fontsize=10, weight="bold", va="center")
        items = [(WX_GREEN, "слабые осадки"), (WX_YEL, "умеренные"), (WX_RED, "сильные / гроза"),
                 (WX_MAG, "турбулентность"), (GREEN, "режим включён / измерено"), (CYAN, "заданное значение"),
                 (AMBER, "предупреждение")]
        for (c, n), x in zip(items, (0.078, 0.172, 0.257, 0.366, 0.471, 0.63, 0.767)):
            f.patches.append(Rectangle((x, y - 0.011), 0.014, 0.022, transform=f.transFigure, fc=c, ec="none"))
            f.text(x + 0.019, y, n, color="#e3e9ee", fontsize=10, va="center")

    def _build_pfd(self):
        x, y, w, h = self.pfd_box
        ax = self.fig.add_axes([x, y, w, h])
        ax.set_facecolor(SCREEN)
        fw, fh = self.fig.get_size_inches()
        ratio = (h * fh) / (w * fw)
        ax.set_xlim(-1.5, 1.5)
        ax.set_ylim(0.12 - 1.5 * ratio, 0.12 + 1.5 * ratio)
        ax.axis("off")
        self.pax = ax
        cy = 0.0
        self.adi_c = cy
        self.PSC = 0.05
        Rc, H = 0.82, 0.66
        self.adi_R, self.adi_H = Rc, H
        t = np.linspace(0, 2 * np.pi, 240)
        shape = np.column_stack([Rc * np.cos(t), cy + np.clip(Rc * np.sin(t), -H, H)])
        clip = Polygon(shape, closed=True, fc="none", ec="none", transform=ax.transData)
        ax.add_patch(clip)
        self.att_parts = []
        sky = Rectangle((-3, cy), 6, 4, fc=SKY, ec="none", zorder=1)
        gnd = Rectangle((-3, cy - 4), 6, 4, fc=GROUND, ec="none", zorder=1)
        hor = plt.Line2D([-3, 3], [cy, cy], color=WHITE, lw=2.2, zorder=3)
        ax.add_patch(sky)
        ax.add_patch(gnd)
        ax.add_line(hor)
        self.att_parts += [sky, gnd, hor]
        self.ladder_txt = []
        for k in np.arange(-30, 30.1, 2.5):
            if k == 0:
                continue
            yy = cy + k * self.PSC
            half = 0.22 if k % 10 == 0 else (0.11 if k % 5 == 0 else 0.05)
            ln = plt.Line2D([-half, half], [yy, yy], color=WHITE, lw=1.7 if k % 10 == 0 else 1.2, zorder=4)
            ax.add_line(ln)
            self.att_parts.append(ln)
            if k % 10 == 0:
                for sx in (-1, 1):
                    tt = ax.text(sx * (half + 0.08), yy, f"{abs(int(k))}", color=WHITE, fontsize=10.5,
                                 ha="center", va="center", weight="bold", zorder=4, clip_on=True)
                    self.ladder_txt.append((tt, sx * (half + 0.08), yy))
        for art in self.att_parts:
            art.set_clip_path(clip)
        for tt, _, _ in self.ladder_txt:
            tt.set_clip_path(clip)
        rr = 0.76
        for d in (-45, -30, -20, -10, 10, 20, 30, 45):
            a = math.radians(90 + d)
            L = 0.09 if abs(d) == 30 else (0.05 if abs(d) in (10, 20) else 0.04)
            lw = 2.0 if abs(d) != 45 else 1.6
            ax.plot([rr * math.cos(a), (rr + L) * math.cos(a)], [cy + rr * math.sin(a), cy + (rr + L) * math.sin(a)],
                    color=WHITE, lw=lw, zorder=7, solid_capstyle="butt")
        th = np.radians(np.linspace(90 - 45, 90 + 45, 100))
        ax.plot(rr * np.cos(th), cy + rr * np.sin(th), color=WHITE, lw=1.4, zorder=7)
        for s in (-1, 1):
            a = math.radians(90 + s * 67)
            for off in (-0.02, 0.02):
                px, py = -math.sin(a) * off, math.cos(a) * off
                ax.plot([rr * math.cos(a) + px, (rr + 0.06) * math.cos(a) + px],
                        [cy + rr * math.sin(a) + py, cy + (rr + 0.06) * math.sin(a) + py], color=GREEN, lw=1.8,
                        zorder=7)
        ax.add_patch(Polygon([(0, cy + rr), (-0.045, cy + rr + 0.075), (0.045, cy + rr + 0.075)], closed=True,
                             fc=YELLOW, ec="none", zorder=7))
        self.roll_ptr = Polygon([(0, cy + rr - 0.01), (-0.045, cy + rr - 0.085), (0.045, cy + rr - 0.085)],
                                closed=True, fc=YELLOW, ec="none", zorder=8)
        self.slip = Polygon([(-0.055, cy + rr - 0.12), (0.055, cy + rr - 0.12), (0.045, cy + rr - 0.095),
                             (-0.045, cy + rr - 0.095)], closed=True, fc=YELLOW, ec="none", zorder=8)
        ax.add_patch(self.roll_ptr)
        ax.add_patch(self.slip)
        for sx in (-1, 1):
            ax.add_patch(Polygon([(sx * 0.46, cy + 0.02), (sx * 0.18, cy + 0.02), (sx * 0.18, cy - 0.085),
                                  (sx * 0.14, cy - 0.085), (sx * 0.14, cy - 0.02), (sx * 0.46, cy - 0.02)],
                                 closed=True, fc="#000", ec=YELLOW, lw=2.2, zorder=9))
        ax.add_patch(Rectangle((-0.025, cy - 0.025), 0.05, 0.05, fc="#000", ec=YELLOW, lw=2.2, zorder=9))

        self.vtape = self._tape(-1.34, -0.95, cy, 0.17, 0, 10, 0.5, 1, "VEL", "m/s", left=True)
        self.rtape = self._tape(0.95, 1.34, cy, 0.0065, 0, 300, 10, 50, "RNG", "cm", left=False)

        fy = cy + 1.2
        cols = (("SCAN", "±60°", GREEN, CYAN), ("STAB", "ROLL/PITCH", GREEN, CYAN),
                ("DOPPLER", "FFT 256", GREEN, CYAN), ("PWS", "ARM", WHITE, CYAN), ("WXR", "", WHITE, WHITE))
        cw = 2.9 / 5
        self.fma = []
        for i, (a, b, ca, cb) in enumerate(cols):
            x0 = -1.45 + i * cw
            if i:
                ax.plot([x0, x0], [fy - 0.14, fy + 0.2], color=WHITE, lw=1.2, zorder=5)
            t1 = ax.text(x0 + cw / 2, fy + 0.09, a, color=ca, fontsize=12.5, ha="center", va="center", weight="bold")
            t2 = ax.text(x0 + cw / 2, fy - 0.05, b, color=cb, fontsize=10, ha="center", va="center")
            self.fma.append((t1, t2))
        self.fma_box = Rectangle((-1.45 + 3 * cw + 0.06, fy + 0.02), cw - 0.12, 0.15, fc="none", ec=WHITE, lw=1.6,
                                 zorder=6)
        ax.add_patch(self.fma_box)
        self.fma_box.set_visible(False)

        self.pfd_ws = ax.text(0, cy - 0.42, "W/S AHEAD", color=RED, fontsize=19, ha="center", va="center",
                              weight="bold", zorder=12)
        self.pfd_ws.set_visible(False)

        hy = cy - H - 0.17
        self.hdg_y = hy
        strip = Rectangle((-0.8, hy - 0.08), 1.6, 0.16, fc=TAPE, ec="none", zorder=2)
        ax.add_patch(strip)
        self.HSC = 0.026
        self.hdg_arts, self.hdg_lbl = [], []
        for d in range(-90, 91, 5):
            xx = d * self.HSC
            L = 0.06 if d % 10 == 0 else 0.035
            ln = plt.Line2D([xx, xx], [hy + 0.08, hy + 0.08 - L], color=WHITE, lw=1.4, zorder=3)
            ax.add_line(ln)
            ln.set_clip_path(strip)
            self.hdg_arts.append(ln)
            if d % 10 == 0:
                tt = ax.text(xx, hy - 0.025, f"{d:+d}" if d else "0", color=WHITE, fontsize=9.5, ha="center",
                             va="center", zorder=3, clip_on=True)
                tt.set_clip_path(strip)
                self.hdg_arts.append(tt)
                self.hdg_lbl.append((tt, xx))
        ax.plot([0, 0], [hy - 0.1, hy + 0.11], color=YELLOW, lw=3, zorder=5)
        ax.text(-0.04, hy - 0.2, "ANT TILT", color=CYAN, fontsize=12, ha="right", va="center", weight="bold")
        self.el_txt = ax.text(0.04, hy - 0.2, "", color=GREEN, fontsize=13, ha="left", va="center", weight="bold",
                              family=MONO)
        self.att_txt = ax.text(0, hy - 0.36, "", color=WHITE, fontsize=10, ha="center", va="center", family=MONO)

    def _tape(self, x0, x1, cy, scale, vmin, vmax, minor, major, title, unit, left):
        ax = self.pax
        hh = 0.85
        bg = Rectangle((x0, cy - hh), x1 - x0, 2 * hh, fc=TAPE, ec="none", zorder=2)
        ax.add_patch(bg)
        arts, labels = [], []
        edge = x1 if left else x0
        sgn = -1 if left else 1
        v = vmin
        while v <= vmax + 1e-9:
            is_major = abs(v / major - round(v / major)) < 1e-6
            L = 0.075 if is_major else 0.045
            ln = plt.Line2D([edge, edge + sgn * L], [cy + v * scale] * 2, color=WHITE, lw=1.5, zorder=3)
            ax.add_line(ln)
            arts.append(ln)
            if is_major:
                tt = ax.text(edge + sgn * 0.11, cy + v * scale, f"{v:g}", color=WHITE, fontsize=11,
                             ha="right" if left else "left", va="center", zorder=3, clip_on=True)
                arts.append(tt)
                labels.append((tt, cy + v * scale))
            v += minor
        for a in arts:
            a.set_clip_path(bg)
        ax.add_line(plt.Line2D([x0, x1], [cy + hh] * 2, color=WHITE, lw=1.2, zorder=4))
        ax.add_line(plt.Line2D([x0, x1], [cy - hh] * 2, color=WHITE, lw=1.2, zorder=4))
        if left:
            ax.add_line(plt.Line2D([x0 + 0.02, x1 + 0.06], [cy, cy], color=YELLOW, lw=3, zorder=6))
            ax.add_patch(Polygon([(x1 + 0.02, cy), (x1 + 0.1, cy + 0.045), (x1 + 0.1, cy - 0.045)], closed=True,
                                 fc=YELLOW, ec="none", zorder=6))
            val = ax.text((x0 + x1) / 2 - 0.03, cy - hh - 0.1, "", color=GREEN, fontsize=14, ha="center",
                          va="center", weight="bold", family=MONO, zorder=6)
            ax.text((x0 + x1) / 2 + 0.15, cy - hh - 0.1, unit, color=CYAN, fontsize=9.5, ha="left", va="center")
        else:
            ax.add_patch(Rectangle((x0 - 0.04, cy - 0.08), (x1 - x0) + 0.06, 0.16, fc="#000", ec=YELLOW, lw=2,
                                   zorder=5))
            val = ax.text((x0 + x1) / 2, cy, "", color=GREEN, fontsize=15, ha="center", va="center", weight="bold",
                          family=MONO, zorder=6)
            ax.text((x0 + x1) / 2, cy - hh - 0.1, unit, color=CYAN, fontsize=9.5, ha="center", va="center")
        ax.text((x0 + x1) / 2, cy + hh + 0.09, title, color=WHITE, fontsize=10.5, ha="center", va="center",
                weight="bold")
        return dict(arts=arts, labels=labels, val=val, cy=cy, scale=scale, hh=hh)

    def _build_nd(self):
        x, y, w, h = self.nd_box
        ax = self.fig.add_axes([x, y, w, h])
        ax.set_facecolor(SCREEN)
        ax.axis("off")
        R = MAX_RANGE_CM
        fw, fh = self.fig.get_size_inches()
        ratio = (h * fh) / (w * fw)
        ax.set_xlim(-R * 0.97, R * 0.97)
        yr = 1.94 * R * ratio
        ax.set_ylim(-0.4 * R, -0.4 * R + yr)
        top = -0.4 * R + yr
        self.ax = ax
        self.wx_rgba = np.zeros((self.IMG_H, self.IMG_W, 4))
        self.wx_img = ax.imshow(self.wx_rgba, extent=[-R, R, 0, R], origin="lower", interpolation="nearest",
                                zorder=2)
        arc = np.radians(np.linspace(90 - 68, 90 + 68, 300))
        ax.plot(R * np.cos(arc), R * np.sin(arc), color=WHITE, lw=1.8, zorder=5)
        for d in range(-65, 66, 5):
            a = math.radians(90 - d)
            L = 9 if d % 10 == 0 else 5
            ax.plot([R * math.cos(a), (R + L) * math.cos(a)], [R * math.sin(a), (R + L) * math.sin(a)],
                    color=WHITE, lw=1.5, zorder=5)
            if d % 10 == 0:
                big = d % 30 == 0
                xl, yl = pol(R + (22 if big else 19), d)
                ax.text(xl, yl, f"{(d % 360) // 10}", color=WHITE, fontsize=14 if big else 10, ha="center",
                        va="center", rotation=-d, weight="bold" if big else "normal", zorder=5)
        ax.plot([0, 0], [R - 14, R + 14], color=YELLOW, lw=3.5, zorder=7)
        ax.add_patch(Polygon([(0, R - 16), (-5, R - 24), (0, R - 32), (5, R - 24)], closed=True, fc="none",
                             ec=GREEN, lw=1.8, zorder=7))
        th = np.radians(np.linspace(90 - 64, 90 + 64, 200))
        for frac in (0.25, 0.5, 0.75):
            r = R * frac
            ax.plot(r * np.cos(th), r * np.sin(th), color=WHITE, lw=1.0, ls=(0, (2, 5)), zorder=5)
            xl, yl = pol(r, -64)
            ax.text(xl - 3, yl + 5, f"{r / 100:.1f}", color=CYAN, fontsize=11, ha="right", va="center",
                    weight="bold", zorder=5)
        for xs, ys in (([0, 0], [-16, 16]), ([-16, 16], [5, 5]), ([-6, 6], [-13, -13])):
            ax.plot(xs, ys, color=YELLOW, lw=3.2, zorder=8, solid_capstyle="butt")
        for s in (-AZ_LIM, AZ_LIM):
            xa, ya = pol(R, s)
            ax.plot([0, xa], [0, ya], color="#24323a", lw=0.8, zorder=1)

        self.trail = [Wedge((0, 0), R, 0, 1, fc=CYAN, ec="none", alpha=a, zorder=3) for a in (0.10, 0.05, 0.025)]
        for t in self.trail:
            ax.add_patch(t)
            t.set_visible(SHOW_SWEEP)
        (self.sweep,) = ax.plot([0, 0], [0, R], color=CYAN, lw=1.0, alpha=0.6, zorder=4)
        self.sweep.set_visible(SHOW_SWEEP)

        self.ws_stripes = [Wedge((0, 0), 10, 0, 1, width=6, fc=("#ff1e1e" if i % 2 == 0 else "#000"),
                                 ec="none", zorder=9) for i in range(6)]
        for s in self.ws_stripes:
            ax.add_patch(s)
            s.set_visible(False)
        self.ws_rays = [ax.plot([], [], color=AMBER, lw=2, zorder=9)[0] for _ in range(2)]

        L = -R * 0.94
        T = top - R * 0.08
        self.nd_tl = []
        for i, (lab, unit) in enumerate((("PWR", "dB"), ("VEL", "m/s"), ("SW", "m/s"))):
            ax.text(L, T - i * 18, lab, color=WHITE, fontsize=11, va="center")
            self.nd_tl.append(ax.text(L + 36, T - i * 18, "", color=GREEN, fontsize=13.5, va="center",
                                      weight="bold", family=MONO))
            ax.text(L + 96, T - i * 18, unit, color=CYAN, fontsize=9.5, va="center")
        Rr = R * 0.94
        self.cell_name = ax.text(Rr, T, "", color=WHITE, fontsize=14, ha="right", va="center", weight="bold")
        self.cell_brg = ax.text(Rr, T - 18, "", color=GREEN, fontsize=13, ha="right", va="center", weight="bold",
                                family=MONO)
        self.cell_dist = ax.text(Rr - 14, T - 36, "", color=GREEN, fontsize=13, ha="right", va="center",
                                 weight="bold", family=MONO)
        self.cell_unit = ax.text(Rr, T - 36, "m", color=CYAN, fontsize=10, ha="right", va="center")
        self.wxr_txt = ax.text(L, -R * 0.12, "WXR", color=GREEN, fontsize=14, va="center", weight="bold")
        self.tilt_txt = ax.text(L, -R * 0.21, "", color=CYAN, fontsize=13, va="center", weight="bold", family=MONO)
        ax.text(L, -R * 0.30, "GAIN CAL   STAB ON", color=CYAN, fontsize=10, va="center")
        self.link_txt = ax.text(Rr, -R * 0.12, "", color=GREEN, fontsize=11, ha="right", va="center", weight="bold")
        self.az_txt = ax.text(Rr, -R * 0.21, "", color=WHITE, fontsize=11, ha="right", va="center", family=MONO)
        ax.text(Rr - 13, -R * 0.30, "RANGE 2.0", color=WHITE, fontsize=10, ha="right", va="center")
        ax.text(Rr, -R * 0.30, "m", color=CYAN, fontsize=10, ha="right", va="center")
        self.nd_alert = ax.text(0, -R * 0.25, "", color=RED, fontsize=18, ha="center", va="center", weight="bold",
                                zorder=12)

    def _ingest(self, lines=None):
        for line in (self.src.lines() if lines is None else lines):
            if self.screen:
                self.screen.send(line)
            if not line.startswith("D,"):
                continue
            try:
                _, az, rng, p, v, w, roll, pitch, el = line.split(",")
                az = int(round(float(az)))
                rng, p, v, w = float(rng), float(p), float(v), float(w)
                roll, pitch, el = float(roll), float(pitch), float(el)
            except ValueError:
                continue
            self.last_rx = time.time()
            if az != self.prev_az:
                self.sweep_dir = 1 if az > self.prev_az else -1
            self.prev_az = az
            self.state.update(az=az, rng=rng, p=p, v=v, w=w, roll=roll, pitch=pitch, el=el)
            col, name = classify(p, w)
            self.beams[az] = dict(rng=rng, p=p, v=v, w=w, col=col, name=name, t=time.time())
            if col and rng > 0:
                self.sound.alert("ping", every_s=0.4)

    def _alerts(self):
        now = time.time()
        ws = wx = None
        for az, b in self.beams.items():
            if now - b["t"] > 3.0 or not b["col"] or b["rng"] <= 0 or b["rng"] > ALERT_RANGE or abs(az) > 30:
                continue
            if b["col"] == C_MAG and (ws is None or b["rng"] < ws[1]):
                ws = (az, b["rng"])
            elif b["col"] == C_RED and (wx is None or b["rng"] < wx[1]):
                wx = (az, b["rng"])
        if ws:
            self.alert = ("windshear", ws[0], ws[1], now + 2.5)
            self.sound.alert("windshear", every_s=6)
        elif wx and (self.alert is None or now > self.alert[3]):
            self.alert = ("weather", wx[0], wx[1], now + 2.0)
            self.sound.alert("weather", every_s=5)

    def _render_wx(self, now):
        R = MAX_RANGE_CM
        F = np.zeros((self.na, self.nr))
        T = np.zeros((self.na, self.nr), dtype=bool)
        G = np.zeros((self.na, self.nr), dtype=bool)
        A = self.a_axis[:, None]
        Rg = self.r_axis[None, :]
        for az, b in self.beams.items():
            age = now - b["t"]
            if not b["col"] or b["rng"] <= 0 or age > PERSIST_S:
                continue
            lvl = level(b["p"])
            rc = min(b["rng"], R - 16)
            prof = np.exp(-((Rg - rc) / 22.0) ** 2 - ((A - az) / 7.0) ** 2)
            prof *= 1 + 0.16 * self.noise
            c = lvl * prof
            F = np.maximum(F, c)
            G |= prof >= 0.35
            if b["col"] == C_MAG:
                T |= c >= 1.5
        idx = np.zeros(F.shape, dtype=np.int8)
        idx[(F >= 1) | G] = 1
        idx[F >= 2] = 2
        idx[F >= 3] = 3
        idx[T & (F >= 1.5)] = 4
        img_idx = idx[self.img_ai, self.img_ri]
        img_idx[~self.img_mask] = 0
        self.wx_img.set_data(self.lut[img_idx])

    def _nearest_cell(self, now):
        best = None
        for az, b in self.beams.items():
            if not b["col"] or b["rng"] <= 0 or now - b["t"] > PERSIST_S:
                continue
            danger = b["col"] in (C_RED, C_MAG)
            key = (0 if danger else 1, b["rng"])
            if best is None or key < best[0]:
                best = (key, az, b)
        return best

    def update(self, _=None, lines=None):
        self._ingest(lines)
        self._alerts()
        now = time.time()
        st = self.state
        R = MAX_RANGE_CM
        sh = self.shown
        k = 0.3
        for key in ("roll", "pitch", "el", "v"):
            sh[key] += k * (st[key] - sh[key])
        if st["rng"] > 0:
            sh["rng"] += k * (st["rng"] - sh["rng"])

        self._render_wx(now)
        az = st["az"]
        x, y = pol(R, az)
        self.sweep.set_data([0, x], [0, y])
        for i, t in enumerate(self.trail):
            a0 = 90 - az + self.sweep_dir * (i * 3)
            a1 = a0 + self.sweep_dir * 3
            t.set_theta1(min(a0, a1))
            t.set_theta2(max(a0, a1))

        fail = st["p"] <= -100
        self.nd_tl[0].set_text(f"{st['p']:+5.1f}" if not fail else " FAIL")
        self.nd_tl[0].set_color(AMBER if fail else GREEN)
        self.nd_tl[1].set_text(f"{st['v']:5.2f}")
        self.nd_tl[2].set_text(f"{st['w']:5.2f}")
        self.tilt_txt.set_text(f"TILT {st['el']:+5.1f}°")
        lr = "L" if az < 0 else ("R" if az > 0 else "")
        self.az_txt.set_text(f"ANT AZ {abs(az):2d}{lr}")
        alive = (now - self.last_rx) < 2.0
        if self.src.demo:
            self.link_txt.set_text("DEMO")
            self.link_txt.set_color(AMBER)
        else:
            self.link_txt.set_text("ESP32 LINK" if alive else "NO DATA")
            self.link_txt.set_color(GREEN if alive else AMBER)

        cell = self._nearest_cell(now)
        if cell:
            _, caz, b = cell
            names = {C_MAG: "TURB", C_RED: "WX RED", C_YEL: "WX YEL", C_GREEN: "WX GRN"}
            self.cell_name.set_text(names.get(b["col"], "WX"))
            self.cell_name.set_color(MAGENTA if b["col"] == C_MAG else (AMBER if b["col"] == C_RED else WHITE))
            side = "L" if caz < 0 else ("R" if caz > 0 else "")
            self.cell_brg.set_text(f"{abs(caz):02d}°{side}")
            self.cell_dist.set_text(f"{b['rng'] / 100:4.2f}")
            self.cell_unit.set_visible(True)
        else:
            self.cell_name.set_text("NO WX")
            self.cell_name.set_color(GREY)
            self.cell_brg.set_text("")
            self.cell_dist.set_text("")
            self.cell_unit.set_visible(False)

        active = self.alert and now < self.alert[3]
        blink = int(now * 3) % 2 == 0
        ws_on = bool(active and self.alert[0] == "windshear")
        if active:
            if ws_on:
                self.nd_alert.set_text("W/S AHEAD")
                self.nd_alert.set_color(RED)
                self.nd_alert.set_visible(True)
            else:
                self.nd_alert.set_text("WEATHER AHEAD")
                self.nd_alert.set_color(AMBER)
                self.nd_alert.set_visible(blink)
        else:
            self.nd_alert.set_visible(False)
        for s in self.ws_stripes:
            s.set_visible(ws_on)
        for ln in self.ws_rays:
            ln.set_visible(ws_on)
        if ws_on:
            _, waz, wr, _ = self.alert
            r0 = max(20.0, min(wr, R) - 18)
            th = 90 - waz
            for i, s in enumerate(self.ws_stripes):
                s.set_radius(r0 + (i + 1) * 6)
                s.set_width(6)
                s.set_theta1(th - 11)
                s.set_theta2(th + 11)
            for ln, d in zip(self.ws_rays, (-11, 11)):
                x0, y0 = pol(r0 * 0.35, waz + d)
                x1, y1 = pol(r0, waz + d)
                ln.set_data([x0, x1], [y0, y1])

        roll, pitch = sh["roll"], sh["pitch"]
        cy = self.adi_c
        rot = Affine2D().translate(0, -pitch * self.PSC).rotate_deg_around(0, cy, roll)
        tr = rot + self.pax.transData
        for art in self.att_parts:
            art.set_transform(tr)
        for t, tx, ty in self.ladder_txt:
            px, py = rot.transform((tx, ty))
            t.set_position((px, py))
            t.set_rotation(roll)
            inside = (px * px + (py - cy) ** 2 < (self.adi_R - 0.08) ** 2) and abs(py - cy) < self.adi_H - 0.06
            t.set_visible(inside)
        ptr = Affine2D().rotate_deg_around(0, cy, roll) + self.pax.transData
        self.roll_ptr.set_transform(ptr)
        self.slip.set_transform(ptr)

        for tape, val, fmt in ((self.vtape, sh["v"], "{:4.1f}"), (self.rtape, sh["rng"], "{:4.0f}")):
            ttr = Affine2D().translate(0, -val * tape["scale"]) + self.pax.transData
            for a in tape["arts"]:
                a.set_transform(ttr)
            tape["val"].set_text(fmt.format(val))
            for t, y0 in tape["labels"]:
                yy = y0 - val * tape["scale"] - tape["cy"]
                hide_box = abs(yy) < (0.12 if tape is self.rtape else 0.05)
                t.set_visible(abs(yy) < tape["hh"] - 0.06 and not hide_box)
        if st["rng"] <= 0:
            self.rtape["val"].set_text("---")

        e = max(-60.0, min(60.0, sh["el"]))
        htr = Affine2D().translate(-e * self.HSC, 0) + self.pax.transData
        for a in self.hdg_arts:
            a.set_transform(htr)
        for t, x0 in self.hdg_lbl:
            t.set_visible(abs(x0 - e * self.HSC) < 0.74)
        self.el_txt.set_text(f"{st['el']:+5.1f}°")
        self.att_txt.set_text(f"ROLL {st['roll']:+5.1f}°   PITCH {st['pitch']:+5.1f}°")

        self.pfd_ws.set_visible(ws_on)
        self.fma_box.set_visible(ws_on)
        pws1, pws2 = self.fma[3]
        pws1.set_text("W/S" if ws_on else "PWS")
        pws1.set_color(RED if ws_on else WHITE)
        pws2.set_text("AHEAD" if ws_on else "ARM")
        pws2.set_color(RED if ws_on else CYAN)
        w2 = self.fma[4][1]
        if self.src.demo:
            w2.set_text("DEMO")
            w2.set_color(AMBER)
        else:
            w2.set_text("ESP32" if alive else "NO DATA")
            w2.set_color(WHITE if alive else AMBER)

        return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", help="порт ESP32")
    ap.add_argument("--demo", action="store_true", help="демо без железа")
    ap.add_argument("--screen", help="порт Arduino UNO с экраном 3.5\"")
    ap.add_argument("--nowin", action="store_true", help="без окна (только экран UNO)")
    ap.add_argument("--nosound", action="store_true", help="без звука")
    if len(sys.argv) == 1:
        argv = ["--demo"] if MODE == "demo" else ["--port", ESP32_PORT]
        if SCREEN_PORT:
            argv += ["--screen", SCREEN_PORT]
        if not SHOW_WINDOW:
            argv += ["--nowin"]
        if not SOUND:
            argv += ["--nosound"]
        print("Запуск с настройками:", " ".join(argv))
        args = ap.parse_args(argv)
    else:
        args = ap.parse_args()
    if not args.port and not args.demo:
        ap.error("укажите --port или --demo")
    if args.screen and args.port and args.screen == args.port:
        ap.error("--screen и --port должны быть РАЗНЫМИ портами (UNO и ESP32)")

    src = Source(None if args.demo else args.port)
    screen = Screen(args.screen) if args.screen else None

    if args.nowin:
        if not screen:
            ap.error("--nowin работает только вместе с экраном UNO")
        print("Работаю. Остановить: красный квадрат в PyCharm или Ctrl+C")
        try:
            while True:
                for line in src.lines():
                    screen.send(line)
                    if line:
                        print(line)
                time.sleep(0.01)
        except KeyboardInterrupt:
            return

    sound = Sound(enabled=not args.nosound, voice=VOICE)
    disp = Display(src, screen, sound)
    disp._anim = FuncAnimation(disp.fig, disp.update, interval=70, cache_frame_data=False)
    if FULLSCREEN:
        try:
            mgr = plt.get_current_fig_manager()
            try:
                mgr.window.state("zoomed")
            except Exception:
                mgr.full_screen_toggle()
        except Exception:
            pass
    plt.show()


if __name__ == "__main__":
    main()
