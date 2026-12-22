#!/usr/bin/env python3
"""Nagrywa utwory wbudowane we flash (odtwarzacz w firmware) do songs/*.wav.

    python tools/songs_render.py              # wszystkie, zrzutem przez SWD
    python tools/songs_render.py 0 2          # wybrane numery
    python tools/songs_render.py --max 60     # najwyzej 60 s z kazdego
    python tools/songs_render.py --usb        # z mikrofonu USB, w czasie rzeczywistym

Komputer wysyla tylko Song Select + Start; nuty gra plytka sama, z flasha.

SWD (domyslnie): syntezator jest zerowany przed utworem (synth_init), wynik jest
powtarzalny co do probki, ale zrzut trwa ok. 4-6 razy dluzej niz utwor.
--usb: nagrywa to, co plytka gra naprawde, w czasie rzeczywistym (USB MIDI +
mikrofon "STM32 Chiptune", 48 kHz bez przeliczania). Fazy oscylatorow i LFO
zaleza od tego, co grano wczesniej, wiec ksztalt fali rozni sie od zrzutu SWD,
ale brzmienie, czas i glosnosc sa te same. Cisza przed utworem jest obcinana.
"""

import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture as cap  # noqa: E402
import midi2c  # noqa: E402

LEAD = 0.3                                    # Start wysylany po tylu sekundach nagrania


def save(path, samples, fs):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(fs)
        w.writeframes(b"".join(int(s).to_bytes(2, "little", signed=True) for s in samples))


def record_usb(n, sec, path):
    import usb_audio_test as ut
    fs = 48000
    dev, name = ut.find_wave_in()
    if dev is None:
        sys.exit("Nie ma mikrofonu 'STM32 Chiptune'. Czy USB jest podlaczone?")
    midi = ut.open_midi()
    if midi is None:
        sys.exit("Nie ma wyjscia MIDI 'STM32 Chiptune' (albo jest zajete przez inny program).")
    send = lambda s, a=0, b=0: ut.winmm.midiOutShortMsg(midi, s | (a << 8) | (b << 16))

    def during(t0):
        while time.time() - t0 < LEAD:
            time.sleep(0.002)
        send(0xF3, n)
        send(0xFA)

    s = ut.record(dev, fs, LEAD + sec + 0.5, during)
    send(0xFC)
    ut.winmm.midiOutClose(midi)
    if s is None:
        sys.exit("Windows nie otworzyl mikrofonu w 48000 Hz.")
    if max(abs(v) for v in s) < 100:
        sys.exit("Nagranie jest ciche. Czy plytka nie zostala w trybie zrzutu SWD? Zresetuj ja.")
    # poczatek utworu: pierwsza wyrazna probka po wyslaniu Start, z zapasem 1 ms
    start = next(i for i in range(int(0.9 * LEAD * fs), len(s)) if abs(s[i]) > 8)
    start = max(0, start - fs // 1000)
    s = s[start:start + int(sec * fs)]
    save(path, s, fs)
    print(f"Zapisano {path} ({len(s) / fs:.2f} s, {fs} Hz, utwor od {start / fs:.3f} s nagrania)")
    return s


if __name__ == "__main__":
    argv = sys.argv[1:]
    limit = None
    if "--max" in argv:
        k = argv.index("--max")
        limit = float(argv[k + 1])
        del argv[k:k + 2]
    usb = "--usb" in argv
    argv = [a for a in argv if a != "--usb"]
    picks = [int(a) for a in argv] or range(len(midi2c.SONGS))
    out_dir = cap.ROOT / "songs"
    out_dir.mkdir(exist_ok=True)
    for n in picks:
        song = midi2c.SONGS[n]
        _, sec, *_ = midi2c.encode(song)
        sec += 1.5                                # wybrzmienie, przed przerwa 2 s
        if limit:
            sec = min(sec, limit)
        print(f"== {n}: {song['title']} ({sec:.1f} s)", flush=True)
        out = out_dir / f"{n}_{song['name']}.wav"
        if usb:
            samples = record_usb(n, sec, out)
        else:
            ev = [(0.0, 0xF3, n, 0), (0.0, 0xFA, 0, 0)]
            samples, fs, cpu = cap.capture(ev, sec, out)
        clipped = sum(1 for v in samples if abs(v) > cap.LIM_KNEE) / len(samples)
        print(f"Probek sciszonych przez limiter: {clipped * 100:.3f}%\n", flush=True)
        if usb:
            time.sleep(1.0)                       # przerwa miedzy utworami
