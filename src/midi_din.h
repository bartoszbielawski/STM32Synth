#pragma once
#include <stdint.h>

// Klasyczne wejscie MIDI (DIN-5) przez optoizolator na PA10 (USART1 RX, 31250 b/s).
// Komunikaty trafiaja do tej samej kolejki co MIDI z USB.

void midi_din_init(void);

// Parser strumienia bajtow MIDI: running status, komunikaty czasu rzeczywistego
// wtracone w srodek innych, pomijanie SysEx. Wywolywac z jednego kontekstu
// naraz (normalnie z przerwania USART1).
void midi_din_byte(uint8_t b);

// Z petli glownej: gdy nadajnik wysylal Active Sensing (FE) i zamilkl na ponad
// 330 ms (np. wyjety kabel), zwalnia nuty zagrane przez DIN.
void midi_din_poll(void);

// Wstrzykiwanie bajtow przez SWD (testy bez sprzetu): zapisz bajty do buf,
// potem len; petla glowna przepuszcza je przez parser i zeruje len.
typedef struct {
    uint32_t          magic;    // 'DINJ'
    volatile uint32_t len;
    uint8_t           buf[56];
} din_inject_t;

extern din_inject_t din_inject;
void midi_din_poll_inject(void);
