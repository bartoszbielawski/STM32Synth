#include "stm32f1xx.h"
#include "audio_out.h"
#include "capture.h"
#include "midi_queue.h"
#include "player.h"
#include "usb_midi.h"
#include "synth.h"

#define HALF     SYNTH_BLOCK
#define PWM_TOP  (AUDIO_PWM_PERIOD - 1u)
#define PWM_MID  (AUDIO_PWM_PERIOD / 2u)

static uint16_t dma_buf[2 * HALF];

volatile uint32_t audio_cycles_last, audio_cycles_max;

void audio_init(void)
{
    RCC->APB2ENR |= RCC_APB2ENR_IOPAEN | RCC_APB2ENR_TIM1EN;
    RCC->AHBENR  |= RCC_AHBENR_DMA1EN;

    // Licznik cykli do pomiaru obciazenia
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CYCCNT = 0;
    DWT->CTRL  |= DWT_CTRL_CYCCNTENA_Msk;

    synth_init(AUDIO_SAMPLE_RATE);
    capture_init();

    for (unsigned i = 0; i < 2 * HALF; i++)
        dma_buf[i] = PWM_MID;

    // PA8: wyjscie alternatywne push-pull, 50 MHz (CNF=10, MODE=11)
    GPIOA->CRH = (GPIOA->CRH & ~(0xFu << 0)) | (0xBu << 0);

    // DMA1 kanal 5 = TIM1_UP: pamiec -> TIM1->CCR1, 16 bit, kolowo
    DMA1_Channel5->CCR   = 0;
    DMA1_Channel5->CPAR  = (uint32_t)&TIM1->CCR1;
    DMA1_Channel5->CMAR  = (uint32_t)dma_buf;
    DMA1_Channel5->CNDTR = 2 * HALF;
    DMA1->IFCR = DMA_IFCR_CGIF5;
    DMA1_Channel5->CCR = DMA_CCR_PL_1                  // priorytet wysoki
                       | DMA_CCR_MSIZE_0 | DMA_CCR_PSIZE_0
                       | DMA_CCR_MINC | DMA_CCR_CIRC | DMA_CCR_DIR
                       | DMA_CCR_HTIE | DMA_CCR_TCIE;
    // Nizej niz USB: to przerwanie trwa do ~0.9 ms, a USB musi odebrac kazdy
    // SETUP od razu (patrz usb_midi_init). USB zajmuje tylko kilka us.
    NVIC_SetPriority(DMA1_Channel5_IRQn, 2);
    NVIC_EnableIRQ(DMA1_Channel5_IRQn);
    DMA1_Channel5->CCR |= DMA_CCR_EN;

    // TIM1: PWM1 na CH1, preload CCR1, update co (RCR+1) okresow
    TIM1->CR1   = 0;
    TIM1->PSC   = 0;
    TIM1->ARR   = PWM_TOP;
    TIM1->RCR   = AUDIO_PWM_RCR;
    TIM1->CCR1  = PWM_MID;
    TIM1->CCMR1 = TIM_CCMR1_OC1M_2 | TIM_CCMR1_OC1M_1 | TIM_CCMR1_OC1PE;
    TIM1->CCER  = TIM_CCER_CC1E;
    TIM1->BDTR  = TIM_BDTR_MOE;     // TIM1 to timer zaawansowany: bez MOE wyjscie milczy
    TIM1->CR1   = TIM_CR1_ARPE;
    TIM1->EGR   = TIM_EGR_UG;       // zaladuj PSC/ARR/RCR
    TIM1->SR    = 0;
    TIM1->DIER  = TIM_DIER_UDE;     // update -> zadanie DMA
    TIM1->CR1  |= TIM_CR1_CEN;
}

// Wywolywane co HALF probek (~1.33 ms): DMA gra jedna polowe bufora,
// a my liczymy druga.
void DMA1_Channel5_IRQHandler(void)
{
    uint32_t  isr = DMA1->ISR;
    uint16_t *dst;

    DMA1->IFCR = DMA_IFCR_CGIF5;
    if (isr & DMA_ISR_TCIF5)
        dst = &dma_buf[HALF];       // skonczyla sie druga polowa
    else if (isr & DMA_ISR_HTIF5)
        dst = &dma_buf[0];          // skonczyla sie pierwsza polowa
    else
        return;

    uint32_t   t0 = DWT->CYCCNT;
    midi_msg_t m;

    if (capture_service()) {
        // tryb zrzutu przez SWD: wyjscie milczy; MIDI z USB/DIN trafia do
        // syntezatora miedzy porcjami zrzutu (testy wejscia MIDI)
        while (mq_pop(&m))
            midi_in(m.status, m.d1, m.d2);
        for (unsigned i = 0; i < HALF; i++)
            dst[i] = PWM_MID;
        return;
    }

    while (mq_pop(&m))
        midi_in(m.status, m.d1, m.d2);
    player_block();

    int16_t pcm[HALF];
    synth_render(pcm, HALF);
    usb_audio_write(pcm, HALF);
    for (unsigned i = 0; i < HALF; i++)
        dst[i] = (uint16_t)(((uint32_t)((int32_t)pcm[i] + 32768) * AUDIO_PWM_PERIOD) >> 16);

    uint32_t dt = DWT->CYCCNT - t0;
    audio_cycles_last = dt;
    if (dt > audio_cycles_max)
        audio_cycles_max = dt;
}
