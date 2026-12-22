#!/usr/bin/env python3
"""Test parsera klasycznego MIDI (DIN) i sterowania odtwarzaczem.

    python tools/din_test.py

Bajty MIDI sa wstrzykiwane przez SWD do struktury din_inject i przechodza
przez ten sam parser co bajty z USART1 (sam UART nie jest tu testowany).
Sprawdzane: running status, komunikat czasu rzeczywistego w srodku innego,
pomijanie SysEx, Song Select + Start / Stop / Continue, zwolnienie nut po
zaniku Active Sensing.
"""

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture as cap  # noqa: E402

INJECT_MAGIC = 0x4A4E4944

# porcja zrzutu (2048 probek = 43 ms) -> bajty do wstrzykniecia
SCRIPT = {
    2: [0xC0, 0x03,                          # program: trojkat
        0xF0, 0x7E, 0x7F, 0x09, 0x01, 0xF7,  # SysEx (GM on) - ma byc pominiety
        0x90, 0x45, 0x64,                    # A4
        0x49, 0x64,                          # C#5 na running status
        0x4C, 0xF8, 0x64],                   # E5, zegar MIDI w srodku komunikatu
    16: [0x80, 0x45, 0x00, 0x49, 0x00, 0x4C, 0x00],   # note off x3, running status
    50: [0xF3, 0x01, 0xFA],                  # Song Select 1 (Inwencja) + Start
    80: [0xFC],                              # Stop
    105: [0xFB],                             # Continue
    178: [0xFC],                             # Stop
    190: [0x90, 0x45, 0x64, 0xFE],           # A4 i Active Sensing, potem cisza = wyjety kabel
}
SECONDS = 10.0


def goertzel(x, fs, f):
    w = 2 * math.pi * f / fs
    c = 2 * math.cos(w)
    s1 = s2 = 0.0
    for v in x:
        s1, s2 = v + c * s1 - s2, s1
    return math.sqrt(max(0.0, s1 * s1 + s2 * s2 - c * s1 * s2)) / len(x)


def rms(x):
    return math.sqrt(sum(v * v for v in x) / len(x)) if x else 0.0


def main():
    base = cap.find_symbol(cap.ELF, "din_inject")
    sent = {"n": 0}

    def on_chunk(ocd, c):
        if c == 0 and ocd.read32(base) != INJECT_MAGIC:
            sys.exit("Brak struktury din_inject: wgraj aktualny firmware.")
        if c in SCRIPT:
            data = SCRIPT[c]
            ocd.write8(base + 8, data)
            ocd.write32(base + 4, len(data))
            sent["n"] += 1

    out = cap.ROOT / ".pio" / "din_test.wav"
    s, fs, _ = cap.capture([], SECONDS, out, on_chunk)

    def win(c0, c1):                         # okno w numerach porcji, jak w SCRIPT
        return s[c0 * 2048:c1 * 2048]

    results = []

    def check(name, ok, detail):
        results.append(ok)
        print(f"[{'OK ' if ok else 'BLAD'}] {name}: {detail}")

    chord = win(6, 14)
    mags = {f: goertzel(chord, fs, f) for f in (440.0, 554.37, 659.26, 493.88, 587.33)}
    ref = max(mags[493.88], mags[587.33])
    for f, name in ((440.0, "A4"), (554.37, "C#5 (running status)"),
                    (659.26, "E5 (zegar MIDI w srodku)")):
        check(f"Akord: {name}", mags[f] > 8 * ref,
              f"{mags[f]:.0f} wobec {ref:.0f} poza akordem")
    check("SysEx pominiety, akord gra", rms(chord) > 1000, f"RMS {rms(chord):.0f}")
    quiet = rms(win(39, 49))
    check("Note off na running status", quiet < 50, f"RMS {quiet:.0f}")
    play = rms(win(58, 77))
    check("Song Select + Start", play > 1000, f"RMS {play:.0f}")
    stop = rms(win(96, 104))
    check("Stop wycisza", stop < 50, f"RMS {stop:.0f}")
    cont = rms(win(115, 127))
    check("Continue wznawia", cont > 1000, f"RMS {cont:.0f}")
    held = rms(win(191, 195))
    lost = rms(win(220, 232))
    check("Active Sensing: nuta gra, potem cichnie bez note off", held > 500 and lost < 50,
          f"RMS {held:.0f} -> {lost:.0f}")
    check("Wszystkie paczki przyjete", sent["n"] == len(SCRIPT), f"{sent['n']}/{len(SCRIPT)}")

    print(f"{sum(results)}/{len(results)} testow OK. Plik: {out}")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
