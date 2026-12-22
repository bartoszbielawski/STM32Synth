#!/usr/bin/env python3
"""Zrzut probek z syntezatora przez SWD (ST-Link + OpenOCD) do pliku WAV.

Firmware renderuje dzwiek do bufora w RAM (struktura `cap`, src/capture.h),
a ten skrypt przez OpenOCD wpisuje zdarzenia MIDI, zamawia kolejne fragmenty
i odczytuje probki. Wyjscie audio plytki nie jest potrzebne.

    python tools/capture.py                   # melodia demo -> capture.wav
    python tools/capture.py --play            # i od razu odtworz
    python tools/capture.py --note 69 --program 3 --seconds 1   # jedna nuta

Wymaga: PlatformIO z platforma ststm32 (OpenOCD i binutils z jej pakietow),
ST-Link podlaczony do plytki z wgranym firmware.
"""

import argparse
import os
import socket
import subprocess
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PIO_PKGS = Path(os.environ.get("PLATFORMIO_CORE_DIR", Path.home() / ".platformio")) / "packages"
OPENOCD = PIO_PKGS / "tool-openocd" / "bin" / "openocd.exe"
OPENOCD_SCRIPTS = PIO_PKGS / "tool-openocd" / "openocd" / "scripts"
NM = PIO_PKGS / "toolchain-gccarmnoneeabi" / "bin" / "arm-none-eabi-nm.exe"
ELF = ROOT / ".pio" / "build" / "bluepill" / "firmware.elf"
TCL_PORT = 6666

# Uklad struktury capture_t (src/capture.h)
OFF_MAGIC, OFF_FS, OFF_BLOCK, OFF_BLOCKS = 0, 4, 8, 12
OFF_ACTIVE, OFF_RESET, OFF_REQ, OFF_ACK = 16, 20, 24, 28
OFF_NEVENTS, OFF_CYCLES, OFF_EV, OFF_BUF = 32, 36, 40, 168
CAP_MAGIC = 0x54504143
CAP_MAX_EVENTS = 32
CPU_HZ = 72_000_000
LIM_KNEE = 24576               # prog limitera wyjscia (src/synth.c)


def find_symbol(elf, name):
    nm = str(NM) if NM.exists() else "arm-none-eabi-nm"
    out = subprocess.run([nm, str(elf)], capture_output=True, text=True, check=True).stdout
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[2] == name:
            return int(parts[0], 16)
    sys.exit(f"Nie znaleziono symbolu '{name}' w {elf} - zbuduj firmware (pio run).")


class OpenOCD:
    def __init__(self):
        exe = OPENOCD if OPENOCD.exists() else OPENOCD.with_suffix("")
        # Log do pliku, nie do potoku: niecztany potok po zapelnieniu blokuje OpenOCD.
        self.log_path = ROOT / ".pio" / "capture_openocd.log"
        self.log_path.parent.mkdir(exist_ok=True)
        self.log = open(self.log_path, "w")
        self.proc = subprocess.Popen(
            [str(exe), "-s", str(OPENOCD_SCRIPTS),
             "-f", "interface/stlink.cfg", "-c", "transport select swd",
             "-f", "target/stm32f1x.cfg",
             "-c", f"tcl port {TCL_PORT}", "-c", "gdb port disabled",
             "-c", "telnet port disabled", "-c", "init"],
            stdout=self.log, stderr=subprocess.STDOUT)
        deadline = time.time() + 10
        while True:
            try:
                self.sock = socket.create_connection(("127.0.0.1", TCL_PORT), timeout=5)
                break
            except OSError:
                if self.proc.poll() is not None:
                    self.log.close()
                    sys.exit("OpenOCD sie nie uruchomil:\n" + self.log_path.read_text())
                if time.time() > deadline:
                    self.close()
                    sys.exit("Brak polaczenia z OpenOCD (port TCL).")
                time.sleep(0.2)

    def cmd(self, c):
        self.sock.sendall(c.encode() + b"\x1a")
        data = b""
        while not data.endswith(b"\x1a"):
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RuntimeError("OpenOCD zamknal polaczenie")
            data += chunk
        return data[:-1].decode()

    def read32(self, addr):
        return int(self.cmd(f"read_memory 0x{addr:08x} 32 1").split()[0], 16)

    def write32(self, addr, value):
        self.cmd(f"write_memory 0x{addr:08x} 32 {{{value}}}")

    def read16s(self, addr, count):
        # Male porcje slow 32-bitowych: wieksze odczyty z dzialajacego celu
        # potrafia zawiesic OpenOCD z ST-Linkiem.
        words, step, n_words = [], 64, (count + 1) // 2
        for i in range(0, n_words, step):
            n = min(step, n_words - i)
            for attempt in range(5):           # pojedyncze bledy SWD przy dlugich zrzutach
                try:
                    got = [int(x, 16) for x in
                           self.cmd(f"read_memory 0x{addr + 4 * i:08x} 32 {n}").split()]
                    if len(got) == n:
                        break
                except ValueError:
                    pass
            else:
                raise RuntimeError(f"Odczyt 0x{addr + 4 * i:08x} nie udal sie 5 razy")
            words += got
        vals = []
        for w in words:
            vals += [w & 0xFFFF, w >> 16]
        return [v - 65536 if v >= 32768 else v for v in vals[:count]]

    def write8(self, addr, values):
        if values:
            self.cmd(f"write_memory 0x{addr:08x} 8 {{{' '.join(map(str, values))}}}")

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.log.close()


def demo_melody():
    """(czas_s, status, d1, d2): arpeggio kazdym ksztaltem fali, akord, A4."""
    ev, t = [], 0.0
    for prog in range(6):
        ev.append((t, 0xC0, prog, 0))
        for n in (60, 64, 67, 72):
            ev += [(t, 0x90, n, 100), (t + 0.13, 0x80, n, 0)]
            t += 0.15
        t += 0.2
    ev.append((t, 0xC0, 0, 0))
    for n in (60, 64, 67):
        ev.append((t, 0x90, n, 90))
    t += 0.8
    for n in (60, 64, 67):
        ev.append((t, 0x80, n, 0))
    t += 0.4
    # A4 = 440 Hz z vibrato wlaczonym w polowie
    ev += [(t, 0xC0, 3, 0), (t, 0x90, 69, 110), (t + 0.6, 0xB0, 1, 127),
           (t + 1.2, 0x80, 69, 0), (t + 1.2, 0xB0, 1, 0)]
    return ev, t + 1.6


def single_note(note, program, seconds):
    return [(0.0, 0xC0, program, 0), (0.0, 0x90, note, 110),
            (seconds, 0x80, note, 0)], seconds + 0.4


def capture(events, seconds, out_path, on_chunk=None):
    """on_chunk(ocd, c): opcjonalnie wywolywane przed zamowieniem porcji c."""
    base = find_symbol(ELF, "cap")
    ocd = OpenOCD()
    try:
        if ocd.read32(base + OFF_MAGIC) != CAP_MAGIC:
            sys.exit("Brak struktury 'cap' w RAM: wgraj aktualny firmware (pio run -t upload).")
        fs = ocd.read32(base + OFF_FS)
        block = ocd.read32(base + OFF_BLOCK)
        blocks = ocd.read32(base + OFF_BLOCKS)
        chunk = block * blocks
        n_chunks = int(seconds * fs / chunk) + 1

        # zdarzenia -> (numer fragmentu, blok we fragmencie)
        per_chunk = {}
        for t, s, d1, d2 in sorted(events, key=lambda e: e[0]):
            b = round(t * fs / block)
            per_chunk.setdefault(b // blocks, []).append((s, d1, d2, b % blocks))
        for c, evs in per_chunk.items():
            if len(evs) > CAP_MAX_EVENTS:
                sys.exit(f"Za duzo zdarzen we fragmencie {c} ({len(evs)} > {CAP_MAX_EVENTS}).")

        ocd.write32(base + OFF_CYCLES, 0)
        ocd.write32(base + OFF_RESET, 1)
        ocd.write32(base + OFF_ACTIVE, 1)
        req = ocd.read32(base + OFF_REQ)
        ocd.write32(base + OFF_ACK, req)

        samples = []
        t0 = time.time()
        for c in range(n_chunks):
            if on_chunk:
                on_chunk(ocd, c)
            evs = per_chunk.get(c, [])
            ocd.write8(base + OFF_EV, [x for e in evs for x in e])
            ocd.write32(base + OFF_NEVENTS, len(evs))
            req = (req + 1) & 0xFFFFFFFF
            ocd.write32(base + OFF_REQ, req)
            deadline = time.time() + 2
            while ocd.read32(base + OFF_ACK) != req:
                if time.time() > deadline:
                    sys.exit("Plytka nie odpowiada (ack). Czy firmware dziala?")
            samples += ocd.read16s(base + OFF_BUF, chunk)
            print(f"\r{(c + 1) * 100 // n_chunks:3d}%", end="", flush=True)
        print()
        cycles = ocd.read32(base + OFF_CYCLES)
        ocd.write32(base + OFF_ACTIVE, 0)
    finally:
        ocd.close()

    samples = samples[: int(seconds * fs)]
    with wave.open(str(out_path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(fs)
        w.writeframes(b"".join(int(s).to_bytes(2, "little", signed=True) for s in samples))

    budget = CPU_HZ * block // fs
    peak = max(abs(s) for s in samples) if samples else 0
    print(f"Zapisano {out_path} ({len(samples) / fs:.2f} s, {fs} Hz, "
          f"zrzut trwal {time.time() - t0:.1f} s)")
    print(f"Szczyt: {peak} ({peak / 327.67:.0f}% skali)")
    print(f"Koszt bloku: max {cycles} cykli z {budget} ({cycles * 100 / budget:.1f}% CPU)")
    return samples, fs, cycles * 100 / budget


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-o", "--out", default=str(ROOT / "capture.wav"))
    ap.add_argument("--note", type=int, help="zagraj jedna nute (0-127) zamiast melodii demo")
    ap.add_argument("--program", type=int, default=0, help="ksztalt fali dla --note (0-5)")
    ap.add_argument("--seconds", type=float, default=1.0, help="dlugosc nuty dla --note")
    ap.add_argument("--play", action="store_true", help="odtworz plik po zapisaniu (Windows)")
    a = ap.parse_args()

    events, seconds = (single_note(a.note, a.program, a.seconds) if a.note is not None
                       else demo_melody())
    capture(events, seconds, Path(a.out))

    if a.play:
        import winsound
        winsound.PlaySound(a.out, winsound.SND_FILENAME)


if __name__ == "__main__":
    main()
