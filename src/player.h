#pragma once
#include <stdint.h>

// Odtwarzacz utworow z flasha. Sterowany standardowymi komunikatami MIDI:
//   F3 nn  Song Select   - wybor utworu (0..songs_count-1)
//   FA     Start         - gra wybrany utwor od poczatku
//   FB     Continue      - wznawia po Stop
//   FC     Stop          - zatrzymuje i wycisza
// Po koncu utworu odtwarzacz staje (jak sekwencer); po starcie nic nie gra
// samo, czeka na Start.
// Wszystkie funkcje wywolywac z kontekstu renderowania (przerwanie audio).

void player_block(void);                 // raz na blok SYNTH_BLOCK, przed renderem
void player_stop(void);

// Wejscie MIDI calego urzadzenia: systemowe do odtwarzacza, reszta do syntezatora.
void midi_in(uint8_t status, uint8_t d1, uint8_t d2);

extern volatile uint8_t player_song;     // numer biezacego utworu (do podgladu)
extern volatile uint8_t player_playing;
