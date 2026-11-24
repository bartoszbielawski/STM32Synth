#pragma once
#include <stdint.h>

// Kolejka komunikatow MIDI: wielu producentow (przerwanie USB, petla glowna),
// jeden konsument (przerwanie audio, ktore przed renderowaniem bloku
// przekazuje komunikaty do syntezatora). Dzieki temu stan syntezatora
// modyfikuje tylko jeden kontekst i nie ma wyscigow.

typedef struct {
    uint8_t status, d1, d2;
} midi_msg_t;

void mq_push(uint8_t status, uint8_t d1, uint8_t d2);
int  mq_pop(midi_msg_t *m);   // 1 = pobrano komunikat, 0 = pusto
