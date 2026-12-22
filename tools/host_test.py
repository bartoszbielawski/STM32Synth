#!/usr/bin/env python3
"""Testy na PC, bez plytki: kompiluje syntezator, odtwarzacz i parser DIN
kompilatorem gcc i uruchamia na nich te same testy co na plytce.

    python3 tools/host_test.py              # wszystkie, rownolegle
    python3 tools/host_test.py fx din       # wybrane: unit, din, fx, filter
    python3 tools/host_test.py --peaks      # szczyty i przesterowanie utworow

Wymaga Linuksa z gcc (na Windows: WSL). Kod jest budowany z UBSan, wiec
przepelnienie liczby ze znakiem konczy test bledem. Nie sprawdza USB, UART, DMA
ani obciazenia CPU (podaje 0%): do tego potrzebna jest plytka.
"""

import array
import ctypes
import os
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import capture as cap  # noqa: E402
import midi2c  # noqa: E402

FS, BLOCK, CHUNK = 48000, 64, 32
SUITES = ("unit", "din", "fx", "filter")
LIB = Path(os.environ.get("HOST_BUILD_DIR", ROOT / ".pio" / "host")) / "libsynth.so"


def build():
    LIB.parent.mkdir(parents=True, exist_ok=True)
    src = [ROOT / "src" / f for f in ("synth.c", "player.c", "songs.c", "midi_din.c", "midi_queue.c")]
    subprocess.run(["gcc", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                    "-fsanitize=undefined", "-fno-sanitize-recover=undefined",
                    f"-I{ROOT / 'tools' / 'host'}", f"-I{ROOT / 'src'}",
                    *map(str, src), str(ROOT / "tools" / "host" / "host.c"), "-o", str(LIB)], check=True)


class FakeOCD:
    """Udaje OpenOCD na tyle, zeby din_test.py mogl wstrzykiwac bajty."""

    def __init__(self, lib):
        self.lib, self.data = lib, b""

    def read32(self, _addr):
        return 0x4A4E4944

    def write8(self, _addr, values):
        self.data = bytes(values)

    def write32(self, _addr, n):
        self.lib.host_din(self.data, n)


def render(events, seconds, on_chunk=None):
    lib = ctypes.CDLL(str(LIB))
    lib.host_init(FS)
    per_block = {}
    for t, s, d1, d2 in sorted(events, key=lambda e: e[0]):
        per_block.setdefault(round(t * FS / BLOCK), []).append((s, d1, d2))
    ocd, buf, out = FakeOCD(lib), (ctypes.c_int16 * BLOCK)(), array.array("h")
    n = int(seconds * FS)
    for b in range((n + BLOCK - 1) // BLOCK):
        if on_chunk and b % CHUNK == 0:
            on_chunk(ocd, b // CHUNK)
        evs = per_block.get(b, [])
        lib.host_block(buf, bytes(x for e in evs for x in e), len(evs))
        out.extend(buf)
    return out[:n].tolist()


def capture(events, seconds, out_path, on_chunk=None):
    s = render(events, seconds, on_chunk)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(FS)
        w.writeframes(array.array("h", s).tobytes())
    return s, FS, 0.0


def unit():
    results = []

    def check(name, ok, detail):
        results.append(ok)
        print(f"[{'OK ' if ok else 'BLAD'}] {name}: {detail}")

    def peak(s, a=0.0, b=99.0):
        return max(abs(v) for v in s[int(a * FS):int(b * FS)])

    def tone(*extra):
        return render([(0, 0xC0, 3, 0), (0, 0xB0, 79, 127), *extra, (0, 0x90, 69, 100)], 0.4)

    full = peak(tone(), 0.2)
    half = peak(tone((0, 0xB0, 11, 64)), 0.2)
    check("CC 11: 64 daje -11.9 dB", abs(half / full - (64 / 127) ** 2) < 0.01, f"{half} wobec {full}")
    check("CC 11: 127 nic nie zmienia", tone((0, 0xB0, 11, 127)) == tone(), "probki identyczne")
    check("CC 121 przywraca CC 11", tone((0, 0xB0, 11, 0), (0, 0xB0, 121, 0)) == tone(), "probki identyczne")
    check("CC 11 tylko na swoim kanale", tone((0, 0xB1, 11, 0)) == tone(), "probki identyczne")

    loud = render([(0, 0xB0, 16, 0), (0, 0xB0, 7, 127), (0, 0xB0, 79, 127), (0, 0xC0, 4, 0)] +
                  [(0, 0x90, n, 127) for n in (36, 48, 55, 60, 64, 67, 72, 76)], 1.0)
    p = peak(loud)
    check("Limiter: 8 glosow na maksimum", cap.LIM_KNEE < p < 32767, f"szczyt {p}")

    lib = ctypes.CDLL(str(LIB))
    lib.host_init(FS)
    for _ in range(300):
        lib.mq_push(0xB0, 0, 0)
    check("Kolejka: pelna zglasza 0 miejsc", lib.mq_free() == 0, f"wolne {lib.mq_free()}")
    lib.host_init(FS)
    check("Kolejka: po oproznieniu 128", lib.mq_free() == 128, f"wolne {lib.mq_free()}")

    # zwolnienie nut po zniknieciu zrodla: tylko kanaly z maski, takze z pedalem
    def gone(mask):
        def hook(_ocd, c):
            if c == 8:
                lib2 = ctypes.CDLL(str(LIB))
                lib2.mq_push_release(mask)
        ev = [(0, 0xB0, 64, 127), (0, 0x90, 60, 100), (0.1, 0x80, 60, 0), (0, 0xBF, 64, 0), (0, 0x9F, 67, 100)]
        return peak(render(ev, 1.2, hook), 1.0)
    check("Zniknelo zrodlo: maska obu kanalow wycisza", gone(0x8001) < 30, f"szczyt {gone(0x8001)}")
    check("Zniknelo zrodlo: inny kanal gra dalej", gone(0x0001) > 1000, f"szczyt {gone(0x0001)}")

    print(f"{sum(results)}/{len(results)} testow OK")
    sys.exit(0 if all(results) else 1)


def peaks():
    for i, song in enumerate(midi2c.SONGS):
        _, sec, *_ = midi2c.encode(song)
        s = render([(0, 0xF3, i, 0), (0, 0xFA, 0, 0)], sec + 1.5)
        over = sum(1 for v in s if abs(v) > cap.LIM_KNEE)
        print(f"{i} {song['name']:12s} szczyt {max(map(abs, s)):5d}, probek ponad progiem limitera: {over}")


def main():
    args = sys.argv[1:]
    if "--run" in args:
        name = args[args.index("--run") + 1]
        if name == "unit":
            unit()
        cap.capture = capture
        cap.find_symbol = lambda _elf, _name: 0
        sys.argv = sys.argv[:1]
        __import__(f"{name}_test").main()
        return
    build()
    if "--peaks" in args:
        peaks()
        return
    names = args or SUITES
    if set(names) - set(SUITES):
        sys.exit(f"Zestawy: {', '.join(SUITES)}")
    procs = [(n, subprocess.Popen([sys.executable, __file__, "--run", n], stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True)) for n in names]
    failed = []
    for n, p in procs:
        out = p.communicate()[0]
        print(f"== {n}\n{out}")
        if p.returncode:
            failed.append(n)
    print("Nie przeszly: " + ", ".join(failed) if failed else "Wszystkie zestawy OK")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
