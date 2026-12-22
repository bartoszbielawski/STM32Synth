// STM32 Chiptune: syntezator USB MIDI na STM32F103C8 (Blue Pill).
//
// PA8  -> wyjscie audio (PWM, przez filtr RC)
// PA10 <- wejscie MIDI DIN (USART1 RX, przez optoizolator)
// PA11/PA12 -> USB
// PC13 -> dioda LED (aktywna stanem niskim)

#include "stm32f1xx.h"
#include "audio_out.h"
#include "board.h"
#include "midi_queue.h"
#include "midi_din.h"
#include "usb_midi.h"

static volatile uint32_t ms_ticks;

void SysTick_Handler(void) { ms_ticks++; }

uint32_t millis(void) { return ms_ticks; }

void delay_ms(uint32_t ms)
{
    uint32_t t0 = ms_ticks;
    while (ms_ticks - t0 < ms)
        __WFI();
}

static void led(int on)
{
    GPIOC->BSRR = on ? (1u << (13 + 16)) : (1u << 13);   // aktywna stanem niskim
}

static void fatal_blink(void)
{
    // brak kwarcu 8 MHz: szybkie miganie na zegarze HSI
    for (;;) {
        GPIOC->ODR ^= 1u << 13;
        for (volatile uint32_t i = 0; i < 100000; i++) {}
    }
}

// HSE 8 MHz -> PLL x9 = 72 MHz; APB1 36 MHz, APB2 72 MHz; USB 48 MHz (/1.5)
static void clock_init(void)
{
    RCC->CR |= RCC_CR_HSEON;
    for (uint32_t t = 0; !(RCC->CR & RCC_CR_HSERDY); t++)
        if (t > 500000)
            fatal_blink();

    FLASH->ACR = FLASH_ACR_PRFTBE | 2u;          // 2 cykle oczekiwania dla 72 MHz
    RCC->CFGR  = RCC_CFGR_PLLSRC | RCC_CFGR_PLLMULL9 | RCC_CFGR_PPRE1_DIV2;
    RCC->CR   |= RCC_CR_PLLON;
    while (!(RCC->CR & RCC_CR_PLLRDY)) {}
    RCC->CFGR |= RCC_CFGR_SW_PLL;
    while ((RCC->CFGR & RCC_CFGR_SWS) != RCC_CFGR_SWS_PLL) {}

    SystemCoreClock = 72000000u;
}

// Krotka melodyjka po starcie: sprawdza tor audio bez podlaczonego komputera.
typedef struct {
    uint16_t at_ms;
    uint8_t  status, d1, d2;
} event_t;

static const event_t boot_tune[] = {
    {   0, 0xC0,  1,   0 },   // pulse 25%
    {   0, 0x90, 72, 100 }, {  70, 0x80, 72, 0 },
    {  70, 0x90, 76, 100 }, { 140, 0x80, 76, 0 },
    { 140, 0x90, 79, 100 }, { 210, 0x80, 79, 0 },
    { 210, 0x90, 84, 110 }, { 210, 0x90, 72,  80 },
    { 520, 0x80, 84,   0 }, { 520, 0x80, 72,  0 },
    { 900, 0xC0,  0,   0 },   // z powrotem pulse 50%
};

int main(void)
{
    // Bez tego __WFI() wylacza HCLK i ST-Link nie moze sie polaczyc
    // (wgrywanie i zrzut probek przez SWD przestaja dzialac).
    DBGMCU->CR |= DBGMCU_CR_DBG_SLEEP;

    // dioda PC13: wyjscie push-pull 2 MHz
    RCC->APB2ENR |= RCC_APB2ENR_IOPCEN | RCC_APB2ENR_AFIOEN;
    GPIOC->CRH = (GPIOC->CRH & ~(0xFu << 20)) | (0x2u << 20);
    led(0);

    clock_init();
    SysTick_Config(72000u);                      // 1 ms
    NVIC_SetPriority(SysTick_IRQn, 2);

    audio_init();
    usb_midi_init();
    midi_din_init();

    uint32_t start = millis();
    unsigned next  = 0;

    for (;;) {
        uint32_t now = millis();

        midi_din_poll_inject();                  // bajty MIDI wstrzykniete przez SWD (testy)
        midi_din_poll();
        usb_midi_poll();

        if (next < sizeof boot_tune / sizeof boot_tune[0] &&
            now - start >= boot_tune[next].at_ms) {
            const event_t *e = &boot_tune[next++];
            mq_push(e->status, e->d1, e->d2);
            continue;                            // kilka zdarzen w tej samej chwili
        }

        // LED: swieci, gdy gra jakis glos; bez enumeracji USB powolne mruganie
        if (synth_voices_active)
            led(1);
        else
            led(!usb_midi_configured() && (now & 0x200));

        __WFI();
    }
}
