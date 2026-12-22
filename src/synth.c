#include "synth.h"
#include <string.h>

// ===========================================================================
// Stale i typy
// ===========================================================================

enum { W_PULSE, W_TRI, W_SAW, W_NOISE, W_METAL };        // W_METAL: krotki LFSR
enum { FLT_OFF, FLT_LP, FLT_BP, FLT_HP };
enum { ENV_IDLE, ENV_ATTACK, ENV_DECAY, ENV_RELEASE };    // DECAY dazy do sustain
enum { ARP_OFF, ARP_UP, ARP_DOWN, ARP_UPDOWN, ARP_RANDOM };

#define NCH        16
#define DRUM_CH    9                 // kanal 10 (GM): perkusja
#define ARP_HELD   8                 // ile trzymanych nut pamieta arpeggiator

#define ENV_MAX   (1 << 24)          // pelna skala obwiedni (Q24)
#define ENV_FLOOR (ENV_MAX >> 12)    // ~ -72 dB: tu konczymy release
#define COEF_ONE  (1 << 30)          // 1.0 w Q30

#define AMP_SQUARE 24000             // prostokat/szum ciszej niz trojkat/pila,
#define AMP_FULL   32767             // zeby programy mialy podobna glosnosc
#define MASTER_GAIN 32768            // 0.5 w Q16 (z glosnoscia kanalu 100 daje to co dawniej)

// Filtr state-variable (Chamberlin), liczony 2x na probke (oversampling).
// Stabilnosc: f^2 + 2fq < 4 i fq < 2. Przy q <= 2 wystarcza f <= 0.8,
// co przy 2*fs = 96 kHz daje cutoff do ok. 12.6 kHz (CC 74 i tak konczy sie na ~9.4 kHz).
#define FLT_F_MAX  52429             // 0.8 w Q16
#define FLT_LIM    (1 << 22)         // ograniczenie stanu przy mocnym rezonansie
#define FLT_CUT_LO 24                // cutoff CC 0   = nuta 24 (C1, 33 Hz)
#define FLT_CUT_HI 122               // cutoff CC 127 = nuta 122 (~9.4 kHz)

// Efekty
#define CHORUS_LEN  512              // 10.7 ms przy 48 kHz (potega dwojki); zaczepy siegaja do 10 ms
#define ECHO_DECIM  6                // echo probkowane fs/6 = 8 kHz: dluzsze i "analogowo" ciemniejsze
#define ECHO_LEN    3600             // 3600 * 6 / 48000 Hz = 450 ms

typedef struct {
    uint32_t phase, inc;
    uint16_t lfsr;
    int32_t  env;        // 0..ENV_MAX
    uint8_t  stage;
    uint8_t  note;
    uint8_t  ch;         // kanal MIDI 0..15
    uint8_t  wave;
    uint8_t  gate;       // klawisz wcisniety
    uint8_t  held;       // klawisz puszczony, ale trzyma pedal sustain
    uint8_t  drum;       // glos perkusji (wlasna obwiednia i opadanie wysokosci)
    uint8_t  arp;        // glos grany przez arpeggiator
    uint16_t vel_gain;   // Q16
    uint32_t age;
    int32_t  pitch_q8;   // biezaca wysokosc (portamento, opadanie perkusji)
    int32_t  sweep;      // perkusja: zmiana wysokosci na blok (Q8), z drum_t.sweep
    int32_t  pitch_floor;
    int32_t  dcoef;      // perkusja: wlasny zanik (Q30)
} voice_t;

// Brzmienie i stan jednego kanalu MIDI (wielobarwnosc)
typedef struct {
    uint8_t  wave;
    uint16_t pw_base;            // wypelnienie prostokata, Q16
    uint8_t  pw_lfo_depth;       // 0..127
    uint8_t  vib_depth;          // 0..127
    uint8_t  sustain_pedal;
    uint8_t  porta_on;
    int16_t  bend;               // -8192..8191
    int16_t  last_note;          // dla portamento; -1 = brak
    uint8_t  vol, expr;          // CC 7 i CC 11
    uint32_t gain;               // glosnosc kanalu z vol i expr, Q16
    int32_t  att_rate;           // przyrost obwiedni na probke
    int32_t  dec_coef, rel_coef; // Q30
    int32_t  sus_level;          // 0..ENV_MAX
    int32_t  porta_rate;         // Q8 (poltony*256) na blok

    // Arpeggiator
    uint8_t  arp_mode, arp_oct, arp_vel, nheld, arp_idx;
    int8_t   arp_dir, arp_voice; // -1 = brak glosu
    uint8_t  held[ARP_HELD];     // trzymane nuty w kolejnosci wcisniecia
    uint32_t arp_phase, arp_inc;
} channel_t;

static struct {
    uint32_t  fs;
    voice_t   v[SYNTH_VOICES];
    channel_t ch[NCH];
    uint32_t  note_inc[129];     // przyrost fazy dla nut 0..127 (+1 straznik)
    uint32_t  flt_f_tab[129];    // f = 2 sin(pi * f_nuty / (2 fs)), Q16

    // Filtr: jeden, za mikserem
    uint8_t  flt_mode;
    int32_t  flt_cut_q8;
    int32_t  flt_q, flt_comp, flt_f;
    int32_t  flt_low, flt_band;

    // LFO liczone raz na blok
    uint32_t vib_phase, vib_inc;
    uint32_t pwl_phase, pwl_inc;
    uint32_t flt_lfo_phase, flt_lfo_inc;
    uint8_t  flt_lfo_depth;

    // Bitcrusher
    uint8_t  crush_bits, crush_div, crush_cnt;
    int32_t  crush_hold;

    // Chorus
    uint8_t  cho_mix;            // 0..180 (/256)
    uint16_t cho_pos;
    uint32_t cho_phase, cho_inc;
    int32_t  cho_base, cho_mod;  // opoznienie bazowe i glebokosc, Q8 probek
    int32_t  cho_d[2];           // opoznienie zaczepow na koniec bloku, Q8

    // Echo
    uint8_t  echo_ph;
    uint16_t echo_w;
    int32_t  echo_len, echo_len_target;   // w probkach echa (fs/ECHO_DECIM)
    int32_t  echo_fb;            // sprzezenie, Q16
    int32_t  echo_mix;           // 0..254 (/256)
    int32_t  echo_acc, echo_prev, echo_cur;

    uint32_t age_ctr;
    uint32_t rng;
} S;

static int16_t chorus_buf[CHORUS_LEN];
static int16_t echo_buf[ECHO_LEN];

volatile uint8_t synth_voices_active;

// ===========================================================================
// Przeliczanie parametrow
// ===========================================================================

static uint32_t ms_to_samples(uint32_t ms)
{
    uint32_t n = (uint32_t)((uint64_t)ms * S.fs / 1000u);
    return n ? n : 1u;
}

// CC 0..127 -> czas 1..~4000 ms (kwadratowo: wiecej rozdzielczosci dla krotkich)
static uint32_t cc_to_samples(uint8_t cc)
{
    return ms_to_samples(1u + (uint32_t)cc * cc * 4000u / 16129u);
}

// Zanik wykladniczy: podany czas to ok. 4 stale czasowe (~-35 dB)
static int32_t exp_coef_n(uint32_t samples)
{
    uint32_t tau = samples / 4u;
    if (tau < 1)
        tau = 1;
    return (int32_t)(COEF_ONE - COEF_ONE / tau);
}

static int32_t exp_coef(uint8_t cc) { return exp_coef_n(cc_to_samples(cc)); }

static uint32_t lfo_inc(uint32_t mhz)
{
    // LFO tyka raz na blok, wiec jego "czestotliwosc probkowania" to fs/BLOCK
    return (uint32_t)(((uint64_t)mhz << 32) * SYNTH_BLOCK / (1000ull * S.fs));
}

static inline int32_t sat16(int32_t x)
{
    return x > 32767 ? 32767 : x < -32768 ? -32768 : x;
}

// Lagodny limiter wyjscia: do LIM_KNEE (-2.5 dB) sygnal bez zmian, wyzej krzywa
// y = 32767 - R^2 / (e + R), ktora ma w progu nachylenie 1 i nigdy nie dochodzi
// do pelnej skali. Dzielenie tylko powyzej progu.
#define LIM_KNEE 24576
#define LIM_R    (32767 - LIM_KNEE)

static inline int32_t soft_limit(int32_t x)
{
    int32_t a = x < 0 ? -x : x;
    if (a <= LIM_KNEE)
        return x;
    a = 32767 - LIM_R * LIM_R / (a - LIM_KNEE + LIM_R);
    return x < 0 ? -a : a;
}

static uint32_t rnd(void)
{
    S.rng ^= S.rng << 13;
    S.rng ^= S.rng >> 17;
    S.rng ^= S.rng << 5;
    return S.rng;
}

// --- kanal ---

static void set_attack(channel_t *c, uint8_t cc)
{
    c->att_rate = (int32_t)(ENV_MAX / cc_to_samples(cc));
    if (c->att_rate < 1)
        c->att_rate = 1;
}

static void set_gain(channel_t *c)
{
    uint32_t g = (uint32_t)c->vol * c->vol * 65536u / 16129u;
    c->gain = g * ((uint32_t)c->expr * c->expr) / 16129u;
}

static void set_program(channel_t *c, uint8_t prog)
{
    switch (prog % 6) {
    case 0: c->wave = W_PULSE; c->pw_base = 0x8000; break;   // 50%
    case 1: c->wave = W_PULSE; c->pw_base = 0x4000; break;   // 25%
    case 2: c->wave = W_PULSE; c->pw_base = 0x2000; break;   // 12.5%
    case 3: c->wave = W_TRI;   break;
    case 4: c->wave = W_SAW;   break;
    case 5: c->wave = W_NOISE; break;
    }
}

static void set_porta_time(channel_t *c, uint8_t cc)
{
    // czas przejscia o oktawe: 5 ms .. ~2 s
    uint32_t ms = 5u + (uint32_t)cc * cc * 2000u / 16129u;
    c->porta_rate = (int32_t)((12ull * 256 * SYNTH_BLOCK * 1000) / ((uint64_t)ms * S.fs));
    if (c->porta_rate < 1)
        c->porta_rate = 1;
}

static void set_arp_rate(channel_t *c, uint8_t cc)
{
    c->arp_inc = lfo_inc(2000u + (uint32_t)cc * 48000u / 127u);   // 2..50 krokow/s
}

static void channel_init(channel_t *c, unsigned idx)
{
    // domyslne brzmienia: kanal 1 jak dawniej, kolejne jak w konsolach 8-bit
    static const uint8_t prog[NCH] = { 0, 1, 3, 5, 4, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 };
    memset(c, 0, sizeof *c);
    set_program(c, prog[idx]);
    c->vol       = 100;
    c->expr      = 127;
    set_gain(c);
    set_attack(c, 0);
    c->dec_coef  = exp_coef(40);
    c->rel_coef  = exp_coef(30);
    c->sus_level = ENV_MAX / 127 * 90;
    c->last_note = -1;
    c->arp_voice = -1;
    c->arp_oct   = 1;
    c->arp_dir   = 1;
    set_arp_rate(c, 40);
    set_porta_time(c, 40);
}

// --- filtr ---

// Liniowa interpolacja w tablicy 129 wartosci indeksowanej nuta * 256
static uint32_t note_table(const uint32_t *tab, int32_t pitch_q8)
{
    if (pitch_q8 < 0)
        pitch_q8 = 0;
    if (pitch_q8 > (127 << 8))
        pitch_q8 = 127 << 8;
    uint32_t n = (uint32_t)pitch_q8 >> 8, f = (uint32_t)pitch_q8 & 0xFF;
    uint32_t a = tab[n], b = tab[n + 1];
    return a + (uint32_t)(((uint64_t)(b - a) * f) >> 8);
}

static uint32_t pitch_to_inc(int32_t pitch_q8) { return note_table(S.note_inc, pitch_q8); }
static int32_t  cutoff_to_f(int32_t cut_q8)    { return (int32_t)note_table(S.flt_f_tab, cut_q8); }

static void set_cutoff(uint8_t cc)
{
    S.flt_cut_q8 = (FLT_CUT_LO << 8) + (int32_t)cc * ((FLT_CUT_HI - FLT_CUT_LO) << 8) / 127;
}

static uint32_t isqrt64(uint64_t v)
{
    uint64_t r = 0, bit = 1ull << 62;
    while (bit > v)
        bit >>= 2;
    while (bit) {
        if (v >= r + bit) {
            v -= r + bit;
            r = (r >> 1) + bit;
        } else {
            r >>= 1;
        }
        bit >>= 2;
    }
    return (uint32_t)r;
}

static void set_resonance(uint8_t cc)
{
    // q: 1.414 (CC 0, bez podbicia) .. 0.1 (CC 127, Q = 10)
    S.flt_q = 92682 - (int32_t)cc * 678;
    // Kompensacja glosnosci: wejscie * sqrt(q / 1.414). Przy Q = 10 pasmo
    // -11.5 dB, szczyt rezonansu +8.5 dB zamiast +20 dB (mniej przesterowania).
    uint64_t ratio_q16 = ((uint64_t)S.flt_q << 16) / 92682u;
    S.flt_comp = (int32_t)isqrt64(ratio_q16 << 16);
}

static void set_filter_mode(uint8_t cc)
{
    uint8_t mode = (uint8_t)(cc * 4 / 128);    // 0 wyl., 1 LP, 2 BP, 3 HP
    if (mode != S.flt_mode)
        S.flt_low = S.flt_band = 0;
    S.flt_mode = mode;
}

// --- efekty ---

static void set_echo_time(uint8_t cc)
{
    uint32_t max_ms = (uint32_t)((ECHO_LEN - 2) * ECHO_DECIM * 1000ull / S.fs);
    uint32_t ms = 20u + (uint32_t)cc * (max_ms - 20u) / 127u;
    int32_t  n  = (int32_t)((uint64_t)ms * S.fs / (1000u * ECHO_DECIM));
    if (n > ECHO_LEN - 2)
        n = ECHO_LEN - 2;
    S.echo_len_target = n < 1 ? 1 : n;
}

// sin(x) dla 0 <= x <= ~0.6 (szereg Taylora), tylko przy starcie: bez libm
static double sin_small(double x)
{
    double x2 = x * x;
    return x * (1 - x2 / 6 * (1 - x2 / 20 * (1 - x2 / 42 * (1 - x2 / 72))));
}

// ===========================================================================
// Inicjalizacja
// ===========================================================================

void synth_init(uint32_t fs)
{
    memset(&S, 0, sizeof S);
    memset(chorus_buf, 0, sizeof chorus_buf);
    memset(echo_buf, 0, sizeof echo_buf);
    S.fs  = fs;
    S.rng = 0x12345678u;

    // Strojenie rownomierne, A4 (nuta 69) = 440 Hz; liczone raz przy starcie.
    double f = 8.175798915643707;  // nuta 0
    for (int n = 0; n <= 128; n++) {
        S.note_inc[n] = (uint32_t)(f * 4294967296.0 / fs);
        double ff = 2.0 * sin_small(3.141592653589793 * f / (2.0 * fs)) * 65536.0;
        S.flt_f_tab[n] = ff > FLT_F_MAX ? FLT_F_MAX : (uint32_t)ff;
        f *= 1.0594630943592953;   // 2^(1/12)
    }

    for (int i = 0; i < SYNTH_VOICES; i++)
        S.v[i].lfsr = (uint16_t)(0x5A5Au + i * 0x1F3u) | 1u;
    for (unsigned c = 0; c < NCH; c++)
        channel_init(&S.ch[c], c);

    S.vib_inc = lfo_inc(5500);     // 5.5 Hz
    S.pwl_inc = lfo_inc(800);      // 0.8 Hz

    // Filtr: dolnoprzepustowy, w pelni otwarty, bez rezonansu, LFO ~1 Hz bez glebokosci
    S.flt_mode = FLT_LP;
    set_cutoff(127);
    set_resonance(0);
    S.flt_f       = cutoff_to_f(S.flt_cut_q8);
    S.flt_lfo_inc = lfo_inc(1000);

    // Efekty: wszystkie wylaczone (przezroczyste)
    S.crush_bits = 16;
    S.crush_div  = 1;
    S.cho_inc    = lfo_inc(800);   // chorus 0.8 Hz
    S.cho_base   = (int32_t)(fs * 7u / 1000u) << 8;   // 7 ms
    S.cho_mod    = (int32_t)(fs * 3u / 1000u) << 8;   // +-3 ms
    S.cho_d[0] = S.cho_d[1] = S.cho_base;
    set_echo_time(76);             // ok. 250 ms
    S.echo_len = S.echo_len_target;
    S.echo_fb  = 60 * 55705 / 127; // ok. 0.4
}

// ===========================================================================
// Glosy
// ===========================================================================

static voice_t *voice_alloc(uint8_t ch, uint8_t note, uint8_t drum)
{
    voice_t *v = 0;

    // 1) ta sama nuta na tym kanale juz brzmi -> retrigger, 2) wolny glos,
    // 3) najcichszy glos w fazie release, 4) najstarszy glos
    for (int i = 0; i < SYNTH_VOICES && !v; i++) {
        voice_t *w = &S.v[i];
        if (w->stage != ENV_IDLE && w->ch == ch && w->note == note && w->drum == drum && !w->arp)
            v = w;
    }
    for (int i = 0; i < SYNTH_VOICES && !v; i++)
        if (S.v[i].stage == ENV_IDLE)
            v = &S.v[i];
    if (!v) {
        for (int i = 0; i < SYNTH_VOICES; i++)
            if (S.v[i].stage == ENV_RELEASE && (!v || S.v[i].env < v->env))
                v = &S.v[i];
    }
    if (!v) {
        v = &S.v[0];
        for (int i = 1; i < SYNTH_VOICES; i++)
            if (S.v[i].age < v->age)
                v = &S.v[i];
    }
    v->age = ++S.age_ctr;
    return v;
}

static voice_t *voice_on(uint8_t ch, uint8_t note, uint8_t vel, uint8_t arp)
{
    channel_t *c = &S.ch[ch];
    voice_t   *v = voice_alloc(ch, note, 0);

    v->ch       = ch;
    v->note     = note;
    v->wave     = c->wave;
    v->gate     = 1;
    v->held     = 0;
    v->drum     = 0;
    v->arp      = arp;
    v->sweep    = 0;
    v->stage    = ENV_ATTACK;           // atak od biezacego poziomu: bez trzaskow
    v->vel_gain = (uint16_t)((uint32_t)vel * vel * 65535u / 16129u);
    v->pitch_q8 = (c->porta_on && c->last_note >= 0) ? c->last_note << 8 : note << 8;
    c->last_note = note;
    return v;
}

// --- perkusja (kanal 10) ---

typedef struct {
    uint8_t  wave, note, floor, level;
    int32_t  sweep;      // opadanie wysokosci, Q8 poltonu na sekunde
    uint16_t decay_ms;
} drum_t;

static drum_t drum_lookup(uint8_t n)
{
    switch (n) {
    case 35: case 36:                                   // stopa: trojkat z szybkim opadaniem
        return (drum_t){ W_TRI, 64, 28, 127, -219700, 180 };
    case 37: case 56:                                   // rimshot / cowbell: metaliczny szum
        return (drum_t){ W_METAL, 100, 100, 100, 0, 40 };
    case 38: case 40:                                   // werbel
        return (drum_t){ W_NOISE, 96, 96, 110, 0, 140 };
    case 39:                                            // klaskanie
        return (drum_t){ W_NOISE, 86, 86, 110, 0, 90 };
    case 42: case 44:                                   // hi-hat zamkniety
        return (drum_t){ W_NOISE, 127, 127, 70, 0, 35 };
    case 46:                                            // hi-hat otwarty
        return (drum_t){ W_NOISE, 127, 127, 70, 0, 300 };
    case 49: case 51: case 52: case 55: case 57: case 59:   // talerze
        return (drum_t){ W_NOISE, 112, 112, 80, 0, 1000 };
    case 41: case 43: case 45: case 47: case 48: case 50:   // tomy
        return (drum_t){ W_TRI, (uint8_t)(n + 10), (uint8_t)(n - 2), 120, -13730, 300 };
    default:
        return (drum_t){ W_NOISE, (uint8_t)(n + 30 > 127 ? 127 : n + 30), 0, 90, 0, 80 };
    }
}

static void drum_on(uint8_t note, uint8_t vel)
{
    drum_t d = drum_lookup(note);

    if (note == 42 || note == 44)                       // zamkniety hi-hat dlawi otwarty
        for (int i = 0; i < SYNTH_VOICES; i++)
            if (S.v[i].drum && S.v[i].note == 46 && S.v[i].stage != ENV_IDLE)
                S.v[i].dcoef = exp_coef_n(ms_to_samples(15));

    voice_t *v = voice_alloc(DRUM_CH, note, 1);
    v->ch          = DRUM_CH;
    v->note        = note;
    v->wave        = d.wave;
    v->gate        = 0;                                  // jednostrzalowy: note off ignorowany
    v->held        = 0;
    v->drum        = 1;
    v->arp         = 0;
    v->env         = ENV_MAX;                            // natychmiastowy atak
    v->stage       = ENV_DECAY;
    v->vel_gain    = (uint16_t)((uint32_t)vel * vel * 65535u / 16129u * d.level / 127u);
    v->pitch_q8    = d.note << 8;
    v->sweep       = (int32_t)(((int64_t)d.sweep * SYNTH_BLOCK - (int64_t)S.fs / 2) / (int64_t)S.fs);   // na blok, zaokraglone
    v->pitch_floor = d.floor << 8;
    v->dcoef       = exp_coef_n(ms_to_samples(d.decay_ms));
}

// --- arpeggiator ---

static int arp_voice_valid(uint8_t ch)
{
    channel_t *c = &S.ch[ch];
    if (c->arp_voice < 0)
        return 0;
    voice_t *v = &S.v[c->arp_voice];
    return v->arp && v->ch == ch && v->gate && v->stage != ENV_IDLE;
}

static void arp_release(uint8_t ch)
{
    channel_t *c = &S.ch[ch];
    if (arp_voice_valid(ch)) {
        voice_t *v = &S.v[c->arp_voice];
        v->gate  = 0;
        v->arp   = 0;
        v->stage = ENV_RELEASE;
    }
    c->arp_voice = -1;
}

static uint8_t arp_note(const channel_t *c, uint8_t idx)
{
    uint8_t s[ARP_HELD];
    uint8_t n = c->nheld;
    memcpy(s, c->held, n);
    for (uint8_t i = 1; i < n; i++) {                   // sortowanie przez wstawianie
        uint8_t x = s[i], j = i;
        while (j > 0 && s[j - 1] > x) {
            s[j] = s[j - 1];
            j--;
        }
        s[j] = x;
    }
    int note = s[idx % n] + 12 * (idx / n);
    return (uint8_t)(note > 127 ? 127 : note);
}

static void arp_add(uint8_t ch, uint8_t note, uint8_t vel)
{
    channel_t *c = &S.ch[ch];
    for (uint8_t i = 0; i < c->nheld; i++)
        if (c->held[i] == note)
            return;
    if (c->nheld < ARP_HELD)
        c->held[c->nheld++] = note;
    c->arp_vel = vel;
    if (c->nheld == 1) {                                // pierwsza nuta: start od razu
        c->arp_idx   = 0;
        c->arp_dir   = 1;
        c->arp_phase = 0;
        c->arp_voice = (int8_t)(voice_on(ch, note, vel, 1) - S.v);
    }
}

static void arp_remove(uint8_t ch, uint8_t note)
{
    channel_t *c = &S.ch[ch];
    for (uint8_t i = 0; i < c->nheld; i++)
        if (c->held[i] == note) {
            memmove(&c->held[i], &c->held[i + 1], (size_t)(c->nheld - i - 1));
            c->nheld--;
            break;
        }
    if (c->nheld == 0)
        arp_release(ch);
    else
        c->arp_idx %= (uint8_t)(c->nheld * c->arp_oct);
}

static void arp_tick(uint8_t ch)
{
    channel_t *c = &S.ch[ch];
    if (c->arp_mode == ARP_OFF || c->nheld == 0)
        return;
    c->arp_phase += c->arp_inc;
    if (c->arp_phase >= c->arp_inc)                     // brak przepelnienia = brak kroku
        return;

    int len = c->nheld * c->arp_oct, idx = c->arp_idx;
    switch (c->arp_mode) {
    case ARP_UP:     idx = (idx + 1) % len; break;
    case ARP_DOWN:   idx = (idx + len - 1) % len; break;
    case ARP_RANDOM: idx = (int)(rnd() % (uint32_t)len); break;
    default:                                            // ARP_UPDOWN
        if (len == 1) {
            idx = 0;
            break;
        }
        idx += c->arp_dir;
        if (idx >= len) { c->arp_dir = -1; idx = len - 2; }
        if (idx < 0)    { c->arp_dir = 1;  idx = 1; }
        break;
    }
    c->arp_idx = (uint8_t)idx;
    uint8_t note = arp_note(c, (uint8_t)idx);

    if (arp_voice_valid(ch)) {                          // legato: zmiana wysokosci, bez ataku
        voice_t *v = &S.v[c->arp_voice];
        v->note = note;
        if (!c->porta_on)
            v->pitch_q8 = note << 8;
        c->last_note = note;
    } else {                                            // glos ukradziony: nowy
        c->arp_voice = (int8_t)(voice_on(ch, note, c->arp_vel, 1) - S.v);
    }
}

// ===========================================================================
// MIDI
// ===========================================================================

static void note_on(uint8_t ch, uint8_t note, uint8_t vel)
{
    if (ch == DRUM_CH)
        drum_on(note, vel);
    else if (S.ch[ch].arp_mode != ARP_OFF)
        arp_add(ch, note, vel);
    else
        voice_on(ch, note, vel, 0);
}

static void note_off(uint8_t ch, uint8_t note)
{
    channel_t *c = &S.ch[ch];
    if (ch == DRUM_CH)
        return;
    if (c->arp_mode != ARP_OFF)
        arp_remove(ch, note);
    for (int i = 0; i < SYNTH_VOICES; i++) {
        voice_t *v = &S.v[i];
        if (v->gate && !v->arp && !v->drum && v->ch == ch && v->note == note) {
            v->gate = 0;
            if (c->sustain_pedal)
                v->held = 1;
            else
                v->stage = ENV_RELEASE;
        }
    }
}

static void channel_release(uint8_t ch)
{
    channel_t *c = &S.ch[ch];
    c->nheld = 0;
    arp_release(ch);
    for (int i = 0; i < SYNTH_VOICES; i++) {
        voice_t *v = &S.v[i];
        if (v->ch == ch && !v->drum) {
            v->gate = v->held = 0;
            if (v->stage != ENV_IDLE)
                v->stage = ENV_RELEASE;
        }
    }
}

static void control_change(uint8_t ch, uint8_t cc, uint8_t val)
{
    channel_t *c = &S.ch[ch];
    switch (cc) {
    // --- parametry kanalu ---
    case 1:                                    // kolo modulacji
    case 77: c->vib_depth = val; break;        // glebokosc vibrato
    case 5:  set_porta_time(c, val); break;
    case 7:  c->vol  = val; set_gain(c); break;
    case 11: c->expr = val; set_gain(c); break;            // ekspresja: dynamika w ramach CC 7
    case 12: c->pw_base = (uint16_t)(0x0800 + val * 0x0F00 / 16); break;  // ~3%..50%
    case 13: c->pw_lfo_depth = val; break;
    case 20: {                                 // tryb arpeggiatora
        uint8_t mode = (uint8_t)(val * 5 / 128);
        if (mode == ARP_OFF && c->arp_mode != ARP_OFF) {
            c->nheld = 0;
            arp_release(ch);
        }
        c->arp_mode = mode;
        break;
    }
    case 21: set_arp_rate(c, val); break;
    case 22: c->arp_oct = (uint8_t)(1 + val * 4 / 128); break;
    case 64:                                   // pedal sustain
        c->sustain_pedal = val >= 64;
        if (!c->sustain_pedal)
            for (int i = 0; i < SYNTH_VOICES; i++)
                if (S.v[i].held && S.v[i].ch == ch) {
                    S.v[i].held  = 0;
                    S.v[i].stage = ENV_RELEASE;
                }
        break;
    case 65: c->porta_on = val >= 64; break;
    case 70: set_program(c, (uint8_t)(val * 6 / 128)); break;
    case 72: c->rel_coef = exp_coef(val); break;
    case 73: set_attack(c, val); break;
    case 75: c->dec_coef = exp_coef(val); break;
    case 79: c->sus_level = ENV_MAX / 127 * val; break;

    // --- parametry globalne (dowolny kanal) ---
    case 14: S.flt_lfo_inc = lfo_inc(100u + val * 157u); break;  // 0.1..20 Hz
    case 15: S.flt_lfo_depth = val; break;
    case 16: set_filter_mode(val); break;
    case 71: set_resonance(val); break;
    case 74: set_cutoff(val); break;
    case 76: S.vib_inc = lfo_inc(500u + val * 90u); break;       // 0.5..12 Hz
    case 85: set_echo_time(val); break;
    case 86: S.echo_fb = val * 55705 / 127; break;               // 0..0.85
    case 87: S.cho_inc = lfo_inc(100u + val * 39u); break;       // 0.1..5 Hz
    case 88: S.crush_bits = (uint8_t)(16 - val * 14 / 127); break;  // 16..2 bity
    case 89: S.crush_div = (uint8_t)(1 + val * 31 / 127); break;    // co 1..32 probki
    case 91: S.echo_mix = val * 2; break;
    case 93: S.cho_mix = (uint8_t)(val * 180 / 127); break;

    // --- komunikaty trybu kanalu ---
    case 120:                                  // All Sound Off: cisza natychmiast (wszystko)
        for (int i = 0; i < SYNTH_VOICES; i++) {
            S.v[i].stage = ENV_IDLE;
            S.v[i].env   = 0;
            S.v[i].gate  = S.v[i].held = S.v[i].arp = 0;
        }
        for (int k = 0; k < NCH; k++) {
            S.ch[k].nheld     = 0;
            S.ch[k].arp_voice = -1;
        }
        break;
    case 121:                                  // Reset All Controllers
        c->bend = 0;
        c->vib_depth = 0;
        c->pw_lfo_depth = 0;
        c->expr = 127;
        set_gain(c);
        S.flt_lfo_depth = 0;
        control_change(ch, 64, 0);
        break;
    case 123: channel_release(ch); break;      // All Notes Off
    }
}

void synth_midi(uint8_t status, uint8_t d1, uint8_t d2)
{
    uint8_t ch = status & 0x0F;
    d1 &= 0x7F;
    d2 &= 0x7F;
    switch (status & 0xF0) {
    case 0x90:
        if (d2)
            note_on(ch, d1, d2);
        else
            note_off(ch, d1);      // note on z velocity 0 = note off
        break;
    case 0x80: note_off(ch, d1); break;
    case 0xB0: control_change(ch, d1, d2); break;
    case 0xC0: if (ch != DRUM_CH) set_program(&S.ch[ch], d1); break;
    case 0xE0: S.ch[ch].bend = (int16_t)(((d2 << 7) | d1) - 8192); break;
    }
}

// ===========================================================================
// Renderowanie
// ===========================================================================

static inline int32_t lfo_tri(uint32_t phase)  // -32768..32767
{
    uint32_t p = phase >> 16;
    return (int32_t)(p < 32768u ? p * 2u : (65535u - p) * 2u) - 32768;
}

static inline void env_step(voice_t *v, const channel_t *c)
{
    switch (v->stage) {
    case ENV_ATTACK:
        v->env += c->att_rate;
        if (v->env >= ENV_MAX) {
            v->env   = ENV_MAX;
            v->stage = ENV_DECAY;
        }
        break;
    case ENV_DECAY:
        if (v->drum) {
            v->env = (int32_t)(((int64_t)v->env * v->dcoef) >> 30);
            if (v->env < ENV_FLOOR) {
                v->env   = 0;
                v->stage = ENV_IDLE;
            }
        } else {
            int32_t d = v->env - c->sus_level;
            v->env    = c->sus_level + (int32_t)(((int64_t)d * c->dec_coef) >> 30);
        }
        break;
    case ENV_RELEASE:
        v->env = (int32_t)(((int64_t)v->env * c->rel_coef) >> 30);
        if (v->env < ENV_FLOOR) {
            v->env   = 0;
            v->stage = ENV_IDLE;
        }
        break;
    }
}

static inline int32_t chorus_tap(int32_t d_q8)
{
    uint32_t r  = (S.cho_pos - (uint32_t)(d_q8 >> 8)) & (CHORUS_LEN - 1);
    int32_t  fr = d_q8 & 0xFF;
    int32_t  a  = chorus_buf[r];
    int32_t  b  = chorus_buf[(r - 1) & (CHORUS_LEN - 1)];   // probka starsza
    return a + (((b - a) * fr) >> 8);
}

static void render_block(int16_t *out, int n)
{
    int32_t acc[SYNTH_BLOCK] = {0};

    // --- parametry sterujace, raz na blok ---
    S.vib_phase     += S.vib_inc;
    S.pwl_phase     += S.pwl_inc;
    S.flt_lfo_phase += S.flt_lfo_inc;
    S.cho_phase     += S.cho_inc;
    int32_t vib = lfo_tri(S.vib_phase);
    int32_t pwl = lfo_tri(S.pwl_phase);
    int32_t cut = S.flt_cut_q8 + ((lfo_tri(S.flt_lfo_phase) * S.flt_lfo_depth * 3) >> 11);
    int32_t f_target = cutoff_to_f(cut);

    for (uint8_t ch = 0; ch < NCH; ch++)
        arp_tick(ch);

    if (S.echo_len != S.echo_len_target) {      // plynna zmiana czasu echa (jak tasma)
        int32_t d = S.echo_len_target - S.echo_len, step = d / 16;
        S.echo_len += step ? step : (d > 0 ? 1 : -1);
    }

    uint8_t active = 0;
    for (int k = 0; k < SYNTH_VOICES; k++) {
        voice_t *v = &S.v[k];
        if (v->stage == ENV_IDLE)
            continue;
        active++;
        const channel_t *c = &S.ch[v->ch];

        // wysokosc: opadanie perkusji / portamento / skok
        int32_t pitch;
        if (v->drum) {
            v->pitch_q8 += v->sweep;
            if (v->pitch_q8 < v->pitch_floor)
                v->pitch_q8 = v->pitch_floor;
            pitch = v->pitch_q8;
        } else {
            int32_t target = v->note << 8;
            if (!c->porta_on) {
                v->pitch_q8 = target;
            } else if (v->pitch_q8 < target) {
                v->pitch_q8 += c->porta_rate;
                if (v->pitch_q8 > target) v->pitch_q8 = target;
            } else if (v->pitch_q8 > target) {
                v->pitch_q8 -= c->porta_rate;
                if (v->pitch_q8 < target) v->pitch_q8 = target;
            }
            pitch = v->pitch_q8 + c->bend / 16 + ((vib * c->vib_depth) >> 15);
            v->wave = c->wave;
        }
        v->inc = pitch_to_inc(pitch);

        int32_t pw = c->pw_base + ((pwl * c->pw_lfo_depth) >> 8);
        if (pw < 0x0400) pw = 0x0400;
        if (pw > 0xFC00) pw = 0xFC00;
        uint32_t vg = ((uint32_t)v->vel_gain * c->gain) >> 16;   // velocity * glosnosc kanalu
        uint8_t  wave = v->wave;
        unsigned tap  = wave == W_METAL ? 6 : 1;                 // krotki LFSR = metaliczny

        for (int i = 0; i < n; i++) {
            env_step(v, c);
            uint32_t old = v->phase;
            v->phase += v->inc;
            uint32_t p = v->phase >> 16;
            int32_t  s;

            switch (wave) {
            case W_PULSE:
                s = p < (uint32_t)pw ? AMP_SQUARE : -AMP_SQUARE;
                break;
            case W_TRI:
                s = (int32_t)(p < 32768u ? p * 2u : (65535u - p) * 2u) - 32768;
                break;
            case W_SAW:
                s = (int32_t)p - 32768;
                break;
            default:  // W_NOISE / W_METAL: LFSR taktowany 16 razy na okres nuty
                if ((old ^ v->phase) >> 28) {
                    uint16_t fb = (v->lfsr ^ (v->lfsr >> tap)) & 1u;
                    v->lfsr     = (uint16_t)((v->lfsr >> 1) | (fb << 14));
                }
                s = (v->lfsr & 1u) ? AMP_SQUARE : -AMP_SQUARE;
                break;
            }

            int32_t g = (int32_t)(((uint32_t)(v->env >> 8) * vg) >> 16);
            acc[i] += (s * g) >> 16;
        }
    }

    // --- filtr na sumie glosow; f interpolowane w bloku, zeby nie bylo "schodkow" ---
    int32_t f = S.flt_f, df = (f_target - f) / n;
    int32_t q = S.flt_q, comp = S.flt_comp, low = S.flt_low, band = S.flt_band;
    uint8_t mode = S.flt_mode;

    for (int i = 0; i < n; i++) {
        int32_t x = acc[i];
        if (mode != FLT_OFF) {
            int32_t high = 0;
            x = (int32_t)(((int64_t)x * comp) >> 16);
            f += df;
            for (int os = 0; os < 2; os++) {
                low  += (int32_t)(((int64_t)f * band) >> 16);
                high  = x - low - (int32_t)(((int64_t)q * band) >> 16);
                band += (int32_t)(((int64_t)f * high) >> 16);
                if (band >  FLT_LIM) band =  FLT_LIM;
                if (band < -FLT_LIM) band = -FLT_LIM;
                if (low  >  FLT_LIM) low  =  FLT_LIM;
                if (low  < -FLT_LIM) low  = -FLT_LIM;
            }
            x = mode == FLT_LP ? low : mode == FLT_BP ? band : high;
        }
        acc[i] = x;
    }
    S.flt_f    = f_target;
    S.flt_low  = low;
    S.flt_band = band;

    // --- glosnosc + efekty: bitcrusher -> chorus -> echo ---
    int32_t e0  = S.cho_base + ((lfo_tri(S.cho_phase) * (S.cho_mod >> 8)) >> 7);
    int32_t e1  = S.cho_base + ((lfo_tri(S.cho_phase + 0x80000000u) * (S.cho_mod >> 8)) >> 7);
    int32_t d0  = S.cho_d[0], dd0 = (e0 - d0) / n;
    int32_t d1  = S.cho_d[1], dd1 = (e1 - d1) / n;
    int32_t cmix = S.cho_mix;

    for (int i = 0; i < n; i++) {
        int32_t x = (int32_t)(((int64_t)acc[i] * MASTER_GAIN) >> 16);

        // bitcrusher: zmniejszenie czestotliwosci probkowania i rozdzielczosci
        if (S.crush_div > 1) {
            if (S.crush_cnt == 0)
                S.crush_hold = x;
            x = S.crush_hold;
            if (++S.crush_cnt >= S.crush_div)
                S.crush_cnt = 0;
        }
        if (S.crush_bits < 16)
            x = sat16(x) & ~((1 << (16 - S.crush_bits)) - 1);

        // chorus: dwa zaczepy z przeciwna faza LFO
        chorus_buf[S.cho_pos] = (int16_t)sat16(x);
        if (cmix) {
            d0 += dd0;
            d1 += dd1;
            int32_t wet = (chorus_tap(d0) + chorus_tap(d1)) >> 1;
            x = (x * (256 - cmix / 2) + wet * cmix) >> 8;
        }
        S.cho_pos = (uint16_t)((S.cho_pos + 1) & (CHORUS_LEN - 1));

        // echo: bufor probkowany fs/ECHO_DECIM (srednia z ECHO_DECIM probek), wyjscie interpolowane
        S.echo_acc += x;
        if (++S.echo_ph == ECHO_DECIM) {
            S.echo_ph = 0;
            int32_t  in = S.echo_acc / ECHO_DECIM;
            uint32_t r  = (S.echo_w + ECHO_LEN - (uint32_t)S.echo_len) % ECHO_LEN;
            int32_t  dl = echo_buf[r];
            S.echo_acc  = 0;
            echo_buf[S.echo_w] = (int16_t)sat16(in + (int32_t)(((int64_t)dl * S.echo_fb) >> 16));
            S.echo_w    = (uint16_t)(S.echo_w + 1 == ECHO_LEN ? 0 : S.echo_w + 1);
            S.echo_prev = S.echo_cur;
            S.echo_cur  = dl;
        }
        if (S.echo_mix) {
            int32_t eo = S.echo_prev + (S.echo_cur - S.echo_prev) * S.echo_ph / ECHO_DECIM;
            x += (eo * S.echo_mix) >> 8;
        }

        out[i] = (int16_t)soft_limit(x);
    }
    S.cho_d[0] = e0;
    S.cho_d[1] = e1;
    synth_voices_active = active;
}

void synth_render(int16_t *out, int n)
{
    while (n > 0) {
        int chunk = n > SYNTH_BLOCK ? SYNTH_BLOCK : n;
        render_block(out, chunk);
        out += chunk;
        n -= chunk;
    }
}
