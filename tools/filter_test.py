#!/usr/bin/env python3
"""Test filtra na plytce: zrzut przez SWD i analiza widma bez numpy.

    python tools/filter_test.py

Sprawdza: charakterystyke LP (-3 dB przy cutoff, ~-12 dB/okt.), rezonans,
tryby HP/BP, okres LFO filtra oraz stabilnosc przy skrajnych ustawieniach.
"""

import io
import math
import sys
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture as cap  # noqa: E402

OUT = cap.ROOT / ".pio" / "filter_test"
BASE_NOTE = 36                      # C2 = 65.41 Hz, pila: duzo harmonicznych
F0 = 440 * 2 ** ((BASE_NOTE - 69) / 12)

results = []


def check(name, ok, detail):
    results.append(ok)
    print(f"[{'OK ' if ok else 'BLAD'}] {name}: {detail}")


def cc(n, v, t=0.0):
    return (t, 0xB0, n, v)


def cut_cc(note):
    """CC 74 dla cutoffu rownego nucie (odwrotnosc set_cutoff w synth.c)."""
    return round((note - 24) * 127 / 98)


def note_hz(n):
    return 440 * 2 ** ((n - 69) / 12)


def grab(name, setup, seconds=0.8, notes=(BASE_NOTE,), program=4):
    ev = [(0.0, 0xC0, program, 0)] + list(setup)
    ev += [(0.02, 0x90, n, 110) for n in notes]
    ev += [(seconds, 0x80, n, 0) for n in notes]
    OUT.mkdir(parents=True, exist_ok=True)
    with redirect_stdout(io.StringIO()):
        s, fs, cpu = cap.capture(ev, seconds + 0.5, OUT / f"{name}.wav")
    return s, fs, cpu


def goertzel(s, fs, f):
    k = 2 * math.cos(2 * math.pi * f / fs)
    a = b = 0.0
    for v in s:
        a, b = v + k * a - b, a
    return math.sqrt(max(a * a + b * b - k * a * b, 0)) / len(s)


def harmonics(s, fs, count):
    seg = s[int(0.3 * fs):int(0.7 * fs)]     # faza sustain
    return [goertzel(seg, fs, F0 * h) for h in range(1, count + 1)]


def db(x):
    return 20 * math.log10(x) if x > 0 else -999


def main():
    # --- 1. odniesienie: filtr wylaczony ---
    ref, fs, _ = grab("ref_off", [cc(16, 0)])
    H = 64
    href = harmonics(ref, fs, H)

    def gain_curve(s):
        return [db(a / r) for a, r in zip(harmonics(s, fs, H), href)]

    # --- 2. LP przy 523 Hz i 2093 Hz, bez rezonansu ---
    for note in (72, 96):
        c = cut_cc(note)
        fc = note_hz(24 + c * 98 / 127)
        s, _, _ = grab(f"lp_{note}", [cc(16, 40), cc(74, c), cc(71, 0)])
        g = gain_curve(s)
        def at(freq):  # wzmocnienie najblizszej harmonicznej
            h = max(1, min(H, round(freq / F0)))
            return g[h - 1], h * F0
        g1, f1 = at(fc / 4)
        g2, f2 = at(fc)
        g3, f3 = at(fc * 2)
        g4, f4 = at(fc * 4)
        check(f"LP {fc:.0f} Hz pasmo", abs(g1) < 1.0, f"{g1:+.1f} dB przy {f1:.0f} Hz")
        check(f"LP {fc:.0f} Hz cutoff", -5 < g2 < -1, f"{g2:+.1f} dB przy {f2:.0f} Hz (oczek. ok. -3)")
        check(f"LP {fc:.0f} Hz 1 okt.", -15 < g3 < -9, f"{g3:+.1f} dB przy {f3:.0f} Hz (oczek. ok. -12)")
        if f4 < F0 * H:
            check(f"LP {fc:.0f} Hz 2 okt.", -28 < g4 < -20, f"{g4:+.1f} dB przy {f4:.0f} Hz (oczek. ok. -24)")

    # --- 3. rezonans: cutoff na 16. harmonicznej (C6 = 1046.5 Hz), Q = 10 ---
    c = cut_cc(84)
    s, _, _ = grab("lp_res", [cc(16, 40), cc(74, c), cc(71, 127)])
    g = gain_curve(s)
    # kompensacja sqrt(q/1.414): pasmo ok. -11.5 dB, szczyt ok. +8.5 dB, roznica ok. 20 dB
    peak = g[15] - g[1]
    check("Rezonans Q=10: szczyt nad pasmem", 17 < peak < 22, f"{peak:+.1f} dB przy {16 * F0:.0f} Hz (oczek. ok. +20)")
    check("Rezonans: kompensacja pasma", -13.5 < g[1] < -9.5, f"{g[1]:+.1f} dB przy {2 * F0:.0f} Hz (oczek. ok. -11.5)")

    # --- 4. HP i BP przy 523 Hz ---
    c = cut_cc(72)
    s, _, _ = grab("hp", [cc(16, 127), cc(74, c), cc(71, 0)])
    g = gain_curve(s)
    check("HP tlumi doly", g[0] < -30, f"{g[0]:+.1f} dB przy {F0:.0f} Hz (2+ okt. pod cutoff)")
    check("HP przepuszcza gore", abs(g[31]) < 1.0, f"{g[31]:+.1f} dB przy {32 * F0:.0f} Hz")
    s, _, _ = grab("bp", [cc(16, 80), cc(74, c), cc(71, 0)])
    g = gain_curve(s)
    check("BP szczyt przy cutoff", -5 < g[7] < -1, f"{g[7]:+.1f} dB przy {8 * F0:.0f} Hz (q=1.41 -> ok. -3)")
    check("BP tlumi oba boki", g[0] < -15 and g[63] < -15,
          f"{g[0]:+.1f} dB przy {F0:.0f} Hz, {g[63]:+.1f} dB przy {64 * F0:.0f} Hz")

    # --- 5. LFO filtra: ~1.04 Hz (CC14 = 6), pelna glebokosc ---
    s, _, _ = grab("lfo", [cc(16, 40), cc(74, cut_cc(72)), cc(71, 60), cc(14, 6), cc(15, 127)],
                   seconds=4.2)
    hop = int(0.02 * fs)
    # jasnosc = RMS pierwszej roznicy (podbija wysokie skladowe) w oknach 20 ms
    env = []
    for i in range(int(0.2 * fs), int(4.2 * fs) - hop, hop):
        w = s[i:i + hop]
        env.append(math.sqrt(sum((w[j] - w[j - 1]) ** 2 for j in range(1, len(w))) / len(w)))
    m = sum(env) / len(env)
    e = [v - m for v in env]
    best, best_lag = -1e18, 0
    for lag in range(int(0.5 / 0.02), int(1.6 / 0.02)):
        r = sum(e[i] * e[i + lag] for i in range(len(e) - lag))
        if r > best:
            best, best_lag = r, lag
    period = best_lag * hop / fs
    expect = 1 / 1.042                      # CC 14 = 6 -> 100 + 6 * 157 mHz
    depth_db = db(max(env) / max(min(env), 1e-9))
    check("LFO filtra: okres", abs(period - expect) < 0.06, f"{period:.2f} s (oczek. {expect:.2f} s)")
    check("LFO filtra: zakres jasnosci", depth_db > 12, f"{depth_db:.1f} dB miedzy min a max")

    # --- 6. stabilnosc: 6 glosow, max rezonans, szybkie LFO na pelnym zakresie, wszystkie tryby ---
    worst_cpu = 0
    for mode, name in ((40, "LP"), (80, "BP"), (127, "HP")):
        s, _, cpu = grab(f"stress_{name}",
                         [cc(16, mode), cc(74, 64), cc(71, 127), cc(14, 127), cc(15, 127)],
                         seconds=1.5, notes=(36, 43, 48, 55, 60, 72))
        worst_cpu = max(worst_cpu, cpu)
        clipped = sum(1 for v in s if abs(v) > cap.LIM_KNEE) / len(s)
        tail = s[int(1.5 * fs) + int(0.35 * fs):]
        tail_peak = max(abs(v) for v in tail)
        check(f"Stabilnosc {name}: przesterowanie", clipped < 0.05, f"{clipped * 100:.2f}% probek sciszonych przez limiter")
        check(f"Stabilnosc {name}: wygasa", tail_peak < 200, f"szczyt po zwolnieniu klawiszy: {tail_peak}")
    check("Obciazenie CPU", worst_cpu < 55, f"{worst_cpu:.1f}% (6 glosow + filtr)")

    print(f"\n{sum(results)}/{len(results)} testow OK. Pliki WAV: {OUT}")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
