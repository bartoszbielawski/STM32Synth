#!/usr/bin/env python3
"""Testy nowych funkcji na plytce (zrzut przez SWD, analiza bez numpy).

    python tools/fx_test.py

Sprawdza: wielobarwnosc (16 kanalow), perkusje na kanale 10, arpeggiator,
portamento, bitcrusher, chorus, echo i stabilnosc z wszystkim naraz.
"""

import io
import math
import sys
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture as cap  # noqa: E402

OUT = cap.ROOT / ".pio" / "fx_test"
results = []


def check(name, ok, detail):
    results.append(ok)
    print(f"[{'OK ' if ok else 'BLAD'}] {name}: {detail}")


# --- zdarzenia MIDI ---
def on(t, ch, n, v=110):  return (t, 0x90 | ch, n, v)
def off(t, ch, n):        return (t, 0x80 | ch, n, 0)
def cc(t, ch, c, v):      return (t, 0xB0 | ch, c, v)
def pc(t, ch, p):         return (t, 0xC0 | ch, p, 0)


def run(name, events, seconds):
    OUT.mkdir(parents=True, exist_ok=True)
    with redirect_stdout(io.StringIO()):
        s, fs, cpu = cap.capture(events, seconds, OUT / f"{name}.wav")
    return s, fs, cpu


# --- analiza ---
def seg(s, fs, a, b):
    return s[int(a * fs):int(b * fs)]


def rms(x):
    return math.sqrt(sum(v * v for v in x) / len(x)) if x else 0.0


def freq(x, fs):
    if len(x) < 4:
        return 0.0
    m = sum(x) / len(x)
    y = [v - m for v in x]
    z = [i - 1 + (-y[i - 1]) / (y[i] - y[i - 1]) for i in range(1, len(y)) if y[i - 1] < 0 <= y[i]]
    return (len(z) - 1) / ((z[-1] - z[0]) / fs) if len(z) > 2 else 0.0


def goertzel(x, fs, f):
    k = 2 * math.cos(2 * math.pi * f / fs)
    a = b = 0.0
    for v in x:
        a, b = v + k * a - b, a
    return math.sqrt(max(a * a + b * b - k * a * b, 0)) / max(len(x), 1)


def to_note(f):
    return 69 + 12 * math.log2(f / 440) if f > 0 else -1


def hz(n):
    return 440 * 2 ** ((n - 69) / 12)


def db(x):
    return 20 * math.log10(x) if x > 0 else -999


def note_sequence(s, fs, t0, t1, step=0.005, win=0.02):
    """Ciag nut (zaokraglonych) wykrywanych co `step`, z dlugosciami odcinkow."""
    seq = []
    t = t0
    while t + win < t1:
        n = round(to_note(freq(seg(s, fs, t, t + win), fs)))
        if seq and seq[-1][0] == n:
            seq[-1][1] += step
        else:
            seq.append([n, step, t])
        t += step
    # odrzuc krotkie przejscia (okno trafia na granice krokow); zwraca (nuta, dlugosc, start)
    return [(n, d, ts) for n, d, ts in seq if d >= 0.03]


def autocorr_period(env, dt, lo, hi):
    m = sum(env) / len(env)
    e = [v - m for v in env]
    best, lag_best = -1e30, 0
    for lag in range(int(lo / dt), int(hi / dt) + 1):
        r = sum(e[i] * e[i + lag] for i in range(len(e) - lag)) / (len(e) - lag)
        if r > best:
            best, lag_best = r, lag
    return lag_best * dt


def main():
    # ===== 1. Wielobarwnosc =====
    s, fs, _ = run("multi_ch1", [on(0.0, 0, 60), off(0.8, 0, 60)], 1.0)
    a = seg(s, fs, 0.3, 0.7)
    h3 = db(goertzel(a, fs, 3 * hz(60)) / goertzel(a, fs, hz(60)))
    check("Kanal 1 = prostokat 50%", -11 < h3 < -8, f"3. harmoniczna {h3:+.1f} dB (teoria -9.5)")

    s, fs, _ = run("multi_ch3", [on(0.0, 2, 60), off(0.8, 2, 60)], 1.0)
    a = seg(s, fs, 0.3, 0.7)
    h3 = db(goertzel(a, fs, 3 * hz(60)) / goertzel(a, fs, hz(60)))
    check("Kanal 3 = trojkat", -21 < h3 < -17, f"3. harmoniczna {h3:+.1f} dB (teoria -19.1)")

    s, fs, _ = run("multi_both", [pc(0.0, 2, 4), on(0.0, 0, 60), on(0.0, 2, 67),
                                  off(0.8, 0, 60), off(0.8, 2, 67)], 1.0)
    a = seg(s, fs, 0.3, 0.7)
    f1, f2 = goertzel(a, fs, hz(60)), goertzel(a, fs, hz(67))
    even = db(goertzel(a, fs, 2 * hz(60)) / f1)
    check("Dwa kanaly naraz", f1 > 300 and f2 > 300, f"C4 {f1:.0f}, G4 {f2:.0f}")
    check("Program Change tylko na swoim kanale", even < -25,
          f"kanal 1 nadal prostokat 50%: 2. harmoniczna {even:+.1f} dB (pila na kanale 3 jej nie zmienia)")

    # ===== 2. Perkusja (kanal 10) =====
    s, fs, _ = run("drum_kick", [on(0.0, 9, 36, 127)], 0.8)
    f_early = freq(seg(s, fs, 0.004, 0.024), fs)
    f_late = freq(seg(s, fs, 0.08, 0.25), fs)              # ~41 Hz: okno musi objac kilka okresow
    peak = max(abs(v) for v in s)
    tail = max(abs(v) for v in seg(s, fs, 0.6, 0.8))
    check("Stopa: opadajaca wysokosc", f_early > 3 * f_late > 0,
          f"{f_early:.0f} Hz na poczatku -> {f_late:.0f} Hz po 0.1 s")
    check("Stopa: wygasa", tail < peak * 0.01, f"szczyt {peak}, po 0.6 s {tail}")

    s, fs, _ = run("drum_open", [on(0.0, 9, 46, 110)], 0.6)
    open_rms = rms(seg(s, fs, 0.15, 0.25))
    s, fs, _ = run("drum_choke", [on(0.0, 9, 46, 110), on(0.1, 9, 42, 1)], 0.6)
    choke_rms = rms(seg(s, fs, 0.15, 0.25))
    check("Hi-hat: zamkniety dlawi otwarty", choke_rms < open_rms * 0.1,
          f"RMS po 0.15 s: {open_rms:.0f} bez dlawienia, {choke_rms:.0f} z dlawieniem")

    s, fs, _ = run("drum_snare", [on(0.0, 9, 38, 120)], 0.6)
    zc = freq(seg(s, fs, 0.005, 0.05), fs)
    check("Werbel: szum", zc > 2000, f"przejscia przez zero ~{zc:.0f}/s (szum, nie ton)")

    # ===== 3. Arpeggiator =====
    base = [pc(0.0, 0, 3), cc(0.0, 0, 21, 21)]            # trojkat, ok. 9.94 kroku/s
    s, fs, _ = run("arp_up", base + [cc(0.0, 0, 20, 30), cc(0.0, 0, 22, 40)] +
                   [on(0.02, 0, n) for n in (60, 64, 67)] + [off(2.0, 0, n) for n in (60, 64, 67)], 2.2)
    seq = note_sequence(s, fs, 0.05, 1.95)
    notes = [n for n, _, _ in seq]
    expect = [60, 64, 67, 72, 76, 79]
    ok = len(notes) >= 12 and all(notes[i] == expect[(expect.index(notes[0]) + i) % 6] for i in range(len(notes)))
    starts = [ts for _, _, ts in seq]
    # odstep miedzy kolejnymi zmianami nuty (pierwszy odcinek pomijamy: zaczyna sie od t0)
    step = (starts[-1] - starts[1]) / (len(starts) - 2) if len(starts) > 3 else 0
    check("Arp w gore, 2 oktawy: kolejnosc", ok, " ".join(map(str, notes[:14])))
    check("Arp: dlugosc kroku", abs(step - 1 / 9.937) < 0.008, f"{step * 1000:.1f} ms (oczek. {1000 / 9.937:.1f})")

    s, fs, _ = run("arp_updown", base + [cc(0.0, 0, 20, 80)] +
                   [on(0.02, 0, n) for n in (60, 64, 67)] + [off(2.0, 0, n) for n in (60, 64, 67)], 2.2)
    notes = [n for n, _, _ in note_sequence(s, fs, 0.05, 1.95)]
    pattern = [60, 64, 67, 64]
    ok = len(notes) >= 12 and any(all(notes[i] == pattern[(k + i) % 4] for i in range(len(notes))) for k in range(4))
    check("Arp gora-dol: kolejnosc", ok, " ".join(map(str, notes[:14])))

    s, fs, _ = run("arp_release", base + [cc(0.0, 0, 20, 30)] +
                   [on(0.02, 0, n) for n in (60, 64)] + [off(0.5, 0, n) for n in (60, 64)], 1.0)
    tail = rms(seg(s, fs, 0.9, 1.0))
    check("Arp: cisza po puszczeniu klawiszy", tail < 30, f"RMS po 0.4 s: {tail:.1f}")

    # ===== 4. Portamento =====
    ev = [pc(0.0, 0, 3), cc(0.0, 0, 65, 127), cc(0.0, 0, 5, 64), cc(0.0, 0, 72, 0),
          on(0.0, 0, 60), off(0.5, 0, 60), on(0.5, 0, 72), off(1.6, 0, 72)]
    s, fs, _ = run("porta", ev, 1.8)
    p = [to_note(freq(seg(s, fs, t, t + 0.04), fs)) for t in (0.3, 0.55, 0.75, 0.95, 1.3)]
    mono = all(p[i] < p[i + 1] for i in range(1, 4))
    check("Portamento: plynne przejscie", mono and 61 < p[2] < 70 and abs(p[4] - 72) < 0.2 and abs(p[0] - 60) < 0.2,
          " -> ".join(f"{x:.2f}" for x in p) + " (nuty MIDI, 0.3 .. 1.3 s)")

    # ===== 5. Bitcrusher =====
    s, fs, _ = run("crush_bits", [pc(0.0, 0, 4), cc(0.0, 0, 88, 127), on(0.0, 0, 48), off(0.8, 0, 48)], 1.0)
    vals = set(seg(s, fs, 0.2, 0.7))
    check("Bitcrusher 2 bity", len(vals) <= 4, f"{len(vals)} roznych wartosci: {sorted(vals)}")

    s, fs, _ = run("crush_rate", [pc(0.0, 0, 4), cc(0.0, 0, 89, 127), on(0.0, 0, 48), off(0.8, 0, 48)], 1.0)
    a = seg(s, fs, 0.2, 0.7)
    runs, r = [], 1
    for i in range(1, len(a)):
        if a[i] == a[i - 1]:
            r += 1
        else:
            runs.append(r)
            r = 1
    runs.sort()
    med = runs[len(runs) // 2] if runs else 0
    check("Bitcrusher: probkowanie /32", med == 32, f"mediana dlugosci stalych odcinkow: {med} probek")

    # ===== 6. Chorus =====
    def chorus_env(mix):
        ev = [pc(0.0, 0, 4), cc(0.0, 0, 79, 127), cc(0.0, 0, 87, 23), cc(0.0, 0, 93, mix),
              on(0.0, 0, 57), off(3.6, 0, 57)]
        s, fs, _ = run(f"chorus_{mix}", ev, 3.8)
        f0 = hz(57) * 4                                     # 4. harmoniczna: wyrazny grzebien
        env = [goertzel(seg(s, fs, t, t + 0.04), fs, f0) for t in [0.5 + 0.02 * i for i in range(150)]]
        return env
    env_dry = chorus_env(0)
    env_wet = chorus_env(127)
    var_dry = max(env_dry) / max(min(env_dry), 1e-9)
    var_wet = max(env_wet) / max(min(env_wet), 1e-9)
    period = autocorr_period(env_wet, 0.02, 0.3, 1.3)
    check("Chorus: bez efektu stabilnie", var_dry < 1.1, f"wahanie harmonicznej x{var_dry:.2f}")
    check("Chorus: modulacja", var_wet > 1.5, f"wahanie harmonicznej x{var_wet:.2f}")
    check("Chorus: okres modulacji", abs(period - 0.5) < 0.06,
          f"{period:.2f} s (LFO 1 Hz, dwa zaczepy w przeciwfazie -> 0.5 s)")

    # ===== 7. Echo =====
    ev = [pc(0.0, 0, 3), cc(0.0, 0, 72, 0), cc(0.0, 0, 85, 64), cc(0.0, 0, 86, 64), cc(0.0, 0, 91, 127),
          on(0.05, 0, 55), off(0.08, 0, 55)]
    s, fs, _ = run("echo", ev, 1.3)
    ECHO_LEN, ECHO_DECIM = 3600, 6                      # jak w src/synth.c
    ms = 20 + 64 * (int((ECHO_LEN - 2) * ECHO_DECIM * 1000 / fs) - 20) // 127
    d_exp = int(ms * fs / (1000 * ECHO_DECIM)) * ECHO_DECIM / fs
    hop = 0.002
    env = [rms(seg(s, fs, t, t + 0.01)) for t in [hop * i for i in range(int(1.2 / hop))]]
    def peak_in(a, b):
        i0, i1 = int(a / hop), int(b / hop)
        i = max(range(i0, i1), key=lambda k: env[k])
        return i * hop, env[i]
    t0, e0 = peak_in(0.0, 0.12)
    t1, e1 = peak_in(t0 + d_exp - 0.05, t0 + d_exp + 0.05)
    t2, e2 = peak_in(t0 + 2 * d_exp - 0.05, t0 + 2 * d_exp + 0.05)
    gap = rms(seg(s, fs, t0 + d_exp / 2, t0 + d_exp / 2 + 0.02))
    check("Echo: czas opoznienia", abs((t1 - t0) - d_exp) < 0.01 and abs((t2 - t1) - d_exp) < 0.01,
          f"{(t1 - t0) * 1000:.0f} ms i {(t2 - t1) * 1000:.0f} ms (oczek. {d_exp * 1000:.0f})")
    check("Echo: sprzezenie", 0.3 < e2 / e1 < 0.55, f"drugie/pierwsze odbicie = {e2 / e1:.2f} (CC86=64 -> 0.43)")
    check("Echo: cisza miedzy odbiciami", gap < e1 * 0.1, f"RMS w przerwie {gap:.0f}, odbicie {e1:.0f}")

    # ===== 8. Wszystko naraz: stabilnosc i CPU =====
    ev = [pc(0.0, 0, 1), cc(0.0, 0, 20, 110), cc(0.0, 0, 21, 127), cc(0.0, 0, 22, 127),   # arp losowy 50/s, 4 okt.
          pc(0.0, 1, 4), cc(0.0, 1, 65, 127), cc(0.0, 1, 5, 30),                             # pila z portamento
          cc(0.0, 0, 16, 40), cc(0.0, 0, 71, 120), cc(0.0, 0, 15, 127), cc(0.0, 0, 14, 100),  # filtr + LFO
          cc(0.0, 0, 88, 40), cc(0.0, 0, 93, 127), cc(0.0, 0, 85, 127), cc(0.0, 0, 86, 127), cc(0.0, 0, 91, 127),
          on(0.02, 0, 60), on(0.02, 0, 63), on(0.02, 0, 67), on(0.02, 0, 70)]
    for k in range(4):
        ev += [on(0.05 + k * 0.6, 1, (36, 41, 43, 39)[k]), off(0.6 + k * 0.6, 1, (36, 41, 43, 39)[k])]
        ev += [on(0.6 + k * 0.6, 2, 72 + k), off(0.9 + k * 0.6, 2, 72 + k)]
    for k in range(20):
        ev.append(on(0.05 + k * 0.125, 9, (36, 42, 38, 42)[k % 4]))
    ev += [off(2.6, 0, n) for n in (60, 63, 67, 70)]
    s, fs, cpu = run("stress", ev, 9.0)
    clipped = sum(1 for v in s if abs(v) > cap.LIM_KNEE) / len(s)
    tail = [rms(seg(s, fs, t, t + 0.5)) for t in (3.0, 5.0, 7.0, 8.4)]
    check("Wszystko naraz: przesterowanie", clipped < 0.05, f"{clipped * 100:.2f}% probek sciszonych przez limiter")
    check("Wszystko naraz: echo wygasa", tail[-1] < tail[0] / 4,
          "RMS ogona " + " -> ".join(f"{x:.0f}" for x in tail))
    check("Obciazenie CPU (8 glosow + filtr + efekty)", cpu < 70, f"{cpu:.1f}%")

    print(f"\n{sum(results)}/{len(results)} testow OK. Pliki WAV: {OUT}")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
