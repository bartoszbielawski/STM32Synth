#include "midi_queue.h"

#define MQ_SIZE 128u   // potega dwojki

static midi_msg_t        buf[MQ_SIZE];
static volatile uint32_t head;   // zapisuja producenci
static volatile uint32_t tail;   // zapisuje konsument

#if defined(__arm__)
static inline uint32_t irq_save(void)
{
    uint32_t primask;
    __asm volatile("mrs %0, primask\n\tcpsid i" : "=r"(primask)::"memory");
    return primask;
}
static inline void irq_restore(uint32_t primask)
{
    __asm volatile("msr primask, %0" ::"r"(primask) : "memory");
}
#else
static inline uint32_t irq_save(void) { return 0; }
static inline void     irq_restore(uint32_t p) { (void)p; }
#endif

void mq_push(uint8_t status, uint8_t d1, uint8_t d2)
{
    uint32_t p = irq_save();
    uint32_t h = head;
    if (h - tail < MQ_SIZE) {          // przy przepelnieniu gubimy komunikat
        midi_msg_t *m = &buf[h & (MQ_SIZE - 1)];
        m->status = status;
        m->d1     = d1;
        m->d2     = d2;
        head      = h + 1;
    }
    irq_restore(p);
}

void mq_push_release(uint16_t channels)
{
    if (channels)
        mq_push(MQ_RELEASE, (uint8_t)channels, (uint8_t)(channels >> 8));
}

unsigned mq_free(void)
{
    return MQ_SIZE - (head - tail);
}

int mq_pop(midi_msg_t *m)
{
    uint32_t t = tail;
    if (t == head)
        return 0;
    *m   = buf[t & (MQ_SIZE - 1)];
    tail = t + 1;
    return 1;
}
