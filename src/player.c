#include "player.h"
#include "midi_queue.h"
#include "songs.h"
#include "synth.h"

volatile uint8_t player_song;
volatile uint8_t player_playing;

static const uint8_t *pos;      // nastepne zdarzenie
static uint32_t       wait;     // ile blokow do niego zostalo
static uint8_t        paused;   // Stop w trakcie utworu (mozna wznowic przez Continue)

static uint32_t varint(void)
{
    uint32_t v = 0;
    uint8_t  b;
    do {
        b = *pos++;
        v = (v << 7) | (b & 0x7F);
    } while (b & 0x80);
    return v;
}

static void all_notes_off(void)
{
    for (uint8_t ch = 0; ch < 16; ch++)
        synth_midi(0xB0 | ch, 123, 0);
}

static void start(void)
{
    pos  = songs[player_song].data;
    wait = varint();
    paused = 0;
    player_playing = 1;
}

void player_stop(void)
{
    if (player_playing) {
        player_playing = 0;
        paused = 1;
        all_notes_off();
    }
}

void player_block(void)
{
    if (!player_playing)
        return;
    while (wait == 0) {
        uint8_t st = *pos++;
        if (st == 0xFF) {                         // koniec utworu: stop jak sekwencer
            player_playing = 0;
            paused = 0;
            return;
        }
        uint8_t d1 = *pos++;
        uint8_t d2 = (st & 0xF0) == 0xC0 ? 0 : *pos++;
        synth_midi(st, d1, d2);
        wait = varint();
    }
    wait--;
}

void midi_in(uint8_t status, uint8_t d1, uint8_t d2)
{
    if (status < 0xF0) {
        synth_midi(status, d1, d2);
        return;
    }
    switch (status) {
    case MQ_RELEASE:                              // zrodlo MIDI zniknelo (kabel, USB)
        for (uint8_t ch = 0; ch < 16; ch++)
            if (((d1 | (unsigned)d2 << 8) >> ch) & 1u) {
                synth_midi(0xB0 | ch, 64, 0);
                synth_midi(0xB0 | ch, 123, 0);
            }
        break;
    case 0xF3:                                    // Song Select
        if (d1 < songs_count)
            player_song = d1;
        break;
    case 0xFA:                                    // Start
        all_notes_off();
        start();
        break;
    case 0xFB:                                    // Continue
        if (paused && !player_playing && pos)
            player_playing = 1;
        paused = 0;
        break;
    case 0xFC:                                    // Stop
        player_stop();
        break;
    }
}
