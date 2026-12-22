#!/usr/bin/env python3
"""Utwor pokazowy renderowany na plytce (przez SWD) do showcase.wav.

    python tools/showcase.py [--play]

16 taktow, 140 BPM, akordy Am - F - C - G. Kolejno wchodza:
  takty 1-4   arpeggio akordow (kanal 1) + otwierajacy sie filtr z rezonansem
  takty 5-8   + perkusja (kanal 10) i bas na trojkacie (kanal 3)
  takty 9-12  + melodia prostokatem 12.5% z vibrato i portamento (kanal 6),
              echo (kropkowana osemka) i chorus
  takty 13-14 bitcrusher (lo-fi przerwa)
  takty 15-16 znowu czysto, final z talerzem i wybrzmiewajacym echem
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture as cap  # noqa: E402

BPM = 140
STEP = 60 / BPM / 4                     # szesnastka
BAR = 16 * STEP

ARP, BASS, LEAD, DRUM = 0, 2, 5, 9      # kanaly MIDI (0 = kanal 1)

CHORDS = [  # (nuty arpeggio, nuta basu)
    ((57, 60, 64, 69), 45),             # Am
    ((53, 57, 60, 65), 41),             # F
    ((55, 60, 64, 67), 48),             # C
    ((55, 59, 62, 67), 43),             # G
]

# Melodia (krok szesnastki, nuta, dlugosc w szesnastkach) dla kazdego akordu
LEAD_A = [
    [(0, 76, 3), (4, 72, 2), (6, 74, 2), (8, 76, 4), (12, 79, 4)],
    [(0, 81, 3), (4, 79, 2), (6, 77, 2), (8, 76, 4), (12, 72, 4)],
    [(0, 76, 3), (4, 74, 2), (6, 72, 2), (8, 67, 4), (12, 72, 4)],
    [(0, 74, 6), (6, 71, 2), (8, 74, 4), (12, 79, 4)],
]
LEAD_B = LEAD_A[:3] + [[(0, 74, 4), (4, 76, 4), (8, 81, 8)]]

ev = []


def at(bar, step=0):
    return bar * BAR + step * STEP


def cc(t, ch, c, v):
    ev.append((t, 0xB0 | ch, c, v))


def note(t, ch, n, v, length):
    ev.append((t, 0x90 | ch, n, v))
    ev.append((t + length - 0.005, 0x80 | ch, n, 0))


# --- ustawienia poczatkowe ---
t0 = 0.0
ev.append((t0, 0xC0 | ARP, 1, 0))       # arpeggio: prostokat 25%
cc(t0, ARP, 20, 30)                     # arp w gore
cc(t0, ARP, 21, 74)                     # ok. 30 krokow/s: "akord" w stylu C64
cc(t0, ARP, 22, 40)                     # 2 oktawy
cc(t0, ARP, 7, 100)
cc(t0, ARP, 79, 110)
cc(t0, BASS, 7, 105)
cc(t0, BASS, 72, 20)
cc(t0, DRUM, 7, 100)
ev.append((t0, 0xC0 | LEAD, 2, 0))      # melodia: prostokat 12.5%
cc(t0, LEAD, 7, 72)
cc(t0, LEAD, 1, 30)                     # vibrato
cc(t0, LEAD, 65, 127)                   # portamento
cc(t0, LEAD, 5, 18)
cc(t0, LEAD, 72, 45)
cc(t0, ARP, 16, 40)                     # filtr LP
cc(t0, ARP, 71, 80)                     # z rezonansem
cc(t0, ARP, 74, 30)

for bar in range(16):
    chord, root = CHORDS[bar % 4]
    tb = at(bar)

    # arpeggio: trzymany akord przez caly takt
    for n in chord:
        note(tb, ARP, n, 85, BAR)

    # takty 1-4: filtr otwiera sie co szesnastke, rezonans maleje
    if bar < 4:
        for s in range(16):
            k = bar * 16 + s
            cc(at(bar, s), ARP, 74, 30 + k * 97 // 63)
        cc(tb, ARP, 71, 80 - bar * 20)

    # od taktu 5: perkusja i bas
    if bar >= 4:
        for s in range(0, 16, 2):
            note(at(bar, s), BASS, root + (12 if s % 4 == 2 else 0), 115, 2 * STEP)
        for s in (0, 8) + ((10,) if bar % 2 else ()):
            note(at(bar, s), DRUM, 36, 127, STEP)
        for s in (4, 12):
            note(at(bar, s), DRUM, 38, 110, STEP)
        for s in range(0, 16, 2):
            note(at(bar, s), DRUM, 46 if s == 14 else 42, 70, STEP)
        if bar == 7:                                       # przejscie na tomach
            for i, s in enumerate((12, 13, 14, 15)):
                note(at(bar, s), DRUM, (50, 48, 45, 41)[i], 110, STEP)

    # od taktu 9: melodia, echo, chorus
    if bar == 8:
        note(tb, DRUM, 49, 110, STEP)
        cc(tb, ARP, 85, 98)                                # echo ok. 320 ms (kropkowana osemka)
        cc(tb, ARP, 86, 55)
        cc(tb, ARP, 91, 45)
        cc(tb, ARP, 93, 60)                                # chorus
        cc(tb, ARP, 87, 20)
    if bar >= 8:
        phrase = LEAD_A if bar < 12 else LEAD_B
        for s, n, ln in phrase[bar % 4]:
            note(at(bar, s), LEAD, n, 110, ln * STEP)

    # takty 13-14: bitcrusher
    if bar == 12:
        cc(tb, ARP, 88, 75)
        cc(tb, ARP, 89, 10)
    if bar == 14:
        cc(tb, ARP, 88, 0)
        cc(tb, ARP, 89, 0)
        note(tb, DRUM, 49, 100, STEP)

# final: akord Am, talerz, wybrzmiewajace echo
tf = at(16)
for n in (57, 60, 64, 69):
    note(tf, ARP, n, 85, 2 * BAR / 2)
note(tf, BASS, 45, 120, BAR / 2)
note(tf, LEAD, 81, 110, BAR / 2)
note(tf, DRUM, 36, 127, STEP)
note(tf, DRUM, 49, 120, STEP)
SECONDS = tf + BAR + 1.5

if __name__ == "__main__":
    out = cap.ROOT / "showcase.wav"
    s, fs, cpu = cap.capture(ev, SECONDS, out)
    clipped = sum(1 for v in s if abs(v) > cap.LIM_KNEE) / len(s)
    print(f"Probek sciszonych przez limiter: {clipped * 100:.2f}%")
    if "--play" in sys.argv:
        import winsound
        winsound.PlaySound(str(out), winsound.SND_FILENAME)
