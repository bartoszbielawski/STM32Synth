#!/usr/bin/env python3
"""Pomiar zuzycia RAM i maksymalnej glebokosci stosu na plytce (przez SWD).

    python tools/stack_usage.py          # obciazenie: zrzut z 6 glosami + filtrem
    python tools/stack_usage.py --usb    # dodatkowo granie przez USB MIDI

1. Zatrzymuje procesor i zamalowuje wolny RAM (od konca .bss do stosu) wzorem.
2. Wznawia program i obciaza go: zrzut z 6 glosami i filtrem (przerwanie audio),
   z --usb rownolegle granie przez USB MIDI (przerwanie USB, kolejka, SysTick).
3. Odczytuje RAM i szuka najnizszego slowa, ktore stos nadpisal.
"""

import ctypes
import io
import sys
import threading
import time
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture as cap  # noqa: E402

USE_USB = "--usb" in sys.argv   # dodatkowe obciazenie przez USB MIDI (wymaga podlaczonego USB)
PATTERN = 0xA5A5C3C3
RAM_END = 0x20005000           # _estack: 20 KB RAM
GUARD = 256                    # nie malujemy tuz pod biezacym SP


def play_usb_midi(stop):
    """Gra akordy i kreci galkami przez USB MIDI, az do ustawienia `stop`."""
    winmm = ctypes.windll.winmm

    class CAPS(ctypes.Structure):
        _fields_ = [("wMid", ctypes.c_ushort), ("wPid", ctypes.c_ushort), ("ver", ctypes.c_uint),
                    ("name", ctypes.c_wchar * 32), ("tech", ctypes.c_ushort), ("voices", ctypes.c_ushort),
                    ("notes", ctypes.c_ushort), ("mask", ctypes.c_ushort), ("support", ctypes.c_uint)]

    # Zatrzymanie procesora rozlacza USB: czekamy, az Windows wykryje urzadzenie ponownie.
    dev, h = None, ctypes.c_void_p()
    deadline = time.time() + 10
    while dev is None and time.time() < deadline and not stop.is_set():
        for i in range(winmm.midiOutGetNumDevs()):
            c = CAPS()
            winmm.midiOutGetDevCapsW(i, ctypes.byref(c), ctypes.sizeof(c))
            if "Chiptune" in c.name and winmm.midiOutOpen(ctypes.byref(h), i, None, None, 0) == 0:
                dev = i
                break
        else:
            time.sleep(0.25)
    if dev is None:
        print("  (brak urzadzenia USB MIDI - pomijam obciazenie USB)")
        return 0
    send = lambda s, a, b: winmm.midiOutShortMsg(h, s | (a << 8) | (b << 16))
    sent = 0
    chords = [(36, 43, 48, 55, 60, 72), (38, 45, 50, 57, 62, 74)]
    while not stop.is_set():
        for ch in chords:
            for n in ch:
                send(0x90, n, 100)
            for v in range(0, 128, 8):           # duzo komunikatow naraz
                send(0xB0, 74, v)
                send(0xB0, 71, v)
                send(0xE0, 0, v)
                sent += 3
            for n in ch:
                send(0x80, n, 0)
            sent += 2 * len(ch)
            time.sleep(0.05)
    send(0xB0, 123, 0)
    winmm.midiOutClose(h)
    return sent


def main():
    ebss = cap.find_symbol(cap.ELF, "_ebss")
    ocd = cap.OpenOCD()
    try:
        ocd.cmd("halt")
        sp = int(ocd.cmd("reg sp").split(":")[-1].split()[0], 16)
        paint_top = (sp - GUARD) & ~3
        start = (ebss + 3) & ~3
        words = (paint_top - start) // 4
        ocd.cmd(f"mww 0x{start:08x} 0x{PATTERN:08x} {words}")
        ocd.cmd("resume")
        print(f"Zamalowano {words * 4} B (0x{start:08x}..0x{paint_top:08x}), SP w chwili zatrzymania 0x{sp:08x}")

        stop = threading.Event()
        res = {}
        t = threading.Thread(target=lambda: res.setdefault("n", play_usb_midi(stop) if USE_USB else 0))
        t.start()
        if USE_USB:
            time.sleep(4.0)                        # ponowna enumeracja, potem sam tor USB -> synth -> PWM
        ev = [(0.0, 0xC0, 5, 0), (0.0, 0xB0, 16, 40), (0.0, 0xB0, 71, 127),
              (0.0, 0xB0, 14, 127), (0.0, 0xB0, 15, 127)]
        ev += [(0.02, 0x90, n, 110) for n in (36, 43, 48, 55, 60, 72)]
        ev += [(1.5, 0x80, n, 0) for n in (36, 43, 48, 55, 60, 72)]
        ocd.close()                                # capture() uruchamia wlasny OpenOCD
        with redirect_stdout(io.StringIO()):
            cap.capture(ev, 2.0, cap.ROOT / ".pio" / "stack_load.wav")
        if USE_USB:
            time.sleep(1.5)                        # znowu granie przez USB
        stop.set()
        t.join()
        if USE_USB:
            print(f"Wyslano {res.get('n', 0)} komunikatow USB MIDI")
        print("Zrobiono zrzut 2 s z 6 glosami + filtrem")

        ocd = cap.OpenOCD()
        ocd.cmd("halt")
        low = None
        addr = start
        while addr < paint_top:
            n = min(64, (paint_top - addr) // 4)
            vals = [int(x, 16) for x in ocd.cmd(f"read_memory 0x{addr:08x} 32 {n}").split()]
            for i, v in enumerate(vals):
                if v != PATTERN:
                    low = addr + 4 * i
                    break
            if low is not None:
                break
            addr += 4 * n
        ocd.cmd("resume")
    finally:
        ocd.close()

    static = ebss - 0x20000000
    stack_used = RAM_END - (low if low is not None else paint_top)
    free = RAM_END - 0x20000000 - static - stack_used
    print()
    print(f"Statycznie (.data + .bss):        {static:6d} B")
    print(f"Stos, maksymalna glebokosc:       {stack_used:6d} B  (najnizszy adres 0x{low or paint_top:08x})")
    print(f"Nigdy nieuzyty RAM:               {free:6d} B  z {RAM_END - 0x20000000} B")


if __name__ == "__main__":
    main()
