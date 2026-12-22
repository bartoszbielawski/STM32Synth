#include "stm32f1xx.h"
#include "midi_din.h"
#include "board.h"
#include "midi_queue.h"

#define MIDI_BAUD 31250u
#define SENSE_MS  330u    // nadajnik powtarza Active Sensing co najwyzej 300 ms

din_inject_t din_inject = { .magic = 0x4A4E4944u };   // "DINJ"

static uint8_t running;   // biezacy status (0 = brak)
static uint8_t need;      // ile bajtow danych ma ten komunikat
static uint8_t have;      // ile juz przyszlo
static uint8_t d0;        // pierwszy bajt danych
static uint8_t sysex;     // jestesmy w srodku SysEx

static uint32_t last_rx;  // czas ostatniego bajtu (ms)
static uint8_t  sensing;  // nadajnik wysyla Active Sensing
static uint16_t used;     // kanaly, na ktorych cos przyszlo

static void emit(uint8_t d1, uint8_t d2)
{
    if (running < 0xF0)
        used |= (uint16_t)(1u << (running & 0x0F));
    mq_push(running, d1, d2);
}

void midi_din_byte(uint8_t b)
{
    last_rx = millis();
    if (b >= 0xF8) {                       // czas rzeczywisty: nie rusza running status
        if (b == 0xFA || b == 0xFB || b == 0xFC)
            mq_push(b, 0, 0);              // Start / Continue / Stop
        else if (b == 0xFE)
            sensing = 1;                   // od teraz cisza oznacza zerwane polaczenie
        return;                            // zegar itp. pomijamy
    }

    if (b & 0x80) {                        // bajt statusu
        sysex = (b == 0xF0);
        have  = 0;
        if (b < 0xF0) {
            running = b;
            need    = ((b & 0xE0) == 0xC0) ? 1 : 2;   // 0xC0 i 0xD0 maja 1 bajt
        } else if (b == 0xF1 || b == 0xF3) {
            running = b;                   // MTC quarter frame, Song Select
            need    = 1;
        } else if (b == 0xF2) {
            running = b;                   // Song Position Pointer
            need    = 2;
        } else {
            running = 0;                   // F0, F4..F7: bez danych dla nas
        }
        return;
    }

    if (sysex || !running)                 // dane SysEx albo bez statusu
        return;

    if (have == 0) {
        d0   = b;
        have = 1;
        if (need == 2)
            return;
        emit(d0, 0);
    } else {
        emit(d0, b);
    }
    have = 0;
    if (running >= 0xF0)                   // systemowe nie maja running status
        running = 0;
}

void midi_din_init(void)
{
    RCC->APB2ENR |= RCC_APB2ENR_IOPAEN | RCC_APB2ENR_USART1EN;

    // PA10: wejscie z podciaganiem (CNF=10, MODE=00); optoizolator ma wyjscie
    // z otwartym kolektorem, wewnetrzne ~40 kOhm wystarczy, zewnetrzne 1 kOhm lepiej.
    GPIOA->CRH  = (GPIOA->CRH & ~(0xFu << 8)) | (0x8u << 8);
    GPIOA->BSRR = 1u << 10;

    USART1->BRR = 72000000u / MIDI_BAUD;   // APB2 = 72 MHz -> 2304, dokladnie 31250
    USART1->CR1 = USART_CR1_UE | USART_CR1_RE | USART_CR1_RXNEIE;

    // Najwyzszy priorytet: obsluga bajtu trwa ulamek mikrosekundy, a renderowanie
    // bloku audio (priorytet 2) trwa dluzej niz 3 bajty MIDI (320 us na bajt),
    // wiec przy nizszym priorytecie gubilibysmy bajty (overrun).
    NVIC_SetPriority(USART1_IRQn, 0);
    NVIC_EnableIRQ(USART1_IRQn);
}

void USART1_IRQHandler(void)
{
    uint32_t sr = USART1->SR;
    if (sr & (USART_SR_RXNE | USART_SR_ORE | USART_SR_FE | USART_SR_NE)) {
        uint8_t b = (uint8_t)USART1->DR;   // odczyt SR, potem DR kasuje flagi bledow
        if (!(sr & (USART_SR_FE | USART_SR_NE)))
            midi_din_byte(b);
    }
}

void midi_din_poll(void)
{
    __disable_irq();                       // < 1 us; samego UART nie, bo audio mogloby wejsc w srodek
    if (sensing && millis() - last_rx > SENSE_MS) {
        sensing = 0;
        running = have = sysex = 0;
        mq_push_release(used);
        used = 0;
    }
    __enable_irq();
}

void midi_din_poll_inject(void)
{
    uint32_t n = din_inject.len;
    if (!n)
        return;
    if (n > sizeof din_inject.buf)
        n = sizeof din_inject.buf;
    NVIC_DisableIRQ(USART1_IRQn);          // parser ma jeden stan: nie mieszac z UART
    for (uint32_t i = 0; i < n; i++)
        midi_din_byte(din_inject.buf[i]);
    NVIC_EnableIRQ(USART1_IRQn);
    din_inject.len = 0;
}
