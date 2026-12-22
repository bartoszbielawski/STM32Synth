// Syntezator jako biblioteka na PC dla tools/host_test.py. Odtwarza kolejnosc
// zdarzen z przerwania audio i trybu zrzutu; czas plynie z liczba blokow.
#include "stm32f1xx.h"
#include "midi_din.h"
#include "midi_queue.h"
#include "player.h"
#include "synth.h"

usart_stub_t usart1_stub;
rcc_stub_t   rcc_stub;
gpio_stub_t  gpioa_stub;

static uint32_t fs, samples;

uint32_t millis(void) { return (uint32_t)((uint64_t)samples * 1000u / fs); }

void host_init(uint32_t rate)
{
    midi_msg_t m;
    fs = rate;
    samples = 0;
    while (mq_pop(&m)) {}
    player_stop();
    synth_init(fs);
}

void host_din(const uint8_t *b, unsigned n)
{
    while (n--)
        midi_din_byte(*b++);
}

// Jeden blok: kolejka MIDI, zdarzenia (status, d1, d2), odtwarzacz, render
void host_block(int16_t *out, const uint8_t *ev, unsigned nev)
{
    midi_msg_t m;
    midi_din_poll();
    while (mq_pop(&m))
        midi_in(m.status, m.d1, m.d2);
    for (unsigned i = 0; i < nev; i++)
        midi_in(ev[3 * i], ev[3 * i + 1], ev[3 * i + 2]);
    player_block();
    synth_render(out, SYNTH_BLOCK);
    samples += SYNTH_BLOCK;
}
