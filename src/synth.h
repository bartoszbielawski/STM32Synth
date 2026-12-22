#pragma once
#include <stdint.h>

// Silnik syntezatora: czyste C bez zaleznosci od sprzetu, wiec mozna go
// tez skompilowac na PC (tools/host_test.py uruchamia tak testy bez plytki).

#define SYNTH_VOICES 8    // polifonia (wspolna dla wszystkich 16 kanalow MIDI)
#define SYNTH_BLOCK  64   // probek na blok; parametry sterujace liczone raz na blok

void synth_init(uint32_t sample_rate_hz);

// Jeden komunikat MIDI. Kazdy z 16 kanalow ma wlasne brzmienie (wielobarwnosc),
// kanal 10 to perkusja. Wywolywac tylko z tego samego kontekstu co synth_render().
void synth_midi(uint8_t status, uint8_t d1, uint8_t d2);

// Renderuje n probek mono int16 (n dowolne, wewnetrznie dzielone na bloki).
void synth_render(int16_t *out, int n);

// Liczba aktywnych glosow (do diody LED); odczyt z dowolnego kontekstu.
extern volatile uint8_t synth_voices_active;
