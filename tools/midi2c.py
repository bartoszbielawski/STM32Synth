#!/usr/bin/env python3
"""Konwerter plikow .mid na utwory we flashu (src/songs.c).

    python tools/midi2c.py            # generuje src/songs.c ze wszystkich SONGS
    python tools/midi2c.py --info     # tylko statystyki plikow (kanaly, polifonia)

Z pliku brane sa tylko nuty (i pedal sustain), reszta brzmienia (programy,
glosnosci, efekty) pochodzi z konfiguracji SONGS ponizej. Czas jest
kwantowany do blokow syntezatora (64 probki = 1.33 ms).

Format danych utworu (bajty):
    delta   varint (7 bitow na bajt, najstarszy bit = ciag dalszy), w blokach
    status  bajt statusu MIDI (0x80..0xEF)
    d1, d2  dane; 0xC0 ma tylko d1
Koniec utworu: status 0xFF.
"""

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIDI_DIR = ROOT / "midi"
OUT_C = ROOT / "src" / "songs.c"

FS = 72_000_000 / 750 / 2   # = 48000, jak AUDIO_SAMPLE_RATE w src/audio_out.h
BLOCK = 64
MAX_VOICES = 8


# ---------------------------------------------------------------------------
# Parser SMF (format 0 i 1)
def read_varlen(d, i):
    v = 0
    while True:
        b = d[i]
        i += 1
        v = (v << 7) | (b & 0x7F)
        if not b & 0x80:
            return v, i


def parse_smf(path):
    """Zwraca (ppq, zdarzenia) gdzie zdarzenie = (tick, track, typ, dane)."""
    d = Path(path).read_bytes()
    if d[:4] != b"MThd":
        raise ValueError(f"{path}: to nie jest plik MIDI")
    hlen, fmt, ntrk, div = struct.unpack(">IHHH", d[4:14])
    if div & 0x8000:
        raise ValueError(f"{path}: czas SMPTE nieobslugiwany")
    i = 8 + hlen
    events = []
    for trk in range(ntrk):
        while d[i:i + 4] != b"MTrk":            # pomin nieznane fragmenty
            i += 8 + struct.unpack(">I", d[i + 4:i + 8])[0]
        tlen = struct.unpack(">I", d[i + 4:i + 8])[0]
        j, end = i + 8, i + 8 + tlen
        tick, running = 0, 0
        while j < end:
            dt, j = read_varlen(d, j)
            tick += dt
            st = d[j]
            if st == 0xFF:
                typ, ln = d[j + 1], 0
                ln, k = read_varlen(d, j + 2)
                events.append((tick, trk, "meta", (typ, d[k:k + ln])))
                j = k + ln
            elif st in (0xF0, 0xF7):
                ln, k = read_varlen(d, j + 1)
                j = k + ln
            else:
                if st & 0x80:
                    running = st
                    j += 1
                else:
                    st = running
                n = 1 if st & 0xF0 in (0xC0, 0xD0) else 2
                data = tuple(d[j:j + n])
                j += n
                events.append((tick, trk, "midi", (st,) + data))
        i = end
    events.sort(key=lambda e: (e[0], 0 if e[2] == "meta" else 1))
    return div, events


def to_seconds(ppq, events):
    """Mapa temp -> lista (sekundy, track, status, d1, d2) dla komunikatow MIDI."""
    out = []
    tempo, last_tick, t = 500000, 0, 0.0
    for tick, trk, kind, data in events:
        t += (tick - last_tick) * tempo / ppq / 1e6
        last_tick = tick
        if kind == "meta":
            if data[0] == 0x51:
                tempo = int.from_bytes(data[1], "big")
        else:
            st = data[0]
            d1 = data[1] if len(data) > 1 else 0
            d2 = data[2] if len(data) > 2 else 0
            out.append((t, trk, st, d1, d2))
    return out


def notes_of(msgs):
    """Pary nut: (start, koniec, kanal, track, nuta, velocity)."""
    on, notes = {}, []
    for t, trk, st, d1, d2 in msgs:
        typ, ch = st & 0xF0, st & 0x0F
        key = (trk, ch, d1)
        if typ == 0x90 and d2:
            if key in on:                          # ponowne uderzenie bez note off
                s, v = on.pop(key)
                notes.append((s, t, ch, trk, d1, v))
            on[key] = (t, d2)
        elif typ == 0x80 or (typ == 0x90 and not d2):
            if key in on:
                s, v = on.pop(key)
                notes.append((s, t, ch, trk, d1, v))
    return sorted(notes)


def polyphony(notes, release=0.0):
    pts = []
    for s, e, *_ in notes:
        pts += [(s, 1), (e + release, -1)]
    pts.sort(key=lambda p: (p[0], p[1]))
    cur = peak = 0
    over = 0.0
    last = 0.0
    for t, d in pts:
        if cur > MAX_VOICES:
            over += t - last
        last = t
        cur += d
        peak = max(peak, cur)
    return peak, over


def info(path):
    ppq, ev = parse_smf(path)
    msgs = to_seconds(ppq, ev)
    notes = notes_of(msgs)
    dur = max(e for _, e, *_ in notes) if notes else 0
    tracks = sorted({(n[3], n[2]) for n in notes})
    progs = sorted({(t, st & 15, d1) for _, t, st, d1, _ in msgs if st & 0xF0 == 0xC0})
    peak, over = polyphony(notes)
    print(f"{path.name}: {dur:.1f} s, {len(notes)} nut, polifonia max {peak} "
          f"(ponad {MAX_VOICES}: {over:.2f} s), track/kanal {tracks}, programy {progs}")
    return notes, dur


# ---------------------------------------------------------------------------
# Utwory do wbudowania. 'parts' mapuje track (lub None = wszystkie) na kanal
# syntezatora i jego brzmienie; 'split' dzieli nuty na dwie partie wedlug
# wysokosci (prawa / lewa reka), gdy plik ma wszystko w jednej sciezce.
SONGS = [
    dict(name="minuet", file="minuet_g.mid", title="Petzold: Menuet G-dur",
         split=None, speed=1.0,
         chans={0: dict(prog=1, vol=105, rel=35, vib=0), 2: dict(prog=3, vol=115, rel=30)},
         fx=dict(echo=(70, 35, 30), chorus=(40, 25))),
    dict(name="invention1", file="invention1.mid", title="Bach: Inwencja nr 1 C-dur",
         split=None, speed=1.0,
         chans={0: dict(prog=2, vol=100, rel=30), 2: dict(prog=1, vol=100, rel=30)},
         fx=dict(echo=(60, 30, 25), chorus=(35, 20))),
    dict(name="gymnopedie1", file="gymnopedie1.mid", title="Satie: Gymnopedie nr 1",
         split=None, speed=1.0,
         chans={0: dict(prog=3, vol=118, rel=60, vib=12), 2: dict(prog=0, vol=72, rel=60)},
         fx=dict(echo=(110, 55, 45), chorus=(70, 15))),
    dict(name="entertainer", file="entertainer.mid", title="Joplin: The Entertainer",
         split=None, speed=1.0,
         chans={0: dict(prog=1, vol=92, rel=22), 2: dict(prog=3, vol=110, rel=22)},
         fx=dict(echo=(40, 20, 18), chorus=(30, 30))),
    dict(name="maple", file="maple.mid", title="Joplin: Maple Leaf Rag",
         split=None, speed=1.0,
         chans={0: dict(prog=1, vol=92, rel=22), 2: dict(prog=3, vol=110, rel=22)},
         fx=dict(echo=(40, 20, 18), chorus=(30, 30))),
]


def assign_parts(song, notes):
    """Kazdej nucie przypisuje kanal syntezatora (0 = melodia, 2 = bas)."""
    tracks = sorted({n[3] for n in notes})
    out = []
    if len(tracks) >= 2 and not song.get("split"):
        # najwyzszy sredni track -> kanal 0, reszta -> kanal 2
        avg = {t: sum(n[4] for n in notes if n[3] == t) / sum(1 for n in notes if n[3] == t)
               for t in tracks}
        top = max(tracks, key=lambda t: avg[t])
        for s, e, ch, trk, note, vel in notes:
            out.append((s, e, 0 if trk == top else 2, note, vel))
    else:
        sp = song.get("split") or 60
        for s, e, ch, trk, note, vel in notes:
            out.append((s, e, 0 if note >= sp else 2, note, vel))
    return out


def encode(song):
    path = MIDI_DIR / song["file"]
    ppq, ev = parse_smf(path)
    notes = notes_of(to_seconds(ppq, ev))
    parts = assign_parts(song, notes)
    k = 1.0 / song.get("speed", 1.0)

    blk = FS / BLOCK
    evs = []                                    # (blok, priorytet, status, d1, d2)

    # stan poczatkowy: wszystko wyczyszczone, efekty wg konfiguracji
    for ch in range(16):
        evs += [(0, 0, 0xB0 | ch, 123, 0), (0, 0, 0xB0 | ch, 121, 0)]
    for cc in (88, 89, 91, 93, 15, 16):
        evs.append((0, 0, 0xB0, cc, 0))
    for ch, c in song["chans"].items():
        evs += [(0, 0, 0xC0 | ch, c["prog"], 0),
                (0, 0, 0xB0 | ch, 7, round(c["vol"] * 0.85)),   # zapas na sumowanie glosow
                (0, 0, 0xB0 | ch, 72, c.get("rel", 30)),
                (0, 0, 0xB0 | ch, 73, 0),
                (0, 0, 0xB0 | ch, 79, 110),
                (0, 0, 0xB0 | ch, 65, 0),
                (0, 0, 0xB0 | ch, 1, c.get("vib", 0))]
    fx = song.get("fx", {})
    if "echo" in fx:
        tm, fb, mix = fx["echo"]
        evs += [(0, 0, 0xB0, 85, tm), (0, 0, 0xB0, 86, fb), (0, 0, 0xB0, 91, mix)]
    if "chorus" in fx:
        depth, rate = fx["chorus"]
        evs += [(0, 0, 0xB0, 93, depth), (0, 0, 0xB0, 87, rate)]

    t0 = min(s for s, *_ in parts)
    for s, e, ch, note, vel in parts:
        b0 = 1 + round((s - t0) * k * blk)
        b1 = max(b0 + 1, 1 + round((e - t0) * k * blk) - 1)
        evs.append((b0, 2, 0x90 | ch, note, max(1, vel)))
        evs.append((b1, 1, 0x80 | ch, note, 0))   # note off przed note on w tym samym bloku
    evs.sort(key=lambda x: (x[0], x[1]))

    data, last = bytearray(), 0
    for b, _, st, d1, d2 in evs:
        dt = b - last
        last = b
        var = [dt & 0x7F]
        dt >>= 7
        while dt:
            var.insert(0, 0x80 | (dt & 0x7F))
            dt >>= 7
        data += bytes(var)
        if st & 0xF0 == 0x80:                    # note off -> note on z velocity 0
            data += bytes((0x90 | (st & 15), d1, 0))
        elif st & 0xF0 == 0xC0:
            data += bytes((st, d1))
        else:
            data += bytes((st, d1, d2))
    data += b"\x00\xff"
    seconds = last / blk
    peak, over = polyphony([(s, e) for s, e, *_ in parts])
    return bytes(data), seconds, len(parts), peak, over


def generate():
    lines = [
        "// Wygenerowane przez tools/midi2c.py - nie edytowac recznie.",
        "// Zrodla: Mutopia Project (mutopiaproject.org). Petzold, Satie, Joplin:",
        "// domena publiczna. Bach, Inwencja nr 1: sklad MIDI na licencji",
        "// CC BY-SA 3.0 (Mutopia Project).",
        "",
        '#include "songs.h"',
        "",
    ]
    table = []
    total = 0
    for i, song in enumerate(SONGS):
        data, sec, n, peak, over = encode(song)
        total += len(data)
        print(f"{i}: {song['name']:12s} {sec:6.1f} s  {n:5d} nut  {len(data):6d} B  "
              f"polifonia {peak} (ponad {MAX_VOICES}: {over:.2f} s)")
        lines.append(f"// {song['title']} ({sec:.1f} s, {n} nut)")
        lines.append(f"static const uint8_t song_{song['name']}[{len(data)}] = {{")
        for k in range(0, len(data), 20):
            lines.append("    " + ", ".join(f"0x{b:02x}" for b in data[k:k + 20]) + ",")
        lines.append("};")
        lines.append("")
        table.append(f'    {{ "{song["title"]}", song_{song["name"]}, {round(sec * FS / BLOCK)}u }},')
    lines.append("const song_t songs[] = {")
    lines += table
    lines.append("};")
    lines.append("const unsigned songs_count = sizeof songs / sizeof songs[0];")
    OUT_C.write_text("\n".join(lines) + "\n", encoding="ascii")
    print(f"Razem {total} B -> {OUT_C.relative_to(ROOT)}")


if __name__ == "__main__":
    if "--info" in sys.argv:
        for p in sorted(MIDI_DIR.glob("*.mid")):
            info(p)
    else:
        generate()
