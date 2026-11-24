#!/usr/bin/env python3
"""Test wejscia audio USB: nagrywa z "mikrofonu" STM32 Chiptune przez Windows
(winmm, bez dodatkowych pakietow), grajac nuty przez USB MIDI.

    python tools/usb_audio_test.py [--seconds 6] [--song N]

Sprawdza: czy urzadzenie jest widoczne, czy przychodzi dzwiek, czy wysokosc
A4 = 440 Hz sie zgadza i czy w strumieniu nie ma przerw (dziur z zer).
Z --song N zamiast testowych nut nagrywa utwor N z flasha do .pio/usb_song.wav.
"""

import ctypes
import ctypes.wintypes as wt
import math
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
winmm = ctypes.windll.winmm
NAME = "Chiptune"


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", wt.WORD), ("nChannels", wt.WORD),
                ("nSamplesPerSec", wt.DWORD), ("nAvgBytesPerSec", wt.DWORD),
                ("nBlockAlign", wt.WORD), ("wBitsPerSample", wt.WORD), ("cbSize", wt.WORD)]


class WAVEHDR(ctypes.Structure):
    pass


WAVEHDR._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wt.DWORD),
                    ("dwBytesRecorded", wt.DWORD), ("dwUser", ctypes.c_void_p),
                    ("dwFlags", wt.DWORD), ("dwLoops", wt.DWORD),
                    ("lpNext", ctypes.POINTER(WAVEHDR)), ("reserved", ctypes.c_void_p)]


class WAVEINCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wt.WORD), ("wPid", wt.WORD), ("vDriverVersion", wt.UINT),
                ("szPname", wt.WCHAR * 32), ("dwFormats", wt.DWORD),
                ("wChannels", wt.WORD), ("wReserved1", wt.WORD)]


class MIDIOUTCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wt.WORD), ("wPid", wt.WORD), ("vDriverVersion", wt.UINT),
                ("szPname", wt.WCHAR * 32), ("wTechnology", wt.WORD), ("wVoices", wt.WORD),
                ("wNotes", wt.WORD), ("wChannelMask", wt.WORD), ("dwSupport", wt.DWORD)]


def find_wave_in():
    for i in range(winmm.waveInGetNumDevs()):
        c = WAVEINCAPSW()
        winmm.waveInGetDevCapsW(i, ctypes.byref(c), ctypes.sizeof(c))
        if NAME in c.szPname:
            return i, c.szPname
    return None, None


def open_midi():
    for i in range(winmm.midiOutGetNumDevs()):
        c = MIDIOUTCAPSW()
        winmm.midiOutGetDevCapsW(i, ctypes.byref(c), ctypes.sizeof(c))
        if NAME in c.szPname:
            h = wt.HANDLE()
            if winmm.midiOutOpen(ctypes.byref(h), i, None, None, 0) == 0:
                return h
    return None


def record(dev, fs, seconds, during):
    fmt = WAVEFORMATEX(1, 1, fs, fs * 2, 2, 16, 0)
    h = wt.HANDLE()
    # najpierw natywna czestotliwosc, potem przez mapper Windows (WAVE_MAPPED)
    for flags in (0, 0x0004):
        if winmm.waveInOpen(ctypes.byref(h), dev, ctypes.byref(fmt), None, None, flags) == 0:
            break
    else:
        return None
    n = int(fs * seconds) * 2
    buf = ctypes.create_string_buffer(n)
    hdr = WAVEHDR(ctypes.cast(buf, ctypes.c_void_p), n, 0, None, 0, 0, None, None)
    winmm.waveInPrepareHeader(h, ctypes.byref(hdr), ctypes.sizeof(hdr))
    winmm.waveInAddBuffer(h, ctypes.byref(hdr), ctypes.sizeof(hdr))
    winmm.waveInStart(h)
    t0 = time.time()
    during(t0)
    while not hdr.dwFlags & 1 and time.time() - t0 < seconds + 3:   # WHDR_DONE
        time.sleep(0.05)
    winmm.waveInStop(h)
    winmm.waveInReset(h)
    got = hdr.dwBytesRecorded
    winmm.waveInUnprepareHeader(h, ctypes.byref(hdr), ctypes.sizeof(hdr))
    winmm.waveInClose(h)
    raw = buf.raw[:got]
    return [int.from_bytes(raw[i:i + 2], "little", signed=True) for i in range(0, len(raw) - 1, 2)]


def goertzel(x, fs, f):
    w = 2 * math.pi * f / fs
    c = 2 * math.cos(w)
    s1 = s2 = 0.0
    for v in x:
        s1, s2 = v + c * s1 - s2, s1
    return math.sqrt(max(0.0, s1 * s1 + s2 * s2 - c * s1 * s2)) / max(1, len(x))


def rms(x):
    return math.sqrt(sum(v * v for v in x) / len(x)) if x else 0.0


def longest_zero_run(x):
    best = cur = 0
    for v in x:
        cur = cur + 1 if v == 0 else 0
        best = max(best, cur)
    return best


def main():
    seconds = float(sys.argv[sys.argv.index("--seconds") + 1]) if "--seconds" in sys.argv else 6.0
    song = int(sys.argv[sys.argv.index("--song") + 1]) if "--song" in sys.argv else None

    dev, name = find_wave_in()
    if dev is None:
        sys.exit("Nie ma urzadzenia nagrywajacego 'STM32 Chiptune'. Czy USB jest podlaczone?")
    midi = open_midi()
    if midi is None:
        sys.exit("Nie ma wyjscia MIDI 'STM32 Chiptune' (albo jest zajete przez inny program).")
    send = lambda s, a=0, b=0: winmm.midiOutShortMsg(midi, s | (a << 8) | (b << 16))
    print(f"Nagrywam z: {name}")

    fs = 48000

    def during(t0):
        def at(t):
            while time.time() - t0 < t:
                time.sleep(0.002)
        if song is not None:
            at(0.3); send(0xF3, song); send(0xFA)
            return
        at(0.5); send(0xC0, 3); send(0x90, 69, 110)          # A4 na trojkacie
        at(2.5); send(0x80, 69, 0)
        at(3.0); [send(0x90, n, 100) for n in (60, 64, 67)]  # akord C-dur
        at(5.0); [send(0x80, n, 0) for n in (60, 64, 67)]

    s = record(dev, fs, seconds, during)
    if song is not None:
        send(0xFC)
    winmm.midiOutClose(midi)
    if s is None:
        sys.exit("Windows nie otworzyl urzadzenia ani w 48000 Hz, ani przez mapper.")

    out = ROOT / ".pio" / ("usb_song.wav" if song is not None else "usb_audio_test.wav")
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(fs)
        w.writeframes(b"".join(v.to_bytes(2, "little", signed=True) for v in s))
    print(f"Zapisano {out} ({len(s) / fs:.2f} s)")
    if song is not None:
        return

    ok = []

    def check(label, cond, detail):
        ok.append(cond)
        print(f"[{'OK ' if cond else 'BLAD'}] {label}: {detail}")

    tone = s[int(1.0 * fs):int(2.2 * fs)]
    check("Dzwiek przychodzi", rms(tone) > 500, f"RMS {rms(tone):.0f}")
    best = max(range(4300, 4500), key=lambda f10: goertzel(tone[:8000], fs, f10 / 10))
    check("Wysokosc A4", abs(best / 10 - 440) < 1.5, f"{best / 10:.1f} Hz")
    zr = longest_zero_run(tone)
    check("Bez przerw w strumieniu", zr < 8, f"najdluzszy ciag zer {zr} probek")
    chord = s[int(3.5 * fs):int(4.8 * fs)]
    mags = [goertzel(chord, fs, f) for f in (261.63, 329.63, 392.0)]
    off = goertzel(chord, fs, 293.66)
    check("Akord C-dur", min(mags) > 8 * off, f"{[round(m) for m in mags]} wobec {off:.0f}")
    print(f"{sum(ok)}/{len(ok)} testow OK")
    sys.exit(0 if all(ok) else 1)


if __name__ == "__main__":
    main()
