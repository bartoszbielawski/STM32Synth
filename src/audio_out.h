#pragma once
#include <stdint.h>
#include "synth.h"

// Wyjscie audio: PWM na PA8 (TIM1_CH1), probki podaje DMA1 kanal 5
// wyzwalany zdarzeniem update TIM1, bufor kolowy z przerwaniami half/complete.
//
// PWM: okres 750 taktow (750 poziomow, ~9.55 bitu), 72 MHz / 750 = 96 kHz nosnej.
// Licznik powtorzen TIM1 (RCR=1) generuje update co 2 okresy PWM
// -> probkowanie dokladnie 48000 Hz, jak mikser Windows (bez przeliczania).

#define AUDIO_PWM_PERIOD 750u
#define AUDIO_PWM_RCR    1

#define AUDIO_SAMPLE_RATE (72000000u / AUDIO_PWM_PERIOD / (AUDIO_PWM_RCR + 1u))

void audio_init(void);

// Statystyki obciazenia (cykle CPU na blok), do podgladu w debuggerze.
extern volatile uint32_t audio_cycles_last, audio_cycles_max;
#define AUDIO_CYCLES_BUDGET ((72000000u / AUDIO_SAMPLE_RATE) * SYNTH_BLOCK)
