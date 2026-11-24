#include "stm32f1xx.h"
#include "capture.h"
#include "audio_out.h"
#include "player.h"

capture_t cap;   // w .bss: bufor nie zajmuje miejsca we flashu

static uint32_t next_block;

void capture_init(void)
{
    cap.sample_rate = AUDIO_SAMPLE_RATE;
    cap.block       = SYNTH_BLOCK;
    cap.blocks      = CAP_BLOCKS;
    cap.magic       = CAP_MAGIC;
}

int capture_service(void)
{
    if (!cap.active) {
        next_block = 0;
        return 0;
    }
    if (cap.req == cap.ack)
        return 1;                              // czekamy na zamowienie

    uint32_t nev = cap.nevents;
    if (nev > CAP_MAX_EVENTS)
        nev = CAP_MAX_EVENTS;

    for (int k = 0; k < CAP_PER_IRQ && next_block < CAP_BLOCKS; k++, next_block++) {
        if (next_block == 0 && cap.reset) {
            player_stop();
            synth_init(AUDIO_SAMPLE_RATE);
            cap.reset = 0;
        }
        for (uint32_t e = 0; e < nev; e++)
            if (cap.ev[e][3] == next_block)
                midi_in(cap.ev[e][0], cap.ev[e][1], cap.ev[e][2]);
        uint32_t t0 = DWT->CYCCNT;
        player_block();
        synth_render(&cap.buf[next_block * SYNTH_BLOCK], SYNTH_BLOCK);
        uint32_t dt = DWT->CYCCNT - t0;
        if (dt > cap.cycles_max)
            cap.cycles_max = dt;
    }

    if (next_block == CAP_BLOCKS) {
        next_block = 0;
        cap.ack    = cap.req;
    }
    return 1;
}
