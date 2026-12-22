#!/usr/bin/env python3
"""Demka z muzyki klasycznej, renderowane na plytce (przez SWD) do demos/*.wav.

    python tools/demos.py                 # wszystkie
    python tools/demos.py grieg elise     # wybrane
    python tools/demos.py --list

Aranzacje wlasne, chiptune'owe; kompozycje sa w domenie publicznej.
"""

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture as cap  # noqa: E402

DRUM = 9
KICK, SNARE, HAT, OHAT, CRASH = 36, 38, 42, 46, 49
TOMS = (50, 48, 45, 41)


class Song:
    """Zdarzenia MIDI w jednostkach 'b' (miara), czas liczony funkcja t(b)."""

    def __init__(self, tempo=None, tfn=None):
        self.t = tfn or (lambda b: b * 60.0 / tempo)
        self.ev = []

    def raw(self, b, s, d1, d2=0):
        self.ev.append((self.t(b), s, d1, d2))

    def cc(self, ch, b, c, v):
        self.raw(b, 0xB0 | ch, c, v)

    def prog(self, ch, b, p):
        self.raw(b, 0xC0 | ch, p)

    def n(self, ch, b, note, dur, vel=100, gate=0.92):
        t0, t1 = self.t(b), self.t(b + dur * gate)
        self.ev.append((t0, 0x90 | ch, note, vel))
        self.ev.append((max(t1, t0 + 0.012), 0x80 | ch, note, 0))

    def drum(self, b, note, vel=100):
        self.n(DRUM, b, note, 0.1, vel)


# ---------------------------------------------------------------------------
def grieg():
    """Grieg - W grocie Krola Gor: 4 przejscia tematu, przyspieszanie 90 -> 220 BPM."""
    b0, b1, total = 90.0, 220.0, 128.0
    k = (b1 - b0) / total

    def tfn(b):
        if b <= total:
            return 60.0 / k * math.log((b0 + k * b) / b0)
        return tfn(total) + (b - total) * 60.0 / b1

    s = Song(tfn=tfn)
    LEAD, DBL, BASS = 0, 1, 2
    A = [(59, .5), (61, .5), (62, .5), (64, .5), (66, .5), (62, .5), (66, 1)]
    B = [(65, .5), (61, .5), (65, 1), (64, .5), (60, .5), (64, 1)]
    A2 = [(59, .5), (61, .5), (62, .5), (64, .5), (66, .5), (62, .5), (66, .5), (71, .5)]
    D = [(69, .5), (66, .5), (62, .5), (66, .5), (69, 2)]
    AF = [(66, .5), (68, .5), (70, .5), (71, .5), (73, .5), (70, .5), (73, 1)]
    BF = [(74, .5), (70, .5), (74, 1), (73, .5), (70, .5), (73, 1)]
    bars = [(A, 47), (B, 47), (A2, 47), (D, 47), (AF, 42), (BF, 42), (A2, 47), (D, 47)]

    s.cc(BASS, 0, 7, 112)
    s.cc(BASS, 0, 72, 15)
    s.prog(BASS, 0, 3)
    s.cc(DRUM, 0, 7, 100)
    setups = [  # (program glosu, program dubla lub None, transpozycja, glosnosc)
        (3, None, 0, 115),
        (1, None, 0, 95),
        (2, 4, 12, 90),
        (4, 1, 12, 92),
    ]
    for cyc, (p, pd, tr, vol) in enumerate(setups):
        cb = cyc * 32
        s.prog(LEAD, cb, p)
        s.cc(LEAD, cb, 7, vol)
        if pd is not None:
            s.prog(DBL, cb, pd)
            s.cc(DBL, cb, 7, 62)
        if cyc == 3:
            s.drum(cb, CRASH, 110)
            s.cc(LEAD, cb, 93, 55)          # chorus
            s.cc(LEAD, cb, 87, 30)
            s.cc(LEAD, cb, 85, 30)          # krotkie echo
            s.cc(LEAD, cb, 86, 35)
            s.cc(LEAD, cb, 91, 30)
        for bi, (bar, root) in enumerate(bars):
            bb = cb + bi * 4
            pos = bb
            for note, ln in bar:
                gate = 0.55 if ln < 1 else 0.8
                s.n(LEAD, pos, note + tr, ln, 105, gate)
                if pd is not None:
                    s.n(DBL, pos, note + tr - 12, ln, 90, gate)
                pos += ln
            for beat in range(4):
                s.n(BASS, bb + beat, root + (7 if beat % 2 else 0) - 12 * (beat == 0 and cyc >= 2),
                    1, 115, 0.35)
                if cyc >= 1 and (beat % 2 == 0 or cyc >= 2):
                    s.drum(bb + beat, KICK, 120)
                if cyc >= 2 and beat % 2:
                    s.drum(bb + beat, SNARE, 105)
                if cyc >= 2:
                    s.drum(bb + beat + .5, HAT, 75)
            if cyc == 3 and bi == 7:
                for i, tom in enumerate(TOMS):
                    s.drum(bb + 2 + i * .5, tom, 115)

    # final: dwa akcenty i dlugie h-moll
    for i, b in enumerate((128, 129, 130.5)):
        ln = .45 if i < 2 else 3
        s.n(LEAD, b, 71, ln, 115)
        s.n(DBL, b, 59, ln, 110)
        s.n(BASS, b, 35, ln, 120, 0.9)
        s.drum(b, KICK, 127)
        s.drum(b, CRASH if i == 2 else SNARE, 115)
    return s, s.t(134) + 0.5


# ---------------------------------------------------------------------------
def toccata():
    """Bach - Toccata d-moll BWV 565, poczatek: 'organy' z chorusem i echem."""
    s = Song(tempo=60)                      # b = sekundy
    O1, O2, PED = 0, 1, 2
    s.prog(O1, 0, 0)
    s.prog(O2, 0, 3)
    s.prog(PED, 0, 4)
    for ch, vol in ((O1, 88), (O2, 100), (PED, 80)):
        s.cc(ch, 0, 7, vol)
        s.cc(ch, 0, 73, 12)                 # lagodny atak
        s.cc(ch, 0, 72, 55)                 # dlugie wybrzmienie
        s.cc(ch, 0, 79, 120)
    s.cc(O1, 0, 93, 75)                     # chorus
    s.cc(O1, 0, 87, 22)
    s.cc(O1, 0, 85, 70)                     # echo ok. 230 ms = "katedra"
    s.cc(O1, 0, 86, 75)
    s.cc(O1, 0, 91, 50)

    def org(b, note, dur, vel=105):
        s.n(O1, b, note, dur, vel, 0.97)
        s.n(O2, b, note - 12, dur, vel - 15, 0.97)

    def statement(t0, o):
        org(t0, 81 + o, .09)
        org(t0 + .09, 79 + o, .09)
        org(t0 + .18, 81 + o, 1.35)
        t1 = t0 + 1.75
        for i, n in enumerate((79, 77, 76, 74)):
            org(t1 + i * .085, n + o, .085)
        org(t1 + .34, 73 + o, .95)
        org(t1 + 1.32, 74 + o, 1.7)
        return t1 + 3.3

    t = statement(0.2, 0)
    t = statement(t, -12)
    t = statement(t, -24)

    # zmniejszony septymowy rozlozony nad pedalem D, filtr sie otwiera
    s.cc(O1, t - .2, 74, 45)
    s.cc(O1, t - .2, 71, 40)
    s.cc(O1, t - .2, 16, 40)
    s.n(PED, t, 38, 7.5, 115, 0.98)
    roll = (61, 64, 67, 70, 73, 76)
    for i, n in enumerate(roll):
        s.n(O1, t + i * .16, n, 3.2 - i * .16, 100, 0.98)
    for i in range(24):
        s.cc(O1, t + i * .13, 74, 45 + i * 82 // 23)
    tr = t + 3.25
    for n in (62, 65, 69, 74, 77):
        s.n(O1, tr, n, 4.0, 108, 0.98)
    s.n(O2, tr, 50, 4.0, 100, 0.98)
    return s, tr + 6.5


# ---------------------------------------------------------------------------
def elise():
    """Beethoven - Dla Elizy, temat A dwa razy (drugi raz z echem i vibrato)."""
    def tfn(b):
        return 0.15 * b + 0.012 * max(0.0, b - 86) ** 2   # ritardando na koncu

    s = Song(tfn=tfn)                       # b = szesnastki
    RH, LH = 0, 2
    s.prog(RH, 0, 1)
    s.prog(LH, 0, 3)
    s.cc(RH, 0, 7, 100)
    s.cc(LH, 0, 7, 112)
    s.cc(RH, 0, 72, 40)
    s.cc(LH, 0, 72, 50)

    def lh(b, notes):
        for i, n in enumerate(notes):
            s.n(LH, b + i, n, 6 - i, 90, 0.95)

    Am, E = (45, 52, 57), (40, 52, 56)

    def passage(o, last):
        for i, n in enumerate((76, 75)):
            s.n(RH, o + i, n, 1, 100)
        for i, n in enumerate((76, 75, 76, 71, 74, 72)):
            s.n(RH, o + 2 + i, n, 1, 100)
        s.n(RH, o + 8, 69, 2, 105); lh(o + 8, Am)
        for i, n in enumerate((60, 64, 69)):
            s.n(RH, o + 11 + i, n, 1, 90)
        s.n(RH, o + 14, 71, 2, 105); lh(o + 14, E)
        for i, n in enumerate((64, 68, 71)):
            s.n(RH, o + 17 + i, n, 1, 90)
        s.n(RH, o + 20, 72, 2, 105); lh(o + 20, Am)
        for i, n in enumerate((64, 76, 75)):
            s.n(RH, o + 23 + i, n, 1, 95)
        for i, n in enumerate((76, 75, 76, 71, 74, 72)):
            s.n(RH, o + 26 + i, n, 1, 100)
        s.n(RH, o + 32, 69, 2, 105); lh(o + 32, Am)
        for i, n in enumerate((60, 64, 69)):
            s.n(RH, o + 35 + i, n, 1, 90)
        s.n(RH, o + 38, 71, 2, 105); lh(o + 38, E)
        for i, n in enumerate((64, 72, 71)):
            s.n(RH, o + 41 + i, n, 1, 90)
        s.n(RH, o + 44, 69, 8 if last else 4, 108)
        for i, n in enumerate(Am):
            s.n(LH, o + 44 + i, n, (10 if last else 4) - i, 90, 0.95)

    passage(0, False)
    o = 48
    s.prog(RH, o - .5, 2)
    s.cc(RH, o - .5, 1, 18)                 # vibrato
    s.cc(RH, o - .5, 85, 91)                # echo = osemka (300 ms)
    s.cc(RH, o - .5, 86, 50)
    s.cc(RH, o - .5, 91, 42)
    s.cc(RH, o - .5, 93, 45)
    passage(o, True)
    return s, s.t(o + 54) + 1.5


# ---------------------------------------------------------------------------
def canon():
    """Pachelbel - Kanon D-dur: bas, arpeggio, potem glosy wchodza kanonem."""
    s = Song(tempo=84)
    ARP, BASS, V1, V2 = 0, 2, 5, 3
    s.prog(ARP, 0, 1); s.cc(ARP, 0, 7, 70); s.cc(ARP, 0, 72, 25)
    s.prog(BASS, 0, 3); s.cc(BASS, 0, 7, 115)
    s.prog(V1, 0, 0); s.cc(V1, 0, 7, 88); s.cc(V1, 0, 1, 22); s.cc(V1, 0, 72, 45)
    s.prog(V2, 0, 2); s.cc(V2, 0, 7, 80); s.cc(V2, 0, 72, 45)
    s.cc(DRUM, 0, 7, 85)
    s.cc(V1, 0, 93, 50); s.cc(V1, 0, 87, 18)               # chorus od poczatku

    bass = (50, 45, 47, 42, 43, 38, 43, 45)
    chords = ((62, 66, 69, 74), (61, 64, 69, 73), (62, 66, 71, 74), (61, 66, 69, 73),
              (62, 67, 71, 74), (62, 66, 69, 74), (62, 67, 71, 74), (61, 64, 69, 73))
    mel1 = (78, 76, 74, 73, 71, 69, 71, 73)
    mel2 = (74, 73, 71, 69, 67, 66, 67, 64)
    mel3 = ((78, 74, 76, 78), (76, 73, 74, 76), (74, 71, 73, 74), (73, 69, 71, 73),
            (71, 67, 69, 71), (69, 66, 67, 69), (71, 67, 69, 71), (73, 69, 71, 73))
    arp_pat = (0, 1, 2, 3, 2, 1, 0, 1)

    for cyc in range(4):
        cb = cyc * 16
        if cyc == 3:
            s.cc(V1, cb, 85, 72)                           # echo cwiercnuta/3
            s.cc(V1, cb, 86, 45)
            s.cc(V1, cb, 91, 40)
            s.drum(cb, CRASH, 95)
        for i in range(8):
            b = cb + i * 2
            s.n(BASS, b, bass[i], 2, 110, 0.9)
            for j, k in enumerate(arp_pat):
                s.n(ARP, b + j * .25, chords[i][k], .25, 80, 0.7)
            if cyc == 1:
                s.n(V1, b, mel1[i], 2, 100, 0.95)
            if cyc == 2:
                s.n(V1, b, mel2[i] + 12, 2, 100, 0.95)
                s.n(V2, b, mel1[i], 2, 95, 0.95)
            if cyc == 3:
                for j, n in enumerate(mel3[i]):
                    s.n(V1, b + j * .5, n, .5, 100, 0.9)
                s.n(V2, b, mel2[i], 2, 95, 0.95)
            if cyc >= 2:
                for beat in (0, 1):
                    s.drum(b + beat, KICK if beat == 0 else SNARE, 110 if beat == 0 else 85)
                    s.drum(b + beat + .5, HAT, 60)
    end = 64
    for n in (62, 66, 69, 74):
        s.n(ARP, end, n, 4, 85)
    s.n(V1, end, 78, 4, 100)
    s.n(V2, end, 74, 4, 95)
    s.n(BASS, end, 38, 4, 115)
    s.drum(end, KICK, 115)
    s.drum(end, CRASH, 100)
    return s, s.t(end + 4) + 2.0


# ---------------------------------------------------------------------------
def bumblebee():
    """Rimski-Korsakow - Lot trzmiela: chromatyczne szesnastki na pile z vibrato."""
    s = Song(tempo=150)
    LEAD, BASS = 4, 2
    s.prog(LEAD, 0, 4); s.cc(LEAD, 0, 7, 112); s.cc(LEAD, 0, 1, 14)
    s.cc(LEAD, 0, 93, 40); s.cc(LEAD, 0, 87, 60)
    s.cc(LEAD, 0, 16, 40); s.cc(LEAD, 0, 74, 85); s.cc(LEAD, 0, 71, 30)
    s.prog(BASS, 0, 3); s.cc(BASS, 0, 7, 110)
    s.cc(DRUM, 0, 7, 85)

    L1 = (76, 75, 74, 73, 72, 77, 76, 75, 76, 75, 74, 73, 72, 73, 74, 75)
    sections = ((0, 40), (0, 40), (-7, 45), (-7, 45), (0, 40), (0, 40))
    b = 0.0
    for si, (tr, root) in enumerate(sections):
        for i, n in enumerate(L1):
            s.n(LEAD, b + i * .25, n + tr, .25, 100, 0.8)
        for beat in range(4):
            s.n(BASS, b + beat, root + (12 if beat % 2 else 0), 1, 110, 0.3)
            if si >= 1:
                s.drum(b + beat + .5, HAT, 60)
            if si >= 2 and beat % 2 == 0:
                s.drum(b + beat, KICK, 110)
            if si >= 2 and beat % 2:
                s.drum(b + beat, SNARE, 80)
        if si == 4:
            s.cc(LEAD, b, 74, 127)
        b += 4
    # zjazd chromatyczny i final
    for i, n in enumerate(range(88, 63, -1)):
        s.n(LEAD, b + i * .25, n, .25, 100, 0.8)
        s.cc(LEAD, b + i * .25, 74, 127 - i * 2)
    b += 25 * .25
    for n, ch in ((57, LEAD), (45, BASS)):
        s.n(ch, b, n, 1.5, 120)
    s.n(LEAD, b, 69, 1.5, 110)
    s.drum(b, KICK, 125)
    s.drum(b, CRASH, 110)
    return s, s.t(b + 2) + 1.0


DEMOS = {
    "grieg": grieg,
    "toccata": toccata,
    "elise": elise,
    "canon": canon,
    "bumblebee": bumblebee,
}

if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    if "--list" in sys.argv:
        for k, f in DEMOS.items():
            print(f"{k:10s} {f.__doc__}")
        sys.exit()
    out_dir = cap.ROOT / "demos"
    out_dir.mkdir(exist_ok=True)
    for name in args or DEMOS:
        print(f"== {name}: {DEMOS[name].__doc__}")
        song, seconds = DEMOS[name]()
        samples, fs, cpu = cap.capture(song.ev, seconds, out_dir / f"{name}.wav")
        clipped = sum(1 for v in samples if abs(v) > cap.LIM_KNEE) / len(samples)
        print(f"Probek sciszonych przez limiter: {clipped * 100:.3f}%\n")
