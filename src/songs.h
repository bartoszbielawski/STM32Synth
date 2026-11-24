#pragma once
#include <stdint.h>

// Utwory we flashu, generowane przez tools/midi2c.py do songs.c.
typedef struct {
    const char    *title;
    const uint8_t *data;     // zdarzenia: delta (varint, bloki), status, d1[, d2]; koniec 0xFF
    uint32_t       blocks;   // dlugosc w blokach syntezatora
} song_t;

extern const song_t   songs[];
extern const unsigned songs_count;
