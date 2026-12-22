#pragma once
#include <stdint.h>

// Kolejka komunikatow MIDI: wielu producentow (przerwania USB i UART, petla glowna),
// jeden konsument (przerwanie audio, ktore przed renderowaniem bloku
// przekazuje komunikaty do syntezatora). Dzieki temu stan syntezatora
// modyfikuje tylko jeden kontekst i nie ma wyscigow.

typedef struct {
    uint8_t status, d1, d2;
} midi_msg_t;

void mq_push(uint8_t status, uint8_t d1, uint8_t d2);
int  mq_pop(midi_msg_t *m);   // 1 = pobrano komunikat, 0 = pusto
unsigned mq_free(void);       // ile komunikatow jeszcze sie zmiesci

// Wewnetrzny komunikat "zrodlo MIDI zniknelo": zwolnij pedal i nuty na kanalach
// z maski (d1 = kanaly 1-8, d2 = 9-16). Status F4 jest w MIDI niezdefiniowany,
// a wejscia nie przepuszczaja go z zewnatrz.
#define MQ_RELEASE 0xF4u
void mq_push_release(uint16_t channels);
