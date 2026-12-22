# Plan: nowe kształty fali

Stan na 2026-11-24. Plan na przyszłość, nic z tego nie jest jeszcze zrobione.

## Punkt wyjścia

- `set_program` w `src/synth.c` zna 6 programów: 0 prostokąt 50 %, 1 prostokąt 25 %, 2 prostokąt 12,5 %, 3 trójkąt, 4 piła, 5 szum. Numer programu jest brany modulo 6.
- Domyślne programy kanałów (`channel_init`): kanały 1–6 = `{0, 1, 3, 5, 4, 2}`. **Kanały 7–16 (bez 10, perkusja) domyślnie grają ten sam prostokąt 50 %.** Tam jest miejsce na nowe brzmienia.
- Utwory we flashu (`tools/midi2c.py`) i skrypt Das Boot używają tylko programów 0–5, więc dodanie nowych ich nie zmieni.
- Oscylator liczy każdą próbkę w `switch (wave)`; każdy nowy kształt to kolejny `case`.

## Kandydaci

### Etap 1: tanie, w duchu konsol 8-bit (kilka instrukcji na próbkę)

| kształt | wzór | realizacja | brzmienie |
|---|---|---|---|
| Szum metaliczny | NES, krótki tryb szumu | `W_METAL` już jest (krótki LFSR, `tap = 6`), używa go tylko perkusja; wystarczy podpiąć jako program | brzęczący, tonalny szum: talerze, efekty, „robotyczny” bas |
| Trójkąt NES | NES | obecny trójkąt zaokrąglony do 16 schodków (4 bity) | typowy, lekko brzęczący bas NES |
| Fale łączone SID | C64 | bitowe AND piły z prostokątem (albo trójkąta z piłą) | ostre, „nosowe” barwy C64 |
| Prostokąt + oktawa | trik trackerów | suma prostokątów z fazy `p` i `2p` | pełniejszy lead bez zajmowania drugiego głosu |

### Etap 2: nowe barwy, trochę droższe

| kształt | wzór | realizacja | brzmienie |
|---|---|---|---|
| Sinus | — | tabela 256 próbek we flashu (512 B) z interpolacją albo przybliżenie parabolą | miękki flet, czysty sub-bas, gwizd |
| Fale OPL: pół-sinus, wyprostowany sinus, „ćwiartki” | AdLib / Sound Blaster | z tej samej tabeli sinusa, kilka linijek na falę | barwy organowe i dzwonkowe z gier DOS (np. Dune II) |
| Tablice falowe 32 × 4 bit | Game Boy (kanał falowy), Namco | 32 B na falę, wybór tablicy przez CC; później własne fale przez SysEx | organy, dzwonki, „głos”, dowolny kształt |

### Odłożone

- FM dwuoperatorowe (jak OPL) i „supersaw”: podwajają pracę na głos, a budżet CPU przy 48 kHz jest już spory.
- Krótkie próbki PCM (np. werbel): zajmują flash.
- Prostokąt 75 %: brzmi tak samo jak 25 % (ta sama fala odwrócona), nic nie wnosi.

## Proponowane domyślne programy kanałów

| kanał MIDI | program |
|---|---|
| 1–6 | bez zmian: 50 %, 25 %, trójkąt, szum, piła, 12,5 % |
| 7 | sinus |
| 8 | trójkąt NES |
| 9 | szum metaliczny |
| 10 | perkusja (bez zmian) |
| 11 | SID piła & prostokąt |
| 12 | tablica „organy” |
| 13 | pół-sinus OPL |
| 14–16 | kolejne tablice falowe |

Numery nowych programów: kolejno od 6, w kolejności dodawania.

## Do zrobienia przy wdrożeniu

1. Nowe wartości w `enum { W_PULSE, ... }` i nowe `case` w pętli oscylatora (`src/synth.c`).
2. `set_program`: zwiększyć modulo z 6 na liczbę programów.
3. CC70 (wybór programu suwakiem): przeskalować `val * 6 / 128` na nową liczbę programów.
4. `channel_init`: nowa tablica domyślnych programów dla kanałów 7–16.
5. Zmierzyć obciążenie CPU (`tools/filter_test.py`, próg < 55 %), najgorszy przypadek: wszystkie głosy na najdroższej fali.
6. Testy: w `tools/fx_test.py` sprawdzić wysokość i kształt każdej nowej fali (zrzut SWD).
7. Porównanie słuchowe: nagranie każdej fali przez mikrofon USB (`tools/usb_audio_test.py`).
8. README: tabela programów i domyślnych kanałów, nowy CC70.

## Uwagi

- Piła, prostokąty i fale SID nie są ograniczone pasmowo, więc w wysokich nutach pojawi się aliasing przy 48 kHz. W chiptune to często zaleta, ale warto sprawdzić to w najwyższych nutach.
- Głośność: `AMP_FULL` / `AMP_SQUARE` wyrównują poziom programów; nowe fale (zwłaszcza sinus i tablice) trzeba dobrać tak, żeby brzmiały podobnie głośno.
