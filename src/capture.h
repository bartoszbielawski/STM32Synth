#pragma once
#include <stdint.h>
#include "synth.h"

// Zrzut probek przez SWD (ST-Link + OpenOCD), bez zadnego wyjscia audio.
//
// Komputer (tools/capture.py) wpisuje do skrzynki `cap` zdarzenia MIDI
// i prosi o kolejny fragment; przerwanie audio renderuje fragment do RAM
// (szybciej niz w czasie rzeczywistym), a komputer go odczytuje.
// Czas jest wiec "wirtualny": liczony w blokach, a nie w milisekundach,
// i nie zalezy od szybkosci ST-Linka.

#define CAP_MAGIC      0x54504143u    // "CAPT"
#define CAP_BLOCKS     32             // blokow na fragment (32 * 64 = 2048 probek)
#define CAP_MAX_EVENTS 32
#define CAP_PER_IRQ    4              // ile blokow renderowac w jednym przerwaniu

typedef struct {
    uint32_t          magic;
    uint32_t          sample_rate;
    uint32_t          block;          // probek na blok
    uint32_t          blocks;         // blokow na fragment
    volatile uint32_t active;         // host: 1 = tryb zrzutu (wyjscie PWM milczy)
    volatile uint32_t reset;          // host: 1 = synth_init przed fragmentem
    volatile uint32_t req;            // host zwieksza, zeby zamowic fragment
    volatile uint32_t ack;            // urzadzenie: = req, gdy fragment gotowy
    volatile uint32_t nevents;
    volatile uint32_t cycles_max;     // najwiekszy koszt jednego bloku (cykle CPU)
    volatile uint8_t  ev[CAP_MAX_EVENTS][4];   // status, d1, d2, numer bloku we fragmencie
    int16_t           buf[CAP_BLOCKS * SYNTH_BLOCK];
} capture_t;

extern capture_t cap;

void capture_init(void);

// Wywolywane z przerwania audio; zwraca 1, jesli trwa tryb zrzutu.
int capture_service(void);
