# STM32 Chiptune

Polifoniczny syntezator chiptune na **STM32F103C8 (Blue Pill)**, widoczny w komputerze jako urządzenie **USB MIDI** (bez sterowników), z klasycznym wejściem **MIDI DIN** i odtwarzaczem utworów zapisanych we flashu. Napisany bare metal na CMSIS, bez HAL i Arduino.

- 8 głosów wspólnych dla wszystkich kanałów, przydział z kradzieżą najcichszego / najstarszego
- **wielobarwność:** każdy z 16 kanałów MIDI ma własne brzmienie (fala, ADSR, vibrato, wypełnienie, głośność i ekspresja, pitch bend, sustain)
- **perkusja na kanale 10:** stopa, werbel, klaskanie, hi-hat zamknięty i otwarty (z dławieniem), talerze, tomy, rimshot
- **arpeggiator** w każdym kanale: w górę, w dół, góra-dół, losowo, 1–4 oktawy, 2–50 kroków/s (legato, jak w trackerach)
- **portamento** (glide) w każdym kanale
- fale: prostokąt 50% / 25% / 12,5%, trójkąt, piła, szum (LFSR taktowany wysokością nuty), szum metaliczny (perkusja)
- obwiednia ADSR (atak liniowy, decay/release wykładniczy)
- vibrato (kółko modulacji), pitch bend ±2 półtony, pedał sustain
- modulacja wypełnienia prostokąta (PWM sweep)
- filtr rezonansowy state-variable (LP / BP / HP) za mikserem, z własnym LFO
- **efekty:** bitcrusher (bity i próbkowanie), chorus (dwa zaczepy), echo lo-fi do 450 ms ze sprzężeniem
- łagodny limiter na wyjściu zamiast twardego obcinania
- wyjście: PWM 96 kHz na PA8 (750 poziomów, ~9,5 bitu), próbkowanie 48 000 Hz, DMA z buforem kołowym

## Podłączenie

### Filtr wyjściowy: pasywny RC

![Schemat pasywnego filtra wyjściowego](docs/filtr_pasywny_schemat.svg)

```
PA8 ──[1k]──┬──[10k]──┬──┤├──── wyjście liniowe (L i R razem)
           10nF       1nF  10µF        albo wejście modułu PAM8403
            │          │
GND ────────┴──────────┴──────── GND
```

- Dwa człony RC tłumią nośną PWM 96 kHz o 26 dB. Kondensator 10 µF usuwa składową stałą (1,65 V).
- Przy obciążeniu 10 kΩ pasmo kończy się na 13,3 kHz (−3 dB), a sygnał traci 6,5 dB. Przy wejściu o większej impedancji strata jest mniejsza.
- Sygnał ma impedancję ~11 kΩ: podłącz go do wejścia o dużej impedancji (wzmacniacz, aktywny głośnik, wejście liniowe karty dźwiękowej). Słuchawki wymagają wzmacniacza, np. PAM8403.
- Samym doborem wartości nie da się tego filtra wyraźnie poprawić. Bieguny RC są rzeczywiste, więc szersze pasmo oznacza słabsze tłumienie nośnej, a pierwszy rezystor musi mieć co najmniej ~1 kΩ ze względu na rezystancję pinu (~25–40 Ω, inna przy stanie wysokim i niskim).

### Filtr aktywny (opcjonalnie): Butterworth 4. rzędu

Gdy potrzebne jest pełne pasmo do 20 kHz albo wyjście o niskiej impedancji.

![Schemat aktywnego filtra wyjściowego](docs/filtr_schemat.svg)

Wstępny filtr RC (4,7 kΩ / 220 pF, ~154 kHz) i dwa stopnie Sallen-Key o wzmocnieniu 1 na podwójnym wzmacniaczu rail-to-rail (TLV9062, MCP6022 albo OPA2350, GBW ≥ 10 MHz), zasilanym z pinu 5V Blue Pilla. Wzmacniacz ma przy sobie 100 nF ceramiczny i 10 µF. Kondensatory w filtrze to C0G/NP0 (5 %), rezystory 1 %.

| przy obciążeniu 10 kΩ | pasywny RC | aktywny |
|---|---|---|
| strata przy 1 kHz | 6,5 dB | 0,0 dB |
| −3 dB | 13,3 kHz | 19,9 kHz |
| 15 kHz | −3,6 dB | −0,7 dB |
| obraz tonu 15 kHz (przy 33 kHz) | −17 dB | −24 dB |
| nośna PWM 96 kHz | −26 dB | −55 dB |
| impedancja wyjściowa | ~11 kΩ | ~50 Ω |

![Charakterystyka filtra wyjściowego](docs/filtr_charakterystyka.svg)

- Przy tolerancjach R 1 % i C 5 % punkt −3 dB wypada między 18,8 a 21,0 kHz, przerost nie przekracza +0,2 dB, a nośna jest tłumiona co najmniej o 53 dB (Monte Carlo, 2000 losowań).
- Składowa stała 1,65 V przechodzi przez filtr (wzmocnienie 1); usuwa ją dopiero kondensator 10 µF na wyjściu.
- Filtr aktywny jest tylko policzony (wzmacniacze idealne), nie był budowany ani mierzony.

Obliczenia obu filtrów, schematy i wykres generuje `py tools\filter_calc.py` (sama biblioteka standardowa Pythona). Wartości elementów są w słownikach `PASSIVE` i `ACTIVE`; po ich zmianie skrypt przelicza charakterystyki i rysuje schematy od nowa.

USB: złącze Blue Pilla. Programowanie: ST-Link na SWD (SWDIO, SWCLK, GND, 3V3).

### Dźwięk przez USB

Poza MIDI płytka udostępnia przez USB wejście audio (USB Audio Class 1.0, bez sterowników), widoczne w Windows jako mikrofon „STM32 Chiptune”. Można nagrywać syntezator prosto w programie muzycznym albo w Audacity, bez filtra RC i karty dźwiękowej.

- Mono, 16 bitów, 48 000 Hz, czyli tyle, ile zwykle ma mikser Windows: dźwięk nie jest przeliczany.
- Strumień idzie przez izochroniczny endpoint EP2 IN z dwoma buforami, 48 próbek na ramkę 1 ms.
- Ramki odmierza zegar komputera, a próbki kwarc płytki. Kolejka 512 próbek (ok. 10,7 ms) wyrównuje różnicę: gdy jest za pełna albo za pusta, ramka niesie jedną próbkę więcej albo mniej. Taki tryb (endpoint asynchroniczny) przewiduje standard.
- Opóźnienie po stronie płytki to ok. 5 ms.
- Windows zapamiętuje format mikrofonu dla danego urządzenia. Dlatego przy zmianie formatu audio zmienia się też numer seryjny USB (teraz `CT-48K`). Windows widzi wtedy nowe urządzenie, a stary wpis, np. z wersji 35 kHz, można usunąć w Menedżerze urządzeń (Widok → Pokaż ukryte urządzenia).
- Gdy komputer nie nagrywa, interfejs audio jest wyłączony, a procesor nie ma dodatkowej pracy.
- Liczniki `usb_audio_frames` i `usb_audio_underruns` (niedobory próbek) można podejrzeć przez SWD.
- `py tools\usb_audio_test.py` nagrywa z tego mikrofonu, grając nuty przez USB MIDI, i sprawdza wysokość, akord oraz przerwy w strumieniu. `--song N` nagrywa utwór N z flasha.

### Wejście MIDI (DIN-5)

Standardowy obwód wejściowy MIDI z optoizolatorem 6N138:

![Schemat wejścia MIDI DIN](docs/midi_wejscie_schemat.svg)

```
gniazdo DIN                                  6N138
  pin 4 ──[220Ω]──────────────┬───────── 2 (anoda diody LED)
                           1N4148 (katoda do pinu 2)
  pin 5 ──────────────────────┴───────── 3 (katoda diody LED)
  pin 2: niepodłączony (ekran)
                                  5 V ── 8 (VCC, pin 5V Blue Pilla)
                    3,3 V ──[1k]──────── 6 (wyjście) ──── PA10
                                         7 ──[10k]── GND (szybsze zbocza; można pominąć)
                                  GND ── 5 (GND)
```

- 6N138 zasilaj z 5 V, bo jest specyfikowany od 4,5 V. Wyjście ma otwarty kolektor, więc podciąganie do 3,3 V daje poprawne poziomy dla PA10. Zamiast niego można użyć H11L1, który działa już od 3 V; ma inny układ wyprowadzeń, więc sprawdź go w karcie katalogowej.
- Kondensator 100 nF między pinami 8 i 5 (tuż przy 6N138) odsprzęga zasilanie optoizolatora.
- Dioda 1N4148 chroni diodę LED optoizolatora przy odwrotnej polaryzacji.
- Podciąganie 1 kΩ do 3,3 V jest zalecane. Firmware włącza też wewnętrzne (ok. 40 kΩ), ale przy samym nim zbocza są za wolne na 31 250 b/s.
- PA10 to USART1 RX, ustawiony na 31 250 b/s, 8N1. Przerwanie UART ma najwyższy priorytet, więc liczenie dźwięku nie gubi bajtów.
- Parser obsługuje running status, komunikaty czasu rzeczywistego (zegar, active sensing) wtrącone w środek innych i pomija SysEx.
- Komunikaty z DIN i z USB trafiają do tej samej kolejki, więc oba wejścia działają jednocześnie. Gdy kolejka się zapełnia, USB każe komputerowi zaczekać (NAK), więc komunikaty nie giną.
- **Zerwane połączenie nie zostawia wiszących nut.** Jeśli nadajnik DIN wysyła Active Sensing i zamilknie na ponad 330 ms, jego nuty są zwalniane. Tak samo dzieje się z nutami z USB po wyjęciu kabla (gdy płytka ma inne zasilanie), uśpieniu komputera albo resecie magistrali. Nadajnik DIN bez Active Sensing nie daje się tak wykryć.
- Wymagany kwarc 8 MHz na płytce. Bez niego dioda szybko miga i nic się nie dzieje.

## Budowanie i wgrywanie

```powershell
pio run
```

```powershell
pio run -t upload
```

(PlatformIO, platforma `ststm32`, framework `cmsis`.)

## Jak sprawdzić

1. Po resecie grane jest krótkie arpeggio (C–E–G–C). To test toru audio bez komputera.
2. Dioda PC13 miga powoli, dopóki komputer nie skonfiguruje urządzenia USB, potem gaśnie. Świeci, gdy gra jakiś głos.
3. W systemie pojawia się urządzenie MIDI **STM32 Chiptune**. Wybierz je jako wyjście MIDI w DAW albo w dowolnym programie z klawiaturą MIDI (np. VMPK) i graj.

## Zrzut próbek przez ST-Link (bez wyjścia audio)

Skrypt [tools/capture.py](tools/capture.py) łączy się z płytką przez SWD (OpenOCD z pakietów PlatformIO) i nagrywa dźwięk z syntezatora do pliku WAV. Wyjście audio i USB nie są do tego potrzebne.

```powershell
py tools\capture.py --play
```

```powershell
py tools\capture.py --note 69 --program 3 --seconds 1
```

- Pierwsza komenda gra melodię demo: arpeggio każdą falą, akord i A4 z vibrato. Wynik trafia do `capture.wav`.
- Druga gra pojedynczą nutę: `--note` to numer MIDI, `--program` to kształt fali 0–5.
- Na koniec skrypt wypisuje szczyt sygnału i zmierzony koszt bloku w cyklach CPU.

Jak to działa: skrypt wpisuje zdarzenia MIDI do struktury `cap` w RAM ([src/capture.c](src/capture.c)). Przerwanie audio renderuje fragmenty po 2048 próbek szybciej niż w czasie rzeczywistym, a skrypt je odczytuje. Czas jest liczony w blokach, więc wolny odczyt przez ST-Link nie gubi próbek. W czasie zrzutu wyjście PWM milczy, a MIDI z USB i DIN trafia do syntezatora między fragmentami, więc nie graj w tym czasie.

Firmware ustawia `DBGMCU_CR_DBG_SLEEP`. Bez tego `__WFI()` wyłącza zegar HCLK i ST-Link nie może się połączyć z działającym programem. Jeśli kiedyś wgrasz program bez tej flagi, a ST-Link nie ma podłączonego pinu RESET: przełóż BOOT0 na 1, naciśnij RESET, wgraj, przełóż BOOT0 z powrotem na 0 i znowu naciśnij RESET.

## Mapa MIDI

Każdy z 16 kanałów ma własne brzmienie. Domyślne programy:

| Kanał | 1 | 2 | 3 | 4 | 5 | 6 | 7–9, 11–16 | 10 |
|---|---|---|---|---|---|---|---|---|
| Brzmienie | prostokąt 50% | prostokąt 25% | trójkąt | szum | piła | prostokąt 12,5% | prostokąt 50% | perkusja |

### Parametry kanału (działają tylko na kanał, na którym przyszły)

| Komunikat | Działanie |
|---|---|
| Program Change 0–5 | 0 prostokąt 50%, 1 prostokąt 25%, 2 prostokąt 12,5%, 3 trójkąt, 4 piła, 5 szum |
| CC 1 (modulacja), CC 77 | głębokość vibrato (do ±½ półtonu) |
| CC 5 | czas portamento (5 ms … 2 s na oktawę) |
| CC 7 | głośność kanału |
| CC 11 (ekspresja) | dynamika w ramach głośności kanału (127 = pełna, wartość po starcie) |
| CC 12 | wypełnienie prostokąta (~3% … 50%) |
| CC 13 | głębokość modulacji wypełnienia (PWM sweep, ~0,8 Hz) |
| CC 20 | arpeggiator: 0–25 wyłączony, 26–51 w górę, 52–76 w dół, 77–102 góra-dół, 103–127 losowo |
| CC 21 | szybkość arpeggiatora (2 … 50 kroków/s) |
| CC 22 | zakres arpeggiatora: 1, 2, 3 albo 4 oktawy |
| CC 64 | pedał sustain |
| CC 65 | portamento wł./wył. (≥ 64 = wł.) |
| CC 70 | kształt fali gałką (6 stref, jak Program Change) |
| CC 72 / 73 / 75 | czas release / attack / decay (1 ms … 4 s) |
| CC 79 | poziom sustain |
| CC 121 / 123 | Reset Controllers (m.in. CC 11 wraca do 127) / All Notes Off (dla kanału) |
| Pitch Bend | ±2 półtony |

### Parametry globalne (z dowolnego kanału)

| Komunikat | Działanie |
|---|---|
| CC 14 | szybkość LFO filtra (0,1 … 20 Hz) |
| CC 15 | głębokość LFO filtra (do ±2 oktaw) |
| CC 16 | tryb filtra: 0–31 wyłączony, 32–63 LP, 64–95 BP, 96–127 HP |
| CC 71 | rezonans filtra (Q 0,7 … 10) |
| CC 74 | cutoff filtra (33 Hz … ~9 kHz) |
| CC 76 | szybkość vibrato (0,5 … 12 Hz) |
| CC 85 | czas echa (20 … 450 ms, zmiana płynna jak w taśmie) |
| CC 86 | sprzężenie echa (0 … 0,85) |
| CC 87 | szybkość chorusa (0,1 … 5 Hz) |
| CC 88 | bitcrusher: rozdzielczość (0 = 16 bitów, 127 = 2 bity) |
| CC 89 | bitcrusher: próbkowanie (0 = pełne, 127 = co 32. próbka) |
| CC 91 | głośność echa (0 = wyłączone) |
| CC 93 | głębokość chorusa (0 = wyłączony) |
| CC 120 | All Sound Off (wszystkie kanały) |

Po starcie filtr jest w trybie LP, w pełni otwarty i bez rezonansu, a wszystkie efekty są wyłączone. Brzmienie kanału 1 jest więc takie jak przed dodaniem tych funkcji.

### Perkusja (kanał 10, numeracja GM)

| Nuta | Instrument | Jak zrobiony |
|---|---|---|
| 35, 36 | stopa | trójkąt z szybko opadającą wysokością (~330 → 41 Hz) |
| 37, 56 | rimshot / cowbell | szum metaliczny (krótki LFSR) |
| 38, 40 | werbel | szum, 140 ms |
| 39 | klaskanie | szum, 90 ms |
| 42, 44 | hi-hat zamknięty | szum, 35 ms; dławi otwarty hi-hat |
| 46 | hi-hat otwarty | szum, 300 ms |
| 49, 51, 52, 55, 57, 59 | talerze | szum, 1 s |
| 41, 43, 45, 47, 48, 50 | tomy | trójkąt z lekkim opadaniem wysokości |
| inne | „blip” | krótki szum |

Perkusja jest jednostrzałowa (note off nic nie zmienia). Głośność ustawiasz przez CC 7 na kanale 10.

### Arpeggiator

Gdy arpeggiator jest włączony (CC 20), trzymane nuty kanału nie brzmią naraz. Jeden głos przełącza się po nich legato, tak jak w trackerach z C64 czy NES. Przy 30–50 krokach/s daje to charakterystyczny „migoczący akord”. Pierwsza nuta brzmi od razu, a kolejne kroki idą po nutach posortowanych od najniższej, rozszerzonych o kolejne oktawy (CC 22). Z portamento (CC 65) kroki płynnie się przesuwają.

## Efekty

Łańcuch za filtrem: **bitcrusher → chorus → echo**.

- **Bitcrusher:** zaokrągla próbki do 2–16 bitów i trzyma każdą przez 1–32 próbki. Daje brzmienie starych układów i aliasing.
- **Chorus:** dwa zaczepy opóźnienia 7 ± 3 ms, modulowane LFO w przeciwfazie, z interpolacją liniową. Bufor 512 próbek (1 KB).
- **Echo:** bufor 3600 próbek (7 KB) próbkowany z częstotliwością fs/6 = 8 kHz, co daje do 450 ms. Przy zapisie liczona jest średnia z 6 próbek, więc każde odbicie jest trochę ciemniejsze, jak w analogowym delayu. Zmiana czasu (CC 85) przesuwa się płynnie, z charakterystycznym „ślizgiem” wysokości.

Na końcu jest **limiter**: do −2,5 dB pełnej skali nie zmienia sygnału, a głośniejsze szczyty łagodnie ścisza, zamiast je obcinać.

## Filtr

- **Typ:** state-variable (Chamberlin), jeden filtr na sumie wszystkich głosów, jak w SID. Daje naraz LP, BP i HP; tryb wybiera tylko, które wyjście jest używane.
- **Oversampling 2×:** filtr jest liczony dwa razy na próbkę. Przy ograniczeniu współczynnika `f ≤ 0,8` jest stabilny dla każdego rezonansu (warunek f² + 2fq < 4) i sięgałby około 12,6 kHz; gałka cutoff kończy się na ~9,4 kHz.
- **Cutoff w jednostkach nut:** LFO i gałka działają w skali muzycznej. Na przykład ±1 oktawa to od 500 Hz do 2 kHz, a nie od 500 do 1500 Hz. Współczynnik `f` jest brany z tablicy 128 nut, liczonej raz przy starcie, i interpolowany liniowo wewnątrz bloku, żeby nie było „schodków”.
- **Kompensacja głośności przy rezonansie:** wejście filtra jest mnożone przez √(q/1,414). Przy Q = 10 pasmo jest ściszone o około 11,5 dB, a szczyt rezonansu wypada na około +8,5 dB zamiast +20 dB, więc akordy się nie przesterowują.

Test na płytce (przez SWD) sprawdza charakterystykę LP, HP i BP, rezonans, okres LFO filtra oraz stabilność przy 6 głosach i skrajnych ustawieniach. Nagrania zapisuje w `.pio\filter_test`.

```powershell
py tools\filter_test.py
```

## Utwory we flashu

Odtwarzacz działa jak sekwencer sterowany standardowymi komunikatami systemowymi MIDI, z gniazda DIN albo z USB:

| Komunikat | Bajty | Działanie |
|---|---|---|
| Song Select | `F3 nn` | wybiera utwór `nn` (sam nie startuje) |
| Start | `FA` | gra wybrany utwór od początku |
| Stop | `FC` | zatrzymuje i wycisza |
| Continue | `FB` | wznawia od miejsca zatrzymania |

Po włączeniu gra tylko melodyjka startowa, a odtwarzacz czeka na Start. Po końcu utworu się zatrzymuje. RESET to zwykły reset.

| Nr | Utwór | Długość | Źródło i licencja |
|---|---|---|---|
| 0 | Petzold (dawniej przypisywany Bachowi): Menuet G-dur, BWV Anh. 114 | 0:44 | Mutopia Project, domena publiczna |
| 1 | J. S. Bach: Inwencja nr 1 C-dur, BWV 772 | 1:06 | Mutopia Project, **CC BY-SA 3.0** |
| 2 | E. Satie: Gymnopédie nr 1 | 2:21 | Mutopia Project, domena publiczna |
| 3 | S. Joplin: The Entertainer | 4:13 | Mutopia Project, domena publiczna |
| 4 | S. Joplin: Maple Leaf Rag | 2:24 | Mutopia Project, domena publiczna |

Zwykłe MIDI działa przy tym dalej, więc można grać razem z utworem.

Dodawanie utworów: wrzuć plik `.mid` do `midi/`, dopisz go do listy `SONGS` w `tools/midi2c.py` (programy, głośności, echo, chorus) i uruchom `py tools\midi2c.py`, który wygeneruje `src/songs.c`. Z pliku brane są tylko nuty. Ścieżka o najwyższych średnio nutach idzie na kanał 1, pozostałe na kanał 3. Czas jest kwantowany do bloków po 1,33 ms. Jedna nuta zajmuje ok. 8 B (zdarzenia włączenia i wyłączenia). `py tools\midi2c.py --info` pokazuje statystyki pliku, w tym maksymalną liczbę jednocześnie brzmiących nut; syntezator ma 8 głosów.

Utwory zajmują 52 KB flasha, więc na płytce z prawdziwym 64 KB trzeba zostawić tylko krótsze.

## Testy i nagrania z płytki

Większość skryptów działa przez ST-Link (SWD), bez wyjścia audio i bez USB. Wyjątki: `usb_audio_test.py`, `songs_render.py --usb` i `stack_usage.py --usb` potrzebują USB, a `host_test.py`, `filter_calc.py`, `midi_in_schematic.py` i `midi2c.py` działają na samym komputerze.

Testy efektów, filtra, parsera DIN i odtwarzacza można uruchomić bez płytki, na Linuksie albo w WSL z `gcc`. Nie obejmują USB, UART, DMA ani obciążenia CPU:

```bash
python3 tools/host_test.py
```

GitHub Actions przy każdym pushu uruchamia te testy, sprawdza zgodność `songs.c` z `midi2c.py` i buduje firmware.

| Skrypt | Co robi |
|---|---|
| `python3 tools/host_test.py [unit din fx filter]` | testy na PC, bez płytki; `--peaks` podaje szczyty utworów |
| `py tools\capture.py` | nagrywa melodię demo albo pojedynczą nutę do `capture.wav` |
| `py tools\filter_test.py` | testy filtra (22 sprawdzenia) |
| `py tools\fx_test.py` | testy wielobarwności, perkusji, arpeggiatora, portamento, bitcrushera, chorusa, echa i wszystkiego naraz (24 sprawdzenia) |
| `py tools\stack_usage.py` | mierzy zajęty RAM i maksymalną głębokość stosu |
| `py tools\showcase.py --play` | renderuje 30-sekundowy utwór pokazowy do `showcase.wav` i go odtwarza |
| `py tools\demos.py [nazwa...]` | demka z klasyki do `demos\*.wav`: `grieg`, `toccata`, `elise`, `canon`, `bumblebee` (`--list` wypisuje opisy) |
| `py tools\usb_audio_test.py` | wymaga USB: nagrywa z mikrofonu „STM32 Chiptune” i sprawdza dźwięk (4 sprawdzenia) |
| `py tools\din_test.py` | test parsera wejścia MIDI DIN i sterowania odtwarzaczem; bajty wstrzykiwane przez SWD, bez samego UART (10 sprawdzeń) |
| `py tools\filter_calc.py` | przelicza filtr wyjściowy (pasywny i aktywny, z tolerancjami) i zapisuje `docs\filtr_pasywny_schemat.svg`, `docs\filtr_schemat.svg` oraz `docs\filtr_charakterystyka.svg` |
| `py tools\midi_in_schematic.py` | rysuje schemat wejścia MIDI DIN do `docs\midi_wejscie_schemat.svg` |
| `py tools\songs_render.py [nr...]` | nagrywa utwory z flasha (gra je odtwarzacz w firmware) do `songs\*.wav`; `--max 60` przycina każdy do 60 s; `--usb` nagrywa z mikrofonu USB w czasie rzeczywistym (kilka razy szybciej niż zrzut SWD; brzmienie to samo, ale kształt fali nie jest powtarzalny co do próbki, bo fazy oscylatorów zależą od wcześniejszego grania) |

## Budowa kodu

| Plik | Rola |
|---|---|
| `src/synth.c` | silnik syntezatora: czyste C bez zależności sprzętowych |
| `src/audio_out.c` | TIM1 (PWM, RCR=1) + DMA1 kanał 5, renderowanie w przerwaniach half/complete |
| `src/usb_midi.c` | minimalny stos USB device: enumeracja EP0, bulk OUT EP1 z pakietami USB-MIDI, izochroniczny EP2 IN ze strumieniem audio |
| `src/midi_queue.c` | kolejka komunikatów USB i DIN → przerwanie audio (stan syntezatora zmienia tylko jeden kontekst) |
| `src/player.c` | odtwarzacz utworów z flasha i rozdział wejścia MIDI (systemowe do odtwarzacza, reszta do syntezatora) |
| `src/songs.c` | utwory, wygenerowane przez `tools/midi2c.py` |
| `src/midi_din.c` | wejście MIDI DIN: USART1 RX na PA10 i parser strumienia bajtów |
| `src/main.c` | zegary 72 MHz, SysTick, dioda, melodyjka startowa |

Priorytety przerwań: UART MIDI (0) > USB (1) > DMA audio i SysTick (2). USB musi być wyżej niż audio: przerwanie audio trwa do ~0,9 ms, a gdy obsługa EP0 na nie czekała, kolejny pakiet SETUP od hosta ginął i w ok. 10–20% enumeracji Windows pomijał numer seryjny albo zgłaszał dla mikrofonu błąd 10. Obsługa USB trwa kilka µs, więc audio prawie nie traci czasu (zmierzone: bez trzasków i niedoborów).

Obciążenie CPU: zmienne `audio_cycles_last` i `audio_cycles_max` (cykle na blok 64 próbek) można podejrzeć w debuggerze. Budżet to 96 000 cykli na blok (1,33 ms). Zmierzone przy 48 kHz: 59–65% przy 8 głosach z filtrem i wszystkimi efektami, 60–62% w utworach z flasha, a w czasie rzeczywistym z równoczesnym nagrywaniem przez USB najwyżej 68%. Pomiary są sprzed dodania limitera.

Pamięć (statycznie): 16 976 B z 20 480 B RAM (83%; kolejka audio USB zajmuje 1 KB), 69,6 KB ze 128 KB flasha (53%, z tego 53 KB to utwory). Stos w najgorszym zmierzonym przypadku zajmuje 668 B, a nigdy nieużyte pozostaje 2,9 KB. Najwięcej zajmują bufor echa (7 KB), bufor zrzutu SWD (4,2 KB, tylko do testów), stan syntezatora z 16 kanałami (2,5 KB) i bufor chorusa (1 KB).

## Uwagi

- Projekt jest ustawiony na 128 KB flasha (`board_upload.maximum_size` i skrypt linkera `STM32F103CBTX_FLASH.ld` w `platformio.ini`), bo ta płytka je ma: rejestr F_SIZE pokazuje 128 KB, a górne 64 KB sprawdzono zapisem. Na płytce z prawdziwym 64 KB usuń te dwie linie.
- VID/PID `1209:0001` to testowy identyfikator pid.codes, przeznaczony tylko do użytku prywatnego.
- Na Blue Pillu rezystor podciągający D+ ma często 10 kΩ zamiast 1,5 kΩ. Zwykle działa, a jeśli komputer nie widzi urządzenia, wlutuj 1,5 kΩ między PA12 a 3,3 V.
- Po resecie firmware na 10 ms ściąga D+ do masy, żeby komputer ponownie wykrył urządzenie po wgraniu nowego programu.

## Możliwe rozszerzenia

- nowe kształty fali dla wolnych kanałów 7–16 (szum metaliczny, trójkąt NES, fale SID, sinus, fale OPL, tablice falowe jak w Game Boyu); szczegóły i kolejność prac w [docs/plan_ksztalty_fali.md](docs/plan_ksztalty_fali.md)
- obwiednia filtra (osobny filtr w każdym głosie)
- kompresja utworów we flashu (np. krótsze kodowanie note off), żeby zmieściło się ich więcej

## Licencja

Kod i dokumentacja są na licencji [MIT](LICENSE). Nie obejmuje ona utworów z Mutopia Project (`midi/` i dane w `src/songs.c`):

- J. S. Bach, Inwencja nr 1 (`midi/invention1.mid` i `song_invention1`): [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/), z pliku wzięto same nuty i zmieniono brzmienie,
- pozostałe utwory: domena publiczna.
