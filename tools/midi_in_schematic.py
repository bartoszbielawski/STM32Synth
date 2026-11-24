#!/usr/bin/env python3
"""Rysuje schemat wejscia MIDI DIN-5 (optoizolator 6N138 -> PA10) do docs/midi_wejscie_schemat.svg.

    py tools\\midi_in_schematic.py

Uzywa tych samych symboli co tools/filter_calc.py (sama biblioteka standardowa).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from filter_calc import DOCS, Svg, cap_v, gnd, res_h  # noqa: E402

VALUES = dict(R1="220", R2="1k", R3="10k", C1="100n", D1="1N4148", U1="6N138")


def res_v(sv, x, y0, y1, name, val, body=None, label_side=1):
    """Rezystor pionowy od y0 do y1; body = y srodka korpusu (domyslnie srodek)."""
    ym = (y0 + y1) / 2 if body is None else body
    sv.line((x, y0), (x, ym - 20)); sv.line((x, ym + 20), (x, y1))
    sv.add(f'<rect x="{x - 8}" y="{ym - 20}" width="16" height="40" fill="#fff" stroke="#111" stroke-width="2"/>')
    a = "start" if label_side > 0 else "end"
    sv.text(x + 16 * label_side, ym - 3, name, 13, a, "600")
    sv.text(x + 16 * label_side, ym + 14, val, 13, a)


def diode_v(sv, x, y_top, y_bot, up=True):
    """Dioda pionowa; up=True: katoda u gory (przewodzi w gore)."""
    ym = (y_top + y_bot) / 2
    a, b = (ym + 15, ym - 15) if up else (ym - 15, ym + 15)     # podstawa trojkata, wierzcholek
    sv.line((x, y_top), (x, min(a, b))); sv.line((x, max(a, b)), (x, y_bot))
    sv.add(f'<polygon points="{x - 13},{a} {x + 13},{a} {x},{b}" fill="#fff" stroke="#111" stroke-width="2"/>')
    sv.line((x - 13, b), (x + 13, b), w=3)
    return ym


def terminal(sv, x, y):
    sv.add(f'<circle cx="{x}" cy="{y}" r="6" fill="#fff" stroke="#111" stroke-width="2"/>')


def schematic(path):
    v = VALUES
    sv = Svg(900, 530)
    sv.text(24, 36, "Wejście MIDI DIN-5 — optoizolator 6N138 → PA10 (USART1 RX, 31 250 b/s)", 17, "start", "700")
    sv.text(24, 58, "Pętla prądowa ~5 mA z nadajnika zapala diodę w U1; płytka jest galwanicznie odcięta od drugiego "
                    "urządzenia.", 13, "start", fill="#555")
    Y4, Y2, Y5 = 170, 230, 290                       # piny DIN 4, 2, 5
    BX0, BX1, BY0, BY1 = 400, 560, 120, 340          # obudowa U1
    P8, P7, P6, P5 = 150, 200, 250, 310              # piny U1 po prawej

    # gniazdo DIN
    sv.add(f'<rect x="40" y="130" width="90" height="200" fill="#fff" stroke="#111" stroke-width="2"/>')
    sv.text(85, 118, "J1", 13, weight="600")
    sv.text(85, 350, "DIN-5 (gniazdo)", 12)
    sv.text(85, 366, "MIDI IN", 12, fill="#555")
    for y, n in ((Y4, "4"), (Y2, "2"), (Y5, "5")):
        sv.text(118, y + 5, n, 13, "end", "600")
    sv.line((130, Y2), (150, Y2))
    sv.line((144, Y2 - 6), (156, Y2 + 6)); sv.line((144, Y2 + 6), (156, Y2 - 6))
    sv.text(164, Y2 + 5, "ekran, niepodłączony", 11, "start", fill="#555")

    # R1, D1, petla do diody U1
    sv.line((130, Y4), (150, Y4))
    res_h(sv, 150, Y4, "R1", v["R1"])
    sv.line((220, Y4), (BX0, Y4))
    sv.line((130, Y5), (BX0, Y5))
    xd = 330
    sv.dot(xd, Y4); sv.dot(xd, Y5)
    ym = diode_v(sv, xd, Y4, Y5, up=True)
    sv.text(xd - 20, ym + 22, "D1", 13, "end", "600")
    sv.text(xd - 20, ym + 38, v["D1"], 13, "end")

    # U1
    sv.add(f'<rect x="{BX0}" y="{BY0}" width="{BX1 - BX0}" height="{BY1 - BY0}" fill="#fff" stroke="#111" stroke-width="2"/>')
    sv.text((BX0 + BX1) / 2, BY0 - 10, f"U1  {v['U1']}", 14, weight="700")
    xl = 440
    sv.line((BX0, Y4), (xl, Y4)); sv.line((BX0, Y5), (xl, Y5))
    diode_v(sv, xl, Y4, Y5, up=False)                 # LED: anoda (pin 2) u gory
    for dy in (-10, 10):                              # swiatlo
        y = (Y4 + Y5) / 2 + dy
        sv.line((462, y), (488, y), w=1.5)
        sv.add(f'<polygon points="{488},{y - 4} {496},{y} {488},{y + 4}" fill="#111"/>')
    for y, n in ((Y4, "2"), (Y5, "3")):
        sv.text(BX0 - 8, y - 6, n, 12, "end")
    sv.text(BX0 + 6, Y4 + 18, "A", 11, "start", fill="#555")
    sv.text(BX0 + 6, Y5 - 8, "K", 11, "start", fill="#555")
    for y, n, name in ((P8, "8", "VCC"), (P7, "7", "VB"), (P6, "6", "VO"), (P5, "5", "GND")):
        sv.text(BX1 - 8, y + 4, name, 11, "end", fill="#555")
        sv.text(BX1 + 8, y - 6, n, 12, "start")

    # zasilanie 5 V i C1
    xv = 610
    yv = 96
    sv.line((BX1, P8), (xv, P8), (xv, yv), (680, yv))
    sv.dot(xv, yv)
    sv.line((xv, yv), (xv, yv - 10)); sv.line((xv - 10, yv - 10), (xv + 10, yv - 10), w=3)
    sv.text(xv, yv - 18, "+5 V", 13, weight="700")
    cap_v(sv, 680, yv, 136, "C1", v["C1"], 1); gnd(sv, 680, 136)

    # wyjscie, R2 do 3,3 V, R3 i masa
    xr3 = 600
    sv.line((BX1, P7), (xr3, P7))
    res_v(sv, xr3, P7, P5, "R3", v["R3"], body=282)
    sv.line((BX1, P5), (xr3, P5)); sv.dot(xr3, P5)
    sv.line((xr3, P5), (xr3, 380)); gnd(sv, xr3, 380)
    # VO przechodzi nad przewodem R3 (mostek)
    sv.line((BX1, P6), (xr3 - 9, P6))
    sv.add(f'<path d="M {xr3 - 9},{P6} A 9 9 0 0 1 {xr3 + 9},{P6}" fill="none" stroke="#111" stroke-width="2"/>')
    xn = 760
    sv.line((xr3 + 9, P6), (840, P6)); sv.dot(xn, P6)
    res_v(sv, xn, 150, P6, "R2", v["R2"], label_side=-1)
    sv.line((xn - 10, 150), (xn + 10, 150), w=3)
    sv.text(xn, 140, "+3,3 V", 13, weight="700")
    terminal(sv, 846, P6)
    sv.text(846, P6 - 14, "PA10", 15, weight="700")
    sv.text(846, P6 + 24, "USART1 RX", 11, fill="#555")

    yz = 425
    for i, (t, c) in enumerate((
            ("U1 zasilaj z 5 V (pin 5V Blue Pilla, 6N138 działa od 4,5 V); C1 tuż przy pinie 8.", "#111"),
            ("VO ma otwarty kolektor, więc R2 do 3,3 V daje poziomy bezpieczne dla PA10.", "#111"),
            ("D1 chroni diodę LED U1 przy odwrotnej polaryzacji. R3 przyspiesza zbocza (można pominąć).", "#111"),
            ("Pin 2 gniazda MIDI IN zostaje wolny: ekran łączy się tylko po stronie nadajnika.", "#111"),
            ("Zamiennik U1: H11L1 (od 3 V, inne wyprowadzenia). Firmware: src/midi_din.c. "
             "Schemat: tools/midi_in_schematic.py.", "#555"))):
        sv.text(24, yz + 19 * i, t, 12, "start", fill=c)
    sv.save(path, "Wejście MIDI DIN STM32 Chiptune")


if __name__ == "__main__":
    out = DOCS / "midi_wejscie_schemat.svg"
    schematic(out)
    print(f"Zapisano {out}")
