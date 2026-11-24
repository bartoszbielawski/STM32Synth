#!/usr/bin/env python3
"""Filtr wyjsciowy PWM (PA8): obliczenia, schemat i charakterystyka do docs/.

    python tools/filter_calc.py          # tabela + docs/filtr_schemat.svg, filtr_pasywny_schemat.svg, filtr_charakterystyka.svg

Probkowanie 48 kHz, nosna PWM 96 kHz (src/audio_out.h). Liczone sa dwa uklady:

  * aktywny (opcjonalny): RC wstepne + dwa stopnie Sallen-Key o wzmocnieniu 1,
    razem Butterworth 4. rzedu, -3 dB ok. 20 kHz; podwojny wzmacniacz rail-to-rail,
  * pasywny (podstawowy, w README pierwszy): 1 kOhm/10 nF + 10 kOhm/1 nF.

Model: idealne wzmacniacze (wtorniki), zrodlo = pin GPIO ~25 Ohm, na wyjsciu
10 uF w szereg i obciazenie 10 kOhm (wejscie wzmacniacza / karty dzwiekowej).
Tylko biblioteka standardowa Pythona.
"""

import cmath
import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"

FS = 48000.0                 # czestotliwosc probkowania
FC = 96000.0                 # nosna PWM
R_PIN = 25.0                 # rezystancja wyjsciowa pinu (push-pull, 3.3 V)
C_OUT = 10e-6                # kondensator sprzegajacy na wyjsciu
R_LOAD = 10e3                # obciazenie

# --- uklad aktywny: wartosci (E24 / E12) ---
ACTIVE = dict(
    Rp=4.7e3, Cp=220e-12,                 # RC wstepne: ~154 kHz, odcina strome zbocza PWM
    Ra=5.6e3, Rb=11e3, C1=820e-12, C2=680e-12,    # stopien 1 (Q ~0.54 z RC wstepnym)
    R3=9.1e3, R4=9.1e3, C3=2.2e-9, C4=330e-12,    # stopien 2 (Q ~1.29)
)
# --- uklad pasywny (podstawowy) ---
PASSIVE = dict(R1=1e3, C1=10e-9, R2=10e3, C2=1e-9)


# ---------------------------------------------------------------------------
# Transmitancje
def _det3(m):
    return (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
            - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
            + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))


def _coupling(s, rout, rl):
    return rl / (rl + rout + 1 / (s * C_OUT))


def h_active(f, p=ACTIVE, rl=R_LOAD):
    s = 2j * math.pi * f
    # stopien 1: wezly A (Cp), B (srodek SK), P (wejscie +); wyjscie = P (wtornik)
    gp, ga, gb = 1 / (R_PIN + p["Rp"]), 1 / p["Ra"], 1 / p["Rb"]
    m = [[gp + s * p["Cp"] + ga, -ga, 0],
         [-ga, ga + gb + s * p["C1"], -gb - s * p["C1"]],
         [0, -gb, gb + s * p["C2"]]]
    d = _det3(m)
    mk = [row[:] for row in m]
    for i, v in enumerate((gp, 0, 0)):
        mk[i][2] = v
    h1 = _det3(mk) / d
    # stopien 2: klasyczny Sallen-Key o wzmocnieniu 1 (zrodlo = wyjscie wzmacniacza)
    h2 = 1 / (s * s * p["R3"] * p["R4"] * p["C3"] * p["C4"] + s * p["C4"] * (p["R3"] + p["R4"]) + 1)
    return h1 * h2 * _coupling(s, 50.0, rl)


def h_passive(f, p=PASSIVE, rl=R_LOAD):
    s = 2j * math.pi * f
    zl = 1 / (s * C_OUT) + rl
    z2 = 1 / (s * p["C2"])
    z_tail = z2 * zl / (z2 + zl)                     # C2 || (Cout + RL)
    z_b = p["R2"] + z_tail
    z1 = 1 / (s * p["C1"])
    z_mid = z1 * z_b / (z1 + z_b)                    # C1 || (R2 + ...)
    v1 = z_mid / (R_PIN + p["R1"] + z_mid)
    v2 = v1 * z_tail / z_b
    return v2 * rl / zl


def db(x):
    return 20 * math.log10(abs(x))


def zoh(f):
    x = math.pi * f / FS
    return 1.0 if x == 0 else math.sin(x) / x


def f_3db(h):
    ref = abs(h(1000.0))
    lo, hi = 1e3, 2e5
    for _ in range(60):
        m = math.sqrt(lo * hi)
        lo, hi = (m, hi) if abs(h(m)) / ref > 2 ** -0.5 else (lo, m)
    return lo


def metrics(h):
    ref = h(1000.0)
    g = lambda f: db(h(f) / ref)
    peak = max(g(100 * 1.01 ** k) for k in range(700))
    return dict(loss_1k=db(ref), f3=f_3db(h), peak=peak,
                g10k=g(10e3), g15k=g(15e3), g18k=g(18e3), g20k=g(20e3),
                # obraz tonu f (ZOH) pojawia sie przy FS - f; wzgledem samego tonu
                img15=g(FS - 15e3) + db(zoh(FS - 15e3) / zoh(15e3)),
                img10=g(FS - 10e3) + db(zoh(FS - 10e3) / zoh(10e3)),
                carrier=g(FC), carrier2=g(2 * FC))


def monte_carlo(n=2000, tol_r=0.01, tol_c=0.05, seed=1):
    rnd = random.Random(seed)
    f3s, peaks, cars = [], [], []
    for _ in range(n):
        p = {k: v * (1 + rnd.uniform(-1, 1) * (tol_r if k.startswith("R") else tol_c))
             for k, v in ACTIVE.items()}
        h = lambda f: h_active(f, p)
        m = metrics(h)
        f3s.append(m["f3"]); peaks.append(m["peak"]); cars.append(m["carrier"])
    return (min(f3s), max(f3s)), max(peaks), max(cars)


# ---------------------------------------------------------------------------
# Formatowanie wartosci
def fmt_r(v):
    if v >= 1e3:
        s = f"{v / 1e3:g}"
        return s.replace(".", "k") if "." in s else s + "k"
    return f"{v:g}"


def fmt_c(v):
    if v >= 1e-6:
        return f"{v * 1e6:g}µ"
    if v >= 1e-9:
        s = f"{v * 1e9:g}"
        return s.replace(".", "n") if "." in s else s + "n"
    return f"{v * 1e12:g}p"


# ---------------------------------------------------------------------------
# SVG: schemat
class Svg:
    def __init__(self, w, h):
        self.w, self.h, self.el = w, h, []

    def add(self, s):
        self.el.append(s)

    def line(self, *pts, w=2):
        d = " ".join(f"{x},{y}" for x, y in pts)
        self.add(f'<polyline points="{d}" fill="none" stroke="#111" stroke-width="{w}" stroke-linejoin="round"/>')

    def text(self, x, y, s, size=14, anchor="middle", weight="normal", fill="#111", style=""):
        s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.add(f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" font-weight="{weight}" '
                 f'fill="{fill}" {style}>{s}</text>')

    def dot(self, x, y):
        self.add(f'<circle cx="{x}" cy="{y}" r="4" fill="#111"/>')

    def save(self, path, title):
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" '
                f'height="{self.h}" font-family="Segoe UI, Helvetica, Arial, sans-serif">\n<title>{title}</title>\n'
                f'<rect width="100%" height="100%" fill="#fff"/>\n')
        path.write_text(head + "\n".join(self.el) + "\n</svg>\n", encoding="utf-8")


def res_h(sv, x0, y, name, val, length=70):
    """Rezystor poziomy (symbol IEC) od x0 do x0+length."""
    bx, bw = x0 + (length - 40) / 2, 40
    sv.line((x0, y), (bx, y)); sv.line((bx + bw, y), (x0 + length, y))
    sv.add(f'<rect x="{bx}" y="{y - 8}" width="{bw}" height="16" fill="#fff" stroke="#111" stroke-width="2"/>')
    sv.text(x0 + length / 2, y - 14, name, 13, weight="600")
    sv.text(x0 + length / 2, y + 26, val, 13)


def cap_v(sv, x, y0, y1, name, val, label_side=1):
    """Kondensator pionowy miedzy y0 (gora) a y1 (dol)."""
    ym = (y0 + y1) / 2
    sv.line((x, y0), (x, ym - 5)); sv.line((x, ym + 5), (x, y1))
    sv.line((x - 14, ym - 5), (x + 14, ym - 5), w=3); sv.line((x - 14, ym + 5), (x + 14, ym + 5), w=3)
    a = "start" if label_side > 0 else "end"
    sv.text(x + 20 * label_side, ym - 3, name, 13, a, "600")
    sv.text(x + 20 * label_side, ym + 14, val, 13, a)


def cap_h(sv, x0, x1, y, name, val):
    xm = (x0 + x1) / 2
    sv.line((x0, y), (xm - 5, y)); sv.line((xm + 5, y), (x1, y))
    sv.line((xm - 5, y - 14), (xm - 5, y + 14), w=3); sv.line((xm + 5, y - 14), (xm + 5, y + 14), w=3)
    sv.text(xm, y - 20, name, 13, weight="600")
    sv.text(xm, y + 32, val, 13)


def gnd(sv, x, y):
    sv.line((x, y), (x, y + 8))
    sv.line((x - 12, y + 8), (x + 12, y + 8)); sv.line((x - 7, y + 13), (x + 7, y + 13)); sv.line((x - 2, y + 18), (x + 2, y + 18))


def opamp(sv, x, y, name):
    """Wzmacniacz: wejscie + na (x, y-20), - na (x, y+20), wyjscie na (x+80, y)."""
    sv.add(f'<polygon points="{x},{y - 40} {x},{y + 40} {x + 80},{y}" fill="#fff" stroke="#111" stroke-width="2"/>')
    sv.text(x + 10, y - 14, "+", 16, "start", "600"); sv.text(x + 10, y + 26, "−", 18, "start", "600")
    sv.text(x + 28, y + 5, name, 12, "start", "600")


def schematic(path):
    p = ACTIVE
    sv = Svg(1160, 500)
    Y, G = 220, 360                        # linia sygnalu (wejscie +), punkty masy
    sv.text(24, 36, "Filtr wyjściowy PWM — Butterworth 4. rzędu, −3 dB ≈ 20 kHz (fs = 48 kHz, nośna 96 kHz)",
            17, "start", "700")
    # wejscie i RC wstepne
    sv.text(28, Y + 5, "PA8", 15, "start", "700")
    sv.text(28, Y + 24, "PWM 96 kHz", 11, "start", fill="#555")
    sv.line((66, Y), (80, Y))
    res_h(sv, 80, Y, "R1", fmt_r(p["Rp"]))
    xa = 170
    sv.line((150, Y), (190, Y)); sv.dot(xa, Y)
    cap_v(sv, xa, Y, G, "C1", fmt_c(p["Cp"]), -1); gnd(sv, xa, G)

    def stage(x0, y, ra, rb, c_fb, c_gnd, names, amp):
        """Sallen-Key o wzmocnieniu 1 od x0; zwraca (x, y) wyjscia."""
        res_h(sv, x0, y, names[0], fmt_r(ra))
        xb = x0 + 90
        sv.line((x0 + 70, y), (x0 + 110, y)); sv.dot(xb, y)
        res_h(sv, x0 + 110, y, names[1], fmt_r(rb))
        xp = x0 + 200
        sv.line((x0 + 180, y), (x0 + 250, y)); sv.dot(xp, y)
        cap_v(sv, xp, y, G, names[3], fmt_c(c_gnd), -1); gnd(sv, xp, G)
        ox = x0 + 250
        opamp(sv, ox, y + 20, amp)
        xo, yo = ox + 80, y + 20
        xn = xo + 30
        sv.line((xo, yo), (xn, yo)); sv.dot(xn, yo)
        # wtornik: wyjscie -> wejscie minus
        sv.line((xn, yo), (xn, y + 100), (ox - 20, y + 100), (ox - 20, y + 40), (ox, y + 40))
        # kondensator sprzezenia Sallen-Key: wezel srodkowy -> wyjscie
        ytop = y - 105
        sv.line((xb, y), (xb, ytop), (x0 + 195, ytop))
        cap_h(sv, x0 + 195, x0 + 245, ytop, names[2], fmt_c(c_fb))
        sv.line((x0 + 245, ytop), (xn, ytop), (xn, yo))
        return xn, yo

    x1, y1 = stage(190, Y, p["Ra"], p["Rb"], p["C1"], p["C2"], ("R2", "R3", "C2", "C3"), "U1A")
    x2, y2 = stage(x1, y1, p["R3"], p["R4"], p["C3"], p["C4"], ("R4", "R5", "C4", "C5"), "U1B")
    # wyjscie
    cap_h(sv, x2, x2 + 80, y2, "C6", "10µ")
    xt = x2 + 116
    sv.line((x2 + 80, y2), (xt - 6, y2))
    sv.add(f'<circle cx="{xt}" cy="{y2}" r="6" fill="#fff" stroke="#111" stroke-width="2"/>')
    sv.text(xt + 14, y2 - 6, "OUT", 15, "start", "700")
    sv.text(xt + 14, y2 + 12, "linia / PAM8403", 11, "start", fill="#555")
    yg = y2 + 70
    sv.add(f'<circle cx="{xt}" cy="{yg}" r="6" fill="#fff" stroke="#111" stroke-width="2"/>')
    sv.text(xt + 14, yg + 5, "GND", 15, "start", "700")
    sv.line((xt, yg + 6), (xt, G)); gnd(sv, xt, G)
    # zasilanie i uwagi
    yz = 420
    sv.text(24, yz, "Zasilanie U1: V+ = 5 V z pinu 5V Blue Pilla, V− = GND; tuż przy U1 100 nF ceramiczny + 10 µF.",
            13, "start")
    sv.text(24, yz + 20, "U1 = TLV9062 / MCP6022 / OPA2350 (podwójny, rail-to-rail we/wy, GBW ≥ 10 MHz). "
                         "C1–C5: C0G/NP0 5 %, rezystory 1 %.", 13, "start")
    sv.text(24, yz + 40, "Składowa stała 1,65 V przechodzi przez filtr (wzmocnienie 1) i odcina ją dopiero C6. "
                         "Wartości: tools/filter_calc.py.", 13, "start", fill="#555")
    sv.save(path, "Filtr wyjściowy PWM STM32 Chiptune")


def schematic_passive(path):
    p = PASSIVE
    sv = Svg(760, 400)
    Y, G = 170, 290
    sv.text(24, 36, "Filtr wyjściowy PWM — pasywny RC 2. rzędu (wersja minimalna)", 17, "start", "700")
    m = metrics(h_passive)
    sv.text(24, 58, (f"Przy obciążeniu 10 kΩ: −3 dB ≈ {m['f3'] / 1e3:.1f} kHz, strata {-m['loss_1k']:.1f} dB, "
                     f"nośna 96 kHz −{-m['carrier']:.0f} dB").replace(".", ","), 13, "start", fill="#555")
    sv.text(28, Y + 5, "PA8", 15, "start", "700")
    sv.text(28, Y + 24, "PWM 96 kHz", 11, "start", fill="#555")
    sv.line((66, Y), (90, Y))
    res_h(sv, 90, Y, "R1", fmt_r(p["R1"]))
    xa = 200
    sv.line((160, Y), (250, Y)); sv.dot(xa, Y)
    cap_v(sv, xa, Y, G, "C1", fmt_c(p["C1"]), 1); gnd(sv, xa, G)
    res_h(sv, 250, Y, "R2", fmt_r(p["R2"]))
    xb = 360
    sv.line((320, Y), (420, Y)); sv.dot(xb, Y)
    cap_v(sv, xb, Y, G, "C2", fmt_c(p["C2"]), 1); gnd(sv, xb, G)
    cap_h(sv, 420, 500, Y, "C3", fmt_c(C_OUT))
    xt = 536
    sv.line((500, Y), (xt - 6, Y))
    sv.add(f'<circle cx="{xt}" cy="{Y}" r="6" fill="#fff" stroke="#111" stroke-width="2"/>')
    sv.text(xt + 14, Y - 6, "OUT", 15, "start", "700")
    sv.text(xt + 14, Y + 12, "linia / PAM8403 (L i R razem)", 11, "start", fill="#555")
    yg = Y + 70
    sv.add(f'<circle cx="{xt}" cy="{yg}" r="6" fill="#fff" stroke="#111" stroke-width="2"/>')
    sv.text(xt + 14, yg + 5, "GND", 15, "start", "700")
    sv.line((xt, yg + 6), (xt, G)); gnd(sv, xt, G)
    yz = 345
    sv.text(24, yz, "C3 usuwa składową stałą 1,65 V. Wyjście ma impedancję ~11 kΩ: podłącz je do wejścia",
            13, "start")
    sv.text(24, yz + 20, "o dużej impedancji (wzmacniacz, aktywny głośnik, wejście liniowe). Wartości: tools/filter_calc.py.",
            13, "start", fill="#555")
    sv.save(path, "Filtr wyjściowy PWM STM32 Chiptune (pasywny)")


# ---------------------------------------------------------------------------
# SVG: charakterystyka
def response_plot(path):
    W, H = 900, 520
    x0, x1, y0, y1 = 80, 860, 60, 450
    f_lo, f_hi, db_lo, db_hi = 100.0, 500e3, -90.0, 5.0
    X = lambda f: x0 + (math.log10(f) - math.log10(f_lo)) / (math.log10(f_hi) - math.log10(f_lo)) * (x1 - x0)
    Y = lambda d: y0 + (db_hi - max(min(d, db_hi), db_lo)) / (db_hi - db_lo) * (y1 - y0)
    sv = Svg(W, H)
    sv.text(x0, 34, "Charakterystyka filtra wyjściowego (obciążenie 10 kΩ, względem 1 kHz)", 17, "start", "700")
    # pasmo obrazow 24-48 kHz
    sv.add(f'<rect x="{X(24e3):.1f}" y="{y0}" width="{X(48e3) - X(24e3):.1f}" height="{y1 - y0}" fill="#f3e9d2"/>')
    sv.text((X(24e3) + X(48e3)) / 2, y0 + 16, "obrazy", 11, fill="#8a6d2b")
    # siatka
    for d in range(-90, 6, 10):
        sv.add(f'<line x1="{x0}" y1="{Y(d):.1f}" x2="{x1}" y2="{Y(d):.1f}" stroke="#ddd" stroke-width="1"/>')
        sv.text(x0 - 8, Y(d) + 4, f"{d}", 11, "end", fill="#555")
    for dec in (100, 1e3, 1e4, 1e5):
        for k in range(1, 10):
            f = dec * k
            if f_lo <= f <= f_hi:
                sv.add(f'<line x1="{X(f):.1f}" y1="{y0}" x2="{X(f):.1f}" y2="{y1}" stroke="{"#bbb" if k == 1 else "#eee"}" stroke-width="1"/>')
    for f, lab in ((100, "100 Hz"), (1e3, "1 kHz"), (1e4, "10 kHz"), (1e5, "100 kHz")):
        sv.text(X(f), y1 + 18, lab, 11, fill="#555")
    sv.text(20, (y0 + y1) / 2, "dB", 12, "middle", fill="#555", style=f'transform="rotate(-90 20 {(y0 + y1) / 2})"')
    # znaczniki
    for f, lab, side in ((20e3, "20 kHz", -1), (FS / 2, "Nyquist 24 kHz", 1), (FC, "nośna 96 kHz", 1)):
        sv.add(f'<line x1="{X(f):.1f}" y1="{y0}" x2="{X(f):.1f}" y2="{y1}" stroke="#888" stroke-width="1" stroke-dasharray="4 4"/>')
        sv.text(X(f) + 4 * side, y1 - 8, lab, 11, "start" if side > 0 else "end", fill="#555")
    sv.add(f'<rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" fill="none" stroke="#999" stroke-width="1"/>')
    # krzywe
    fs = [f_lo * (f_hi / f_lo) ** (k / 400) for k in range(401)]
    for h, color, lab in ((h_passive, "#b54a3c", "pasywny RC (podstawowy)"), (h_active, "#1f5fae", "aktywny Butterworth 4. rzędu")):
        ref = h(1000.0)
        pts, prev = [], None
        for f in fs:
            d = db(h(f) / ref)
            if d < db_lo:                     # urwij na dolnej krawedzi zamiast rysowac plaska linie
                if prev is not None:
                    fa, da = prev
                    fx = fa * (f / fa) ** ((da - db_lo) / (da - d))
                    pts.append(f"{X(fx):.1f},{Y(db_lo):.1f}")
                break
            pts.append(f"{X(f):.1f},{Y(d):.1f}")
            prev = (f, d)
        sv.add(f'<polyline points="{" ".join(pts)}" fill="none" stroke="{color}" stroke-width="2.5"/>')
    for i, (color, lab) in enumerate((("#1f5fae", "aktywny Butterworth 4. rzędu (opcjonalny)"),
                                       ("#b54a3c", "pasywny RC 1k/10n + 10k/1n (podstawowy)"))):
        yy = y0 + 40 + i * 20
        sv.add(f'<line x1="{x0 + 16}" y1="{yy}" x2="{x0 + 46}" y2="{yy}" stroke="{color}" stroke-width="3"/>')
        sv.text(x0 + 54, yy + 4, lab, 12, "start")
    sv.save(path, "Charakterystyka filtra wyjściowego")


# ---------------------------------------------------------------------------
def main():
    rows = (("pasywny 1k/10n+10k/1n", h_passive), ("aktywny (opcjonalny)", h_active))
    print(f"fs = {FS:.0f} Hz, nosna {FC / 1e3:.0f} kHz, obciazenie {R_LOAD / 1e3:g} kOhm przez {C_OUT * 1e6:g} uF\n")
    print(f"{'uklad':24s} {'1 kHz':>7s} {'-3 dB':>8s} {'max':>6s} {'10k':>6s} {'15k':>6s} {'18k':>6s} {'20k':>6s}"
          f" {'obr.15k':>8s} {'obr.10k':>8s} {'96k':>7s} {'192k':>7s}")
    for name, h in rows:
        m = metrics(h)
        print(f"{name:24s} {m['loss_1k']:6.2f}  {m['f3'] / 1e3:6.1f}k {m['peak']:+6.2f} {m['g10k']:6.1f} {m['g15k']:6.1f}"
              f" {m['g18k']:6.1f} {m['g20k']:6.1f} {m['img15']:8.1f} {m['img10']:8.1f} {m['carrier']:7.1f} {m['carrier2']:7.1f}")
    (lo, hi), pk, car = monte_carlo()
    print(f"\nTolerancje (R 1 %, C 5 %, 2000 losowan): -3 dB {lo / 1e3:.1f}..{hi / 1e3:.1f} kHz, "
          f"najwiekszy przerost {pk:+.2f} dB, nosna najslabiej {car:.1f} dB")
    print("obr.Nk = obraz tonu N kHz przy 48-N kHz wzgledem tonu (filtr + ZOH)")
    DOCS.mkdir(exist_ok=True)
    schematic(DOCS / "filtr_schemat.svg")
    schematic_passive(DOCS / "filtr_pasywny_schemat.svg")
    response_plot(DOCS / "filtr_charakterystyka.svg")
    print(f"\nZapisano w {DOCS}: filtr_schemat.svg, filtr_pasywny_schemat.svg, filtr_charakterystyka.svg")


if __name__ == "__main__":
    main()
