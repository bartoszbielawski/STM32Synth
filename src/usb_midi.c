// Minimalny stos USB device dla peryferium USB FS w STM32F103.
// Obsluguje: enumeracje (EP0) i jeden endpoint bulk OUT (EP1) z pakietami
// USB-MIDI (4 bajty na zdarzenie).

#include "stm32f1xx.h"
#include "usb_midi.h"
#include "midi_queue.h"
#include "board.h"

// ---------------------------------------------------------------------------
// Rejestry USB (wlasne nazwy, zeby nie zalezec od wersji naglowkow CMSIS)
// ---------------------------------------------------------------------------

#define U_REG(off)  (*(volatile uint32_t *)(0x40005C00u + (off)))
#define U_EPR(n)    U_REG(4u * (n))
#define U_CNTR      U_REG(0x40)
#define U_ISTR      U_REG(0x44)
#define U_DADDR     U_REG(0x4C)
#define U_BTABLE    U_REG(0x50)

#define CNTR_FRES   0x0001u
#define CNTR_PDWN   0x0002u
#define CNTR_RESETM 0x0400u
#define CNTR_CTRM   0x8000u

#define ISTR_EP_ID  0x000Fu
#define ISTR_RESET  0x0400u
#define ISTR_SUSP   0x0800u   // 3 ms ciszy na magistrali
#define ISTR_CTR    0x8000u

#define DADDR_EF    0x0080u

// Bity EPnR. Bity "t" przelaczaja sie zapisem 1, bity "rc_w0" kasuje zapis 0.
#define EP_CTR_RX   0x8000u   // rc_w0
#define EP_DTOG_RX  0x4000u   // t
#define EP_STAT_RX  0x3000u   // t
#define EP_SETUP    0x0800u   // r
#define EP_TYPE     0x0600u   // rw
#define EP_KIND     0x0100u   // rw
#define EP_CTR_TX   0x0080u   // rc_w0
#define EP_DTOG_TX  0x0040u   // t
#define EP_STAT_TX  0x0030u   // t
#define EP_EA       0x000Fu   // rw
#define EP_RW       (EP_TYPE | EP_KIND | EP_EA)

#define EP_TYPE_BULK    0x0000u
#define EP_TYPE_CONTROL 0x0200u

#define RX_STALL 0x1000u
#define RX_NAK   0x2000u
#define RX_VALID 0x3000u
#define TX_DIS   0x0000u
#define TX_STALL 0x0010u
#define TX_NAK   0x0020u
#define TX_VALID 0x0030u

// ---------------------------------------------------------------------------
// Pamiec pakietow (PMA): 512 B, kazde 16-bitowe slowo co 4 bajty adresu CPU
// ---------------------------------------------------------------------------

#define PMA_BASE 0x40006000u
#define PMA16(off) (*(volatile uint16_t *)(PMA_BASE + 2u * (off)))

#define BT_ADDR_TX(ep)  PMA16(8u * (ep) + 0u)
#define BT_COUNT_TX(ep) PMA16(8u * (ep) + 2u)
#define BT_ADDR_RX(ep)  PMA16(8u * (ep) + 4u)
#define BT_COUNT_RX(ep) PMA16(8u * (ep) + 6u)

#define EP0_SIZE   64u
#define EP0_TX_BUF 0x40u
#define EP0_RX_BUF 0x80u
#define EP1_RX_BUF 0xC0u
#define EP2_BUF0   0x100u    // EP2 izochroniczny: dwa bufory, uzywane na zmiane
#define EP2_BUF1   0x168u    // po 100 B (50 probek); konczy sie na 0x1CC
#define RX_CNT_64  0x8400u   // BL_SIZE=1 (bloki 32 B), NUM_BLOCK=1 -> 64 B

#define EP_TYPE_ISO     0x0400u

// Strumien audio: 48000 Hz, czyli rowno 48 probek na ramke 1 ms.
#define AUDIO_FS_HZ   48000u
#define AUDIO_FPS     (AUDIO_FS_HZ / 1000u)     // probek na ramke
#define AUDIO_EP_MAX  100u                      // do 50 probek (korekta dryfu zegarow)

static void pma_write(uint16_t off, const uint8_t *src, uint16_t n)
{
    for (uint16_t i = 0; i < n; i += 2) {
        uint16_t w = src[i];
        if (i + 1u < n)
            w |= (uint16_t)src[i + 1] << 8;
        PMA16(off + i) = w;
    }
}

static void pma_read(uint16_t off, uint8_t *dst, uint16_t n)
{
    for (uint16_t i = 0; i < n; i += 2) {
        uint16_t w = PMA16(off + i);
        dst[i] = (uint8_t)w;
        if (i + 1u < n)
            dst[i + 1] = (uint8_t)(w >> 8);
    }
}

// Ustawienie STAT_RX/STAT_TX: bity "toggle" wiec zapisujemy XOR z obecnym stanem,
// a CTR_RX/CTR_TX zapisujemy jako 1, zeby ich nie skasowac.
static void ep_set_rx(unsigned ep, uint16_t stat)
{
    uint16_t v = (uint16_t)U_EPR(ep);
    U_EPR(ep) = ((v & (EP_RW | EP_STAT_RX)) ^ stat) | EP_CTR_RX | EP_CTR_TX;
}

static void ep_set_tx(unsigned ep, uint16_t stat)
{
    uint16_t v = (uint16_t)U_EPR(ep);
    U_EPR(ep) = ((v & (EP_RW | EP_STAT_TX)) ^ stat) | EP_CTR_RX | EP_CTR_TX;
}

static void ep_clear_ctr_rx(unsigned ep)
{
    U_EPR(ep) = (U_EPR(ep) & EP_RW) | EP_CTR_TX;
}

static void ep_clear_ctr_tx(unsigned ep)
{
    U_EPR(ep) = (U_EPR(ep) & EP_RW) | EP_CTR_RX;
}

// ---------------------------------------------------------------------------
// Deskryptory
// ---------------------------------------------------------------------------

// VID/PID 0x1209:0x0001 = "pid.codes Test PID": tylko do uzytku prywatnego/testow.
static const uint8_t dev_desc[18] = {
    18, 1,            // bLength, DEVICE
    0x00, 0x02,       // USB 2.0
    0, 0, 0,          // klasa okreslona w interfejsach
    EP0_SIZE,
    0x09, 0x12,       // idVendor  0x1209
    0x01, 0x00,       // idProduct 0x0001
    0x00, 0x03,       // bcdDevice 3.00 (audio 48 kHz)
    1, 2, 3,          // iManufacturer, iProduct, iSerial
    // Numer seryjny zmieniamy razem z formatem audio: Windows widzi wtedy nowe
    // urzadzenie i nie probuje otworzyc mikrofonu w zapamietanym starym formacie.
    1,                // bNumConfigurations
};

#define FS_LO  (AUDIO_FS_HZ & 0xFF)
#define FS_MID ((AUDIO_FS_HZ >> 8) & 0xFF)
#define FS_HI  ((AUDIO_FS_HZ >> 16) & 0xFF)

#define CFG_TOTAL 146
static const uint8_t cfg_desc[CFG_TOTAL] = {
    // Konfiguracja
    9, 2, CFG_TOTAL, 0, 3, 1, 0, 0x80, 50,      // 3 interfejsy, zasilanie z USB, 100 mA

    // Interfejs 0: Audio Control
    9, 4, 0, 0, 0, 1, 1, 0, 0,
    10, 0x24, 1, 0x00, 0x01, 31, 0, 2, 1, 2,    // naglowek AC: bcdADC 1.0, wTotal 31, -> IF1, IF2
    12, 0x24, 2, 1, 0x01, 0x02, 0, 1, 0, 0, 0, 0,   // Input Terminal 1: "mikrofon", mono
    9, 0x24, 3, 2, 0x01, 0x01, 0, 1, 0,         // Output Terminal 2: USB streaming <- 1

    // Interfejs 1: AudioStreaming. Alt 0 = bez pasma (wymagane), alt 1 = strumien
    9, 4, 1, 0, 0, 1, 2, 0, 0,
    9, 4, 1, 1, 1, 1, 2, 0, 0,
    7, 0x24, 1, 2, 1, 0x01, 0x00,               // AS general: -> terminal 2, opoznienie 1, PCM
    11, 0x24, 2, 1, 1, 2, 16, 1, FS_LO, FS_MID, FS_HI,   // typ I: mono, 16 bit, 1 czestotliwosc
    9, 5, 0x82, 0x05, AUDIO_EP_MAX, 0, 1, 0, 0, // EP2 IN, izochroniczny asynchroniczny, co 1 ms
    7, 0x25, 1, 0, 0, 0, 0,                     // deskryptor klasy EP: bez sterowania

    // Interfejs 2: MIDIStreaming, 1 endpoint
    9, 4, 2, 0, 1, 1, 3, 0, 0,
    7, 0x24, 1, 0x00, 0x01, 36, 0,              // naglowek MS, wTotal = 7+6+9+9+5
    6, 0x24, 2, 1, 1, 0,                        // MIDI IN jack (embedded), ID 1
    9, 0x24, 3, 2, 2, 1, 1, 1, 0,               // MIDI OUT jack (external), ID 2 <- jack 1

    // EP1 OUT bulk 64 B (wersja 9-bajtowa z klasy audio) + deskryptor klasy
    9, 5, 0x01, 2, 64, 0, 0, 0, 0,
    5, 0x25, 1, 1, 1,                           // 1 embedded jack: ID 1
};

static const char *const strings[] = { 0, "DIY", "STM32 Chiptune", "CT-48K" };

static uint8_t str_buf[2 + 2 * 32];

static uint16_t make_string(uint8_t idx)
{
    if (idx == 0) {                     // lista jezykow: 0x0409 (en-US)
        str_buf[0] = 4; str_buf[1] = 3; str_buf[2] = 0x09; str_buf[3] = 0x04;
        return 4;
    }
    const char *s = strings[idx];
    uint16_t n = 0;
    while (s[n] && n < 32) {
        str_buf[2 + 2 * n] = (uint8_t)s[n];
        str_buf[3 + 2 * n] = 0;
        n++;
    }
    str_buf[0] = (uint8_t)(2 + 2 * n);
    str_buf[1] = 3;
    return str_buf[0];
}

// ---------------------------------------------------------------------------
// Transfery kontrolne na EP0
// ---------------------------------------------------------------------------

static uint8_t audio_alt;                       // 1 = komputer odbiera strumien audio
static void    ep2_set_alt(uint8_t alt);

static const uint8_t *ctl_ptr;
static uint16_t       ctl_left;
static uint8_t        ctl_zlp;          // wyslac pakiet zerowej dlugosci na koniec
static uint8_t        pending_addr;
static uint8_t        cfg_value;
static uint8_t        reply[2];

static void ep0_send_chunk(void)
{
    uint16_t n = ctl_left > EP0_SIZE ? EP0_SIZE : ctl_left;
    pma_write(EP0_TX_BUF, ctl_ptr, n);
    BT_COUNT_TX(0) = n;
    ctl_ptr  += n;
    ctl_left -= n;
    ep_set_tx(0, TX_VALID);
}

// Etap danych IN (albo sam etap statusu, gdy len == 0)
static void ep0_reply(const uint8_t *data, uint16_t len, uint16_t wlength)
{
    if (len > wlength)
        len = wlength;
    ctl_ptr  = data;
    ctl_left = len;
    ctl_zlp  = len && len < wlength && (len % EP0_SIZE) == 0;
    ep0_send_chunk();
}

// EP1: nastepny pakiet od komputera bedzie mial DATA0
static void ep1_data0(void)
{
    if (U_EPR(1) & EP_DTOG_RX)
        U_EPR(1) = (U_EPR(1) & EP_RW) | EP_CTR_RX | EP_CTR_TX | EP_DTOG_RX;
}

static uint8_t  ep1_paused;                     // kolejka MIDI pelna: EP1 odpowiada NAK
static uint16_t usb_channels;                   // kanaly, na ktorych cos przyszlo z USB

static void usb_release(void)
{
    mq_push_release(usb_channels);
    usb_channels = 0;
}

static void ep1_configure(void)
{
    BT_ADDR_TX(1)  = 0;
    BT_COUNT_TX(1) = 0;
    BT_ADDR_RX(1)  = EP1_RX_BUF;
    BT_COUNT_RX(1) = RX_CNT_64;
    U_EPR(1) = EP_TYPE_BULK | 1u;               // adres 1; CTR kasowane, toggle bez zmian
    ep1_data0();                                // DATA0 po SET_CONFIGURATION
    ep1_paused = 0;
    ep_set_tx(1, TX_DIS);
    ep_set_rx(1, RX_VALID);
}

static int get_descriptor(uint16_t wvalue, const uint8_t **d, uint16_t *len)
{
    uint8_t type = wvalue >> 8, idx = wvalue & 0xFF;
    switch (type) {
    case 1: *d = dev_desc; *len = sizeof dev_desc; return 1;
    case 2: *d = cfg_desc; *len = sizeof cfg_desc; return 1;
    case 3:
        if (idx < sizeof strings / sizeof strings[0]) {
            *len = make_string(idx);
            *d   = str_buf;
            return 1;
        }
        return 0;
    }
    return 0;                                   // np. Device Qualifier -> STALL
}

static void handle_setup(void)
{
    uint8_t s[8];
    pma_read(EP0_RX_BUF, s, 8);
    ep_clear_ctr_rx(0);

    uint8_t  req_type = s[0], req = s[1];
    uint16_t wvalue  = s[2] | (uint16_t)s[3] << 8;
    uint16_t windex  = s[4] | (uint16_t)s[5] << 8;
    uint16_t wlength = s[6] | (uint16_t)s[7] << 8;

    ctl_left = 0;
    ctl_zlp  = 0;

    if ((req_type & 0x60) == 0) {               // zadania standardowe
        switch (req) {
        case 0x06: {                            // GET_DESCRIPTOR
            const uint8_t *d;
            uint16_t       len;
            if (get_descriptor(wvalue, &d, &len)) {
                ep0_reply(d, len, wlength);
                return;
            }
            break;
        }
        case 0x05:                              // SET_ADDRESS: adres wazny po statusie
            pending_addr = wvalue & 0x7F;
            ep0_reply(0, 0, 0);
            return;
        case 0x09:                              // SET_CONFIGURATION
            cfg_value = (uint8_t)wvalue;
            if (cfg_value)
                ep1_configure();
            ep2_set_alt(0);
            ep0_reply(0, 0, 0);
            return;
        case 0x08:                              // GET_CONFIGURATION
            reply[0] = cfg_value;
            ep0_reply(reply, 1, wlength);
            return;
        case 0x00:                              // GET_STATUS
            reply[0] = reply[1] = 0;
            ep0_reply(reply, 2, wlength);
            return;
        case 0x0A:                              // GET_INTERFACE
            reply[0] = windex == 1 ? audio_alt : 0;
            ep0_reply(reply, 1, wlength);
            return;
        case 0x0B:                              // SET_INTERFACE
            if (windex == 1 && wvalue <= 1)
                ep2_set_alt((uint8_t)wvalue);   // komputer zaczyna / konczy nagrywanie
            else if (wvalue != 0)
                break;                          // brak takiego ustawienia -> STALL
            ep0_reply(0, 0, 0);
            return;
        case 0x01:                              // CLEAR_FEATURE
            if (req_type == 0x02 && wvalue == 0 && windex == 0x01)
                ep1_data0();                    // ENDPOINT_HALT: host tez wraca do DATA0
            ep0_reply(0, 0, 0);
            return;
        case 0x03:                              // SET_FEATURE
            ep0_reply(0, 0, 0);
            return;
        }
    }
    ep_set_tx(0, TX_STALL);                     // nieobslugiwane
}

static void ep0_in_done(void)
{
    if (pending_addr) {
        U_DADDR = DADDR_EF | pending_addr;
        pending_addr = 0;
    }
    if (ctl_left) {
        ep0_send_chunk();
    } else if (ctl_zlp) {
        ctl_zlp = 0;
        ep0_send_chunk();                       // ctl_left == 0 -> ZLP
    }
}

// ---------------------------------------------------------------------------
// EP1: pakiety USB-MIDI
// ---------------------------------------------------------------------------

// Po odebraniu pakietu EP1 sam przechodzi w NAK. Pozwalamy na nastepny dopiero,
// gdy w kolejce jest miejsce na caly pakiet (16 komunikatow) z zapasem na DIN;
// komputer czeka wtedy z wysylaniem i zaden komunikat (np. note off) nie ginie.
#define EP1_MIN_FREE 64u

static void ep1_resume(void)
{
    ep1_paused = mq_free() < EP1_MIN_FREE;
    if (!ep1_paused)
        ep_set_rx(1, RX_VALID);
}

static void ep1_rx(void)
{
    uint8_t  pkt[64];
    uint16_t n = BT_COUNT_RX(1) & 0x3FFu;
    if (n > sizeof pkt)
        n = sizeof pkt;
    pma_read(EP1_RX_BUF, pkt, n);
    ep_clear_ctr_rx(1);

    for (uint16_t i = 0; i + 3 < n; i += 4) {
        uint8_t cin = pkt[i] & 0x0F;            // Code Index Number
        uint8_t st  = pkt[i + 1];
        if (cin >= 0x8 && cin <= 0xE) {         // komunikaty kanalowe
            if (st < 0x80 || st >= 0xF0)
                continue;                       // niezgodne z CIN
            usb_channels |= (uint16_t)(1u << (st & 0x0F));
            mq_push(st, pkt[i + 2], pkt[i + 3]);
        } else if ((cin == 0x2 || cin == 0x5 || cin == 0xF) &&
                   (st == 0xF3 || st == 0xFA || st == 0xFB || st == 0xFC)) {
            mq_push(st, pkt[i + 2], 0);         // Song Select, Start/Continue/Stop
        }
    }
    ep1_resume();
}

// ---------------------------------------------------------------------------
// EP2: strumien audio do komputera (izochroniczny IN, podwojny bufor)
// ---------------------------------------------------------------------------
//
// Przerwanie audio wpisuje probki do kolejki; USB co ramke (1 ms) zabiera
// 48 probek. Ramki odmierza zegar komputera, a probki
// zegar plytki, wiec poziom kolejki powoli dryfuje: wtedy wysylamy jedna
// probke wiecej albo mniej (endpoint asynchroniczny, host to akceptuje).

#define AFIFO_SIZE   512u                       // potega dwojki
#define AFIFO_TARGET 256u                       // docelowe zapelnienie (~5.3 ms)
#define AFIFO_HYST   96u

static int16_t           afifo[AFIFO_SIZE];
static volatile uint32_t af_head;              // pisze przerwanie audio
static volatile uint32_t af_tail;              // czyta przerwanie USB
static uint8_t           primed;               // kolejka ma juz zapas

volatile uint32_t usb_audio_underruns, usb_audio_frames;

void usb_audio_write(const int16_t *pcm, unsigned n)
{
    uint32_t h = af_head;
    if (!audio_alt)
        return;
    if (AFIFO_SIZE - (h - af_tail) < n)         // brak miejsca: komputer nie nadaza
        return;
    for (unsigned i = 0; i < n; i++)
        afifo[(h + i) & (AFIFO_SIZE - 1)] = pcm[i];
    af_head = h + n;
}

static void ep2_fill(uint16_t buf, int tx1)
{
    uint32_t t = af_tail, level = af_head - t;
    unsigned n = AUDIO_FPS;
    if (!primed) {                              // po starcie / niedoborze: nabierz zapasu
        if (level >= AFIFO_TARGET)
            primed = 1;
    } else if (level > AFIFO_TARGET + AFIFO_HYST) {
        n++;                                    // plytka szybsza niz komputer
    } else if (level < AFIFO_TARGET - AFIFO_HYST) {
        n--;
    }

    for (unsigned i = 0; i < n; i++) {
        int16_t s = 0;
        if (primed) {
            if (t != af_head) {
                s = afifo[t++ & (AFIFO_SIZE - 1)];
            } else {
                usb_audio_underruns++;
                primed = 0;
            }
        }
        PMA16(buf + 2u * i) = (uint16_t)s;
    }
    af_tail = t;
    if (tx1)
        BT_COUNT_RX(2) = (uint16_t)(2u * n);    // przy podwojnym buforze TX pole RX to bufor 1
    else
        BT_COUNT_TX(2) = (uint16_t)(2u * n);
    usb_audio_frames++;
}

static void ep2_tx_done(void)
{
    // DTOG_TX wskazuje bufor, ktory USB wysle w nastepnej ramce; my wypelniamy drugi.
    int usb_uses_1 = (U_EPR(2) & EP_DTOG_TX) != 0;
    ep_clear_ctr_tx(2);
    if (audio_alt) {
        if (usb_uses_1)
            ep2_fill(EP2_BUF0, 0);
        else
            ep2_fill(EP2_BUF1, 1);
    }
}

static void ep2_set_alt(uint8_t alt)
{
    audio_alt = 0;
    BT_ADDR_TX(2)  = EP2_BUF0;
    BT_ADDR_RX(2)  = EP2_BUF1;
    U_EPR(2) = EP_TYPE_ISO | 2u;
    if (U_EPR(2) & EP_DTOG_TX)                  // zacznij od bufora 0
        U_EPR(2) = (U_EPR(2) & EP_RW) | EP_CTR_RX | EP_CTR_TX | EP_DTOG_TX;
    if (!alt) {
        ep_set_tx(2, TX_DIS);
        return;
    }
    af_tail = af_head;                          // swiezy start: kolejka pusta, najpierw cisza
    primed = 0;
    BT_COUNT_TX(2) = 0;                         // pierwsze dwie ramki puste
    BT_COUNT_RX(2) = 0;
    audio_alt = 1;
    ep_set_tx(2, TX_VALID);
}

// ---------------------------------------------------------------------------
// Reset magistrali, przerwanie, inicjalizacja
// ---------------------------------------------------------------------------

static void bus_reset(void)
{
    U_BTABLE = 0;
    BT_ADDR_TX(0)  = EP0_TX_BUF;
    BT_COUNT_TX(0) = 0;
    BT_ADDR_RX(0)  = EP0_RX_BUF;
    BT_COUNT_RX(0) = RX_CNT_64;

    U_EPR(0) = EP_TYPE_CONTROL;                 // adres 0
    ep_set_rx(0, RX_VALID);
    ep_set_tx(0, TX_NAK);

    usb_release();                              // nuty sprzed resetu juz nie dostana note off
    ep1_paused   = 0;
    audio_alt    = 0;                           // EP2 ustawiane przy SET_CONFIGURATION
    pending_addr = 0;
    cfg_value    = 0;
    ctl_left     = 0;
    U_DADDR      = DADDR_EF;
}

void USB_LP_CAN1_RX0_IRQHandler(void)
{
    uint32_t istr;

    while ((istr = U_ISTR) & ISTR_CTR) {
        unsigned ep  = istr & ISTR_EP_ID;
        uint16_t epr = (uint16_t)U_EPR(ep);

        if (ep == 0) {
            if (epr & EP_CTR_TX) {
                ep_clear_ctr_tx(0);
                ep0_in_done();
            }
            if (epr & EP_CTR_RX) {
                if (epr & EP_SETUP)
                    handle_setup();
                else
                    ep_clear_ctr_rx(0);         // etap statusu OUT
                ep_set_rx(0, RX_VALID);
            }
        } else if (ep == 1) {
            if (epr & EP_CTR_RX)
                ep1_rx();
            if (epr & EP_CTR_TX)
                ep_clear_ctr_tx(1);
        } else if (ep == 2) {
            if (epr & EP_CTR_TX)
                ep2_tx_done();
            if (epr & EP_CTR_RX)
                ep_clear_ctr_rx(2);
        } else {
            U_EPR(ep) = epr & EP_RW;            // nieuzywany endpoint: skasuj flagi
        }
    }

    if (istr & ISTR_RESET) {
        U_ISTR = (uint16_t)~ISTR_RESET;
        bus_reset();
    }
}

void usb_midi_init(void)
{
    // Blue Pill ma rezystor podciagajacy D+ (PA12) na stale. Krotkie
    // sciagniecie D+ do masy zmusza hosta do ponownej enumeracji po resecie.
    RCC->APB2ENR |= RCC_APB2ENR_IOPAEN;
    GPIOA->CRH = (GPIOA->CRH & ~(0xFu << 16)) | (0x2u << 16);   // PA12 wyjscie
    GPIOA->BRR = 1u << 12;
    delay_ms(10);
    GPIOA->CRH = (GPIOA->CRH & ~(0xFu << 16)) | (0x4u << 16);   // wejscie plywajace

    RCC->APB1ENR |= RCC_APB1ENR_USBEN;          // zegar 48 MHz = PLL 72 MHz / 1.5

    U_CNTR = CNTR_FRES;                         // wlacz zasilanie nadajnika, nadal reset
    delay_ms(1);                                // tSTARTUP (1 us) z duzym zapasem
    U_CNTR = 0;
    U_ISTR = 0;
    U_BTABLE = 0;
    U_CNTR = CNTR_CTRM | CNTR_RESETM;

    // Wyzej niz przerwanie audio (trwa do ~0.9 ms). Gdy obsluga etapu statusu
    // na EP0 czekala na audio, kolejny SETUP od hosta przychodzil przy wciaz
    // ustawionym CTR i ginal: Windows pomijal numer seryjny albo sterownik
    // audio nie startowal (blad 10), w ok. 10-20% enumeracji. Wlasne przerwanie
    // USB jest krotkie (kilka us), wiec audio prawie nie traci czasu.
    NVIC_SetPriority(USB_LP_CAN1_RX0_IRQn, 1);
    NVIC_EnableIRQ(USB_LP_CAN1_RX0_IRQn);
}

void usb_midi_poll(void)
{
    // Te same rejestry i zmienne co w przerwaniu USB. Blokujemy wszystkie przerwania
    // (< 1 us), a nie samo USB: inaczej audio mogloby wejsc w srodek i zatrzymac
    // obsluge SETUP na ~0.9 ms (patrz usb_midi_init).
    __disable_irq();
    if (U_ISTR & ISTR_SUSP) {                   // wyjecie kabla nie daje resetu, tylko cisze
        U_ISTR = (uint16_t)~ISTR_SUSP;
        usb_release();
    }
    if (ep1_paused)
        ep1_resume();
    __enable_irq();
}

int usb_midi_configured(void)
{
    return cfg_value != 0;
}
