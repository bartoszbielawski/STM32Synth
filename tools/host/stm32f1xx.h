// Atrapa naglowka CMSIS do testow na PC (tools/host_test.py): tylko tyle,
// zeby skompilowal sie src/midi_din.c. Rejestry sa zwyklymi zmiennymi.
#pragma once
#include <stdint.h>

typedef struct { uint32_t SR, DR, BRR, CR1; } usart_stub_t;
typedef struct { uint32_t APB2ENR; } rcc_stub_t;
typedef struct { uint32_t CRH, BSRR; } gpio_stub_t;

extern usart_stub_t usart1_stub;
extern rcc_stub_t   rcc_stub;
extern gpio_stub_t  gpioa_stub;
#define USART1 (&usart1_stub)
#define RCC    (&rcc_stub)
#define GPIOA  (&gpioa_stub)

#define RCC_APB2ENR_IOPAEN   (1u << 2)
#define RCC_APB2ENR_USART1EN (1u << 14)
#define USART_CR1_UE     (1u << 13)
#define USART_CR1_RXNEIE (1u << 5)
#define USART_CR1_RE     (1u << 2)
#define USART_SR_RXNE    (1u << 5)
#define USART_SR_ORE     (1u << 3)
#define USART_SR_NE      (1u << 2)
#define USART_SR_FE      (1u << 1)

#define USART1_IRQn 37
#define __disable_irq() ((void)0)
#define __enable_irq()  ((void)0)
#define NVIC_SetPriority(irq, prio) ((void)0)
#define NVIC_EnableIRQ(irq)         ((void)0)
#define NVIC_DisableIRQ(irq)        ((void)0)
