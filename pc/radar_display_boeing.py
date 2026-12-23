MODE        = "radar"
ESP32_PORT  = "COM4"
SCREEN_PORT = "COM6"
SHOW_WINDOW = True
SOUND       = True
VOICE       = True
SHOW_SWEEP  = True
FULLSCREEN  = True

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

PANEL_BG = "#16191c"
BEZEL    = "#2a2e33"
BEZEL_HI = "#41474e"
SCREEN   = "#000000"
WHITE    = "#f2f2f2"
GREY     = "#9aa3ab"
CYAN     = "#22e4ff"
GREEN    = "#2bff4a"
AMBER    = "#ffb000"
MAGENTA  = "#ff3cff"
SKY      = "#2f86de"
GROUND   = "#8a5527"
TAPE     = "#3b3f45"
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
            self.fig.canvas.manager.set_window_title("Метеорадар ВС — PFD / ND (макет WXR)")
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
        f.patches.append(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.018",
                                        transform=f.transFigure, fc=BEZEL, ec=BEZEL_HI, lw=2, zorder=-3))
        m = 0.012
        f.patches.append(FancyBboxPatch((x + m, y + m * 2.4), w - 2 * m, h - m * 3.6,
                                        boxstyle="round,pad=0,rounding_size=0.006", transform=f.transFigure,
                                        fc=SCREEN, ec="#0b0b0b", lw=3, zorder=-2))
        for cx, cy in ((x + 0.007, y + 0.012), (x + w - 0.007, y + 0.012),
                       (x + 0.007, y + h - 0.012), (x + w - 0.007, y + h - 0.012)):
            f.patches.append(Circle((cx, cy), 0.0035, transform=f.transFigure, fc="#555c63", ec="#1b1e21", lw=1))
        f.patches.append(Circle((x + 0.035, y + 0.0145), 0.0075, transform=f.transFigure,
                                fc="#202326", ec="#5c636b", lw=1.5))
        f.text(x + 0.048, y + 0.0145, "BRT", color=GREY, fontsize=7, va="center")
        f.text(x + w / 2, y + 0.0145, name, color="#c9d0d6", fontsize=9, ha="center", va="center", weight="bold")
        return x + m, y + m * 2.4, w - 2 * m, h - m * 3.6

    def _build_cockpit(self):
        f = self.fig
        self.src_txt = None
        self.pfd_box = self._bezel(0.022, 0.085, 0.44, 0.9, "PFD")
        self.nd_box = self._bezel(0.475, 0.085, 0.503, 0.9, "ND  ·  WXR")
        y = 0.04
        f.text(0.025, y, "ЛЕГЕНДА:", color=GREY, fontsize=10, weight="bold", va="center")
        items = [(WX_GREEN, "слабые осадки"), (WX_YEL, "умеренные"), (WX_RED, "сильные / гроза"),
                 (WX_MAG, "турбулентность"), (AMBER, "предупреждение"), (CYAN, "режимы радара")]
        for (c, n), x in zip(items, (0.09, 0.19, 0.28, 0.395, 0.505, 0.625)):
            f.patches.append(Rectangle((x, y - 0.011), 0.014, 0.022, transform=f.transFigure, fc=c, ec="none"))
            f.text(x + 0.019, y, n, color="#d6dde3", fontsize=10, va="center")
        f.text(0.978, y, "PFD — авиагоризонт и антенна    ND — картина погоды", color=GREY, fontsize=9.5,
               ha="right", va="center")

    def _build_pfd(self):
        x, y, w, h = self.pfd_box
        ax = self.fig.add_axes([x, y, w, h])
        ax.set_facecolor(SCREEN)
        fw, fh = self.fig.get_size_inches()
        ratio = (h * fh) / (w * fw)
        ax.set_xlim(-1.5, 1.5)
        ax.set_ylim(0.15 - 1.5 * ratio, 0.15 + 1.5 * ratio)
        ax.set_aspect("equal", adjustable="box", anchor="C")
        ax.axis("off")
        self.pax = ax
        cy = 0.05
        self.adi_c = cy
        self.PSC = 0.05
        hw = 0.7
        self.adi_hw = hw
        clip = FancyBboxPatch((-hw, cy - hw), 2 * hw, 2 * hw, boxstyle="round,pad=0,rounding_size=0.12",
                              fc="none", ec="none", transform=ax.transData)
        ax.add_patch(clip)
        self.adi_clip = clip
        self.att_parts = []
        sky = Rectangle((-3, cy), 6, 4, fc=SKY, ec="none", zorder=1)
        gnd = Rectangle((-3, cy - 4), 6, 4, fc=GROUND, ec="none", zorder=1)
        hor = plt.Line2D([-3, 3], [cy, cy], color=WHITE, lw=2, zorder=3)
        for art in (sky, gnd):
            ax.add_patch(art)
            self.att_parts.append(art)
        ax.add_line(hor)
        self.att_parts.append(hor)
        self.ladder_txt = []
        for k in np.arange(-30, 30.1, 2.5):
            if k == 0:
                continue
            yy = cy + k * self.PSC
            half = 0.24 if k % 10 == 0 else (0.12 if k % 5 == 0 else 0.06)
            ln = plt.Line2D([-half, half], [yy, yy], color=WHITE, lw=1.6 if k % 10 == 0 else 1.2, zorder=4)
            ax.add_line(ln)
            self.att_parts.append(ln)
            if k % 10 == 0:
                for sx in (-1, 1):
                    t = ax.text(sx * (half + 0.07), yy, f"{abs(int(k))}", color=WHITE, fontsize=10,
                                ha="center", va="center", weight="bold", zorder=4, clip_on=True)
                    self.ladder_txt.append((t, sx * (half + 0.07), yy))
        for art in self.att_parts:
            art.set_clip_path(clip)
        for t, _, _ in self.ladder_txt:
            t.set_clip_path(clip)
        ax.add_patch(FancyBboxPatch((-hw, cy - hw), 2 * hw, 2 * hw, boxstyle="round,pad=0,rounding_size=0.12",
                                    fc="none", ec="#000", lw=2, zorder=6))
        rr = 0.62
        th = np.radians(np.linspace(30, 150, 100))
        ax.plot(rr * np.cos(th), cy + rr * np.sin(th), color=WHITE, lw=1.6, zorder=7)
        for d in (-60, -45, -30, -20, -10, 10, 20, 30, 45, 60):
            t = math.radians(90 + d)
            L = 0.07 if abs(d) in (30, 60) else 0.04
            if abs(d) in (45,):
                L = 0.035
            ax.plot([rr * math.cos(t), (rr + L) * math.cos(t)], [cy + rr * math.sin(t), cy + (rr + L) * math.sin(t)],
                    color=WHITE, lw=1.8, zorder=7)
        ax.add_patch(Polygon([(0, cy + rr), (-0.04, cy + rr + 0.06), (0.04, cy + rr + 0.06)], closed=True,
                             fc=WHITE, ec="none", zorder=7))
        self.roll_ptr = Polygon([(0, cy + rr - 0.005), (-0.045, cy + rr - 0.07), (0.045, cy + rr - 0.07)],
                                closed=True, fc=WHITE, ec="none", zorder=8)
        self.slip = Rectangle((-0.045, cy + rr - 0.095), 0.09, 0.02, fc=WHITE, ec="none", zorder=8)
        ax.add_patch(self.roll_ptr)
        ax.add_patch(self.slip)
        for sx in (-1, 1):
            wing = Polygon([(sx * 0.42, cy + 0.018), (sx * 0.17, cy + 0.018), (sx * 0.17, cy - 0.07),
                            (sx * 0.135, cy - 0.07), (sx * 0.135, cy - 0.018), (sx * 0.42, cy - 0.018)],
                           closed=True, fc="#000", ec=WHITE, lw=1.8, zorder=9)
            ax.add_patch(wing)
        ax.add_patch(Rectangle((-0.022, cy - 0.022), 0.044, 0.044, fc="#000", ec=WHITE, lw=1.8, zorder=9))

        self.vtape = self._tape(-1.22, -0.76, cy, 0.16, 0, 10, 0.5, 1, "VEL", "m/s", left=True)
        self.rtape = self._tape(0.76, 1.22, cy, 0.0062, 0, 300, 10, 50, "RNG", "cm", left=False)

        top = cy + 1.1
        for i, (txt, sub) in enumerate((("SCAN", "±60°"), ("STAB", "ROLL/PITCH"), ("PWS", "ARM"))):
            x0 = -0.66 + i * 0.44
            if i:
                ax.plot([x0, x0], [top, top + 0.2], color=GREY, lw=1, zorder=5)
            t = ax.text(x0 + 0.22, top + 0.13, txt, color=GREEN, fontsize=13, ha="center", va="center",
                        weight="bold")
            s = ax.text(x0 + 0.22, top + 0.04, sub, color=WHITE, fontsize=8.5, ha="center", va="center")
            if i == 2:
                self.fma_pws, self.fma_pws_sub = t, s
        self.fma_box = Rectangle((0.22, top + 0.08), 0.44, 0.1, fc="none", ec=GREEN, lw=1.5, zorder=6)
        ax.add_patch(self.fma_box)
        self.fma_box.set_visible(False)

        self.pfd_ws = ax.text(0, cy - 0.42, "WINDSHEAR", color="#ff2020", fontsize=20, ha="center", va="center",
                              weight="bold", zorder=12)
        self.pfd_ws.set_visible(False)

        by = cy - hw - 0.17
        ax.add_patch(FancyBboxPatch((-0.62, by - 0.1), 1.24, 0.2, boxstyle="round,pad=0,rounding_size=0.03",
                                    fc=TAPE, ec="none", zorder=2))
        for d in range(-60, 61, 10):
            xx = d / 60 * 0.56
            L = 0.06 if d % 30 == 0 else 0.035
            ax.plot([xx, xx], [by + 0.1, by + 0.1 - L], color=WHITE, lw=1.4, zorder=3)
            if d % 30 == 0:
                ax.text(xx, by - 0.035, f"{d:+d}" if d else "0", color=WHITE, fontsize=8.5, ha="center",
                        va="center", zorder=3)
        self.el_ptr = Polygon([(0, by + 0.1), (-0.035, by + 0.16), (0.035, by + 0.16)], closed=True,
                              fc=CYAN, ec="none", zorder=4)
        ax.add_patch(self.el_ptr)
        self.el_txt = ax.text(0, by - 0.19, "", color=CYAN, fontsize=13, ha="center", va="center", weight="bold",
                              family=MONO)
        self.att_txt = ax.text(0, by - 0.34, "", color=WHITE, fontsize=10, ha="center", va="center", family=MONO)
        self.ladder_rot = Affine2D()

    def _tape(self, x0, x1, cy, scale, vmin, vmax, minor, major, title, unit, left):
        ax = self.pax
        hh = 1.0
        bg = Rectangle((x0, cy - hh), x1 - x0, 2 * hh, fc=TAPE, ec="none", zorder=2)
        ax.add_patch(bg)
        arts = []
        labels = []
        edge = x1 if left else x0
        sgn = -1 if left else 1
        v = vmin
        while v <= vmax + 1e-9:
            is_major = abs(v / major - round(v / major)) < 1e-6
            L = 0.08 if is_major else 0.045
            ln = plt.Line2D([edge, edge + sgn * L], [cy + v * scale] * 2, color=WHITE, lw=1.4, zorder=3)
            ax.add_line(ln)
            arts.append(ln)
            if is_major:
                lab = f"{v:g}"
                t = ax.text(edge + sgn * 0.14, cy + v * scale, lab, color=WHITE, fontsize=10.5,
                            ha="right" if left else "left", va="center", zorder=3, clip_on=True)
                arts.append(t)
                labels.append((t, cy + v * scale))
            v += minor
        for a in arts:
            a.set_clip_path(bg)
        bw = 0.34
        bx = (x1 - bw - 0.02) if left else (x0 + 0.02)
        ptr = 0.05
        if left:
            pts = [(bx, cy - 0.065), (bx + bw, cy - 0.065), (bx + bw, cy - 0.02), (bx + bw + ptr, cy),
                   (bx + bw, cy + 0.02), (bx + bw, cy + 0.065), (bx, cy + 0.065)]
        else:
            pts = [(bx, cy - 0.065), (bx + bw, cy - 0.065), (bx + bw, cy + 0.065), (bx, cy + 0.065),
                   (bx, cy + 0.02), (bx - ptr, cy), (bx, cy - 0.02)]
        ax.add_patch(Polygon(pts, closed=True, fc="#000", ec=WHITE, lw=1.6, zorder=5))
        val = ax.text(bx + bw / 2, cy, "", color=WHITE, fontsize=15, ha="center", va="center", weight="bold",
                      family=MONO, zorder=6)
        ax.text((x0 + x1) / 2, cy + hh + 0.11, title, color=WHITE, fontsize=10, ha="center", va="center",
                weight="bold")
        ax.text((x0 + x1) / 2, cy + hh + 0.035, unit, color=CYAN, fontsize=9, ha="center", va="center")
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
        ax.set_ylim(-0.42 * R, -0.42 * R + yr)
        ax.set_aspect("equal", adjustable="box", anchor="C")
        self.nd_top = -0.42 * R + yr
        self.ax = ax
        self.wx_rgba = np.zeros((self.IMG_H, self.IMG_W, 4))
        self.wx_img = ax.imshow(self.wx_rgba, extent=[-R, R, 0, R], origin="lower", interpolation="nearest",
                                zorder=2)
        arc = np.radians(np.linspace(90 - 68, 90 + 68, 300))
        ax.plot(R * np.cos(arc), R * np.sin(arc), color=WHITE, lw=1.8, zorder=5)
        for d in range(-65, 66, 5):
            t = math.radians(90 - d)
            L = 9 if d % 10 == 0 else 5
            ax.plot([R * math.cos(t), (R - L) * math.cos(t)], [R * math.sin(t), (R - L) * math.sin(t)],
                    color=WHITE, lw=1.5, zorder=5)
            if d % 30 == 0:
                hdg = d % 360
                lab = f"{hdg // 10}"
                xl, yl = pol(R - 22, d)
                ax.text(xl, yl, lab, color=WHITE, fontsize=15 if d == 0 else 13, ha="center", va="center",
                        rotation=-d, weight="bold", zorder=5)
            elif d % 10 == 0:
                hdg = d % 360
                xl, yl = pol(R - 18, d)
                ax.text(xl, yl, f"{hdg // 10}", color=WHITE, fontsize=8.5, ha="center", va="center",
                        rotation=-d, zorder=5)
        ax.add_patch(Polygon([(-17, R + 6), (17, R + 6), (17, R + 30), (-17, R + 30)], closed=True,
                             fc="#000", ec=WHITE, lw=1.6, zorder=6))
        ax.text(0, R + 18, "000", color=WHITE, fontsize=15, ha="center", va="center", weight="bold", zorder=7)
        ax.plot([0, 0], [R - 12, R + 6], color=WHITE, lw=2.2, zorder=6)
        ax.text(-24, R + 18, "TRK", color=GREEN, fontsize=12, ha="right", va="center", weight="bold")
        ax.text(24, R + 18, "MAG", color=GREEN, fontsize=12, ha="left", va="center", weight="bold")
        th = np.radians(np.linspace(90 - 66, 90 + 66, 200))
        ax.plot(R / 2 * np.cos(th), R / 2 * np.sin(th), color=WHITE, lw=1.1, ls=(0, (5, 6)), zorder=5)
        xl, yl = pol(R / 2, -66)
        ax.text(xl - 4, yl + 4, "1.0", color=WHITE, fontsize=11, ha="right", va="center", weight="bold")
        ax.plot([0, 0], [16, R - 12], color=WHITE, lw=1.1, zorder=5)
        ax.plot([-6, 6], [R / 2, R / 2], color=WHITE, lw=1.4, zorder=5)
        ax.add_patch(Polygon([(0, 14), (-9, -8), (9, -8)], closed=True, fc="none", ec=WHITE, lw=2.2, zorder=8))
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
        T = self.nd_top - R * 0.07
        self.nd_tl = []
        for i, lab in enumerate(("PWR", "VEL", "SW")):
            ax.text(L, T - i * 17, lab, color=WHITE, fontsize=10, va="center")
            self.nd_tl.append(ax.text(L + 34, T - i * 17, "", color=WHITE, fontsize=13, va="center",
                                      weight="bold", family=MONO))
        Rr = R * 0.94
        self.cell_name = ax.text(Rr, T, "", color=MAGENTA, fontsize=14, ha="right", va="center",
                                 weight="bold")
        self.cell_dist = ax.text(Rr, T - 17, "", color=WHITE, fontsize=13, ha="right", va="center",
                                 weight="bold", family=MONO)
        self.cell_brg = ax.text(Rr, T - 34, "", color=WHITE, fontsize=11, ha="right", va="center",
                                family=MONO)
        self.wxr_txt = ax.text(L, -R * 0.12, "WXR+T", color=CYAN, fontsize=14, va="center", weight="bold")
        self.tilt_txt = ax.text(L, -R * 0.21, "", color=CYAN, fontsize=13, va="center", weight="bold",
                                family=MONO)
        ax.text(L, -R * 0.30, "GAIN CAL   STAB", color=CYAN, fontsize=10, va="center")
        self.link_txt = ax.text(Rr, -R * 0.12, "", color=GREEN, fontsize=11, ha="right", va="center",
                                weight="bold")
        self.az_txt = ax.text(Rr, -R * 0.21, "", color=WHITE, fontsize=11, ha="right", va="center", family=MONO)
        ax.text(Rr, -R * 0.30, "RANGE 2.0 m", color=WHITE, fontsize=10, ha="right", va="center")
        self.nd_alert = ax.text(0, -R * 0.24, "", color="#ff2020", fontsize=19, ha="center", va="center",
                                weight="bold", zorder=12)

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
        for key in ("roll", "pitch", "el"):
            sh[key] += k * (st[key] - sh[key])
        sh["v"] += k * (st["v"] - sh["v"])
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

        p_txt = f"{st['p']:+5.1f}dB" if st["p"] > -100 else "FAIL"
        self.nd_tl[0].set_text(p_txt)
        self.nd_tl[0].set_color(AMBER if st["p"] <= -100 else WHITE)
        self.nd_tl[1].set_text(f"{st['v']:4.2f}")
        self.nd_tl[2].set_text(f"{st['w']:4.2f}")
        self.tilt_txt.set_text(f"{st['el']:+5.1f}°")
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
            self.cell_name.set_color(MAGENTA if b["col"] in (C_MAG, C_RED) else WHITE)
            self.cell_dist.set_text(f"{b['rng'] / 100:4.2f} m")
            side = "L" if caz < 0 else ("R" if caz > 0 else "")
            self.cell_brg.set_text(f"BRG {abs(caz):02d}{side}")
        else:
            self.cell_name.set_text("NO WX")
            self.cell_name.set_color(GREY)
            self.cell_dist.set_text("")
            self.cell_brg.set_text("")

        active = self.alert and now < self.alert[3]
        blink = int(now * 3) % 2 == 0
        ws_on = bool(active and self.alert[0] == "windshear")
        if active:
            kind, waz, wr, _ = self.alert
            if kind == "windshear":
                self.nd_alert.set_text("WINDSHEAR")
                self.nd_alert.set_color("#ff2020")
            else:
                self.nd_alert.set_text("WEATHER AHEAD")
                self.nd_alert.set_color(AMBER)
            self.nd_alert.set_visible(blink or kind == "windshear")
        else:
            self.nd_alert.set_visible(False)
        for i, s in enumerate(self.ws_stripes):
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
        tr = Affine2D().translate(0, -pitch * self.PSC).rotate_deg_around(0, cy, roll) + self.pax.transData
        for art in self.att_parts:
            art.set_transform(tr)
        rot = Affine2D().translate(0, -pitch * self.PSC).rotate_deg_around(0, cy, roll)
        for t, tx, ty in self.ladder_txt:
            px, py = rot.transform((tx, ty))
            t.set_position((px, py))
            t.set_rotation(roll)
            lim = self.adi_hw - 0.06
            t.set_visible(abs(px) < lim and -lim < py - cy < 0.45)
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
                t.set_visible(abs(yy) < tape["hh"] - 0.06 and abs(yy) > 0.08)
        if st["rng"] <= 0:
            self.rtape["val"].set_text("---")

        e = max(-60.0, min(60.0, sh["el"]))
        by = cy - self.adi_hw - 0.17
        xx = e / 60 * 0.56
        self.el_ptr.set_xy([(xx, by + 0.1), (xx - 0.035, by + 0.16), (xx + 0.035, by + 0.16)])
        self.el_txt.set_text(f"ANT TILT {st['el']:+5.1f}°")
        self.att_txt.set_text(f"ROLL {st['roll']:+5.1f}°   PITCH {st['pitch']:+5.1f}°")

        self.pfd_ws.set_visible(ws_on)
        self.fma_box.set_visible(ws_on)
        self.fma_pws_sub.set_text("ALERT" if ws_on else "ARM")
        self.fma_pws_sub.set_color(AMBER if ws_on else WHITE)

        return []


def fit_to_screen(fig):
    try:
        win = fig.canvas.manager.window
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight() - 80
        dpi = max(50.0, min(sw / 16.0, sh / 9.0))
        fig.set_dpi(dpi)
        fig.set_size_inches(16, 9, forward=True)
    except Exception:
        pass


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
    fit_to_screen(disp.fig)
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
