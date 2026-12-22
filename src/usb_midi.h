#pragma once
#include <stdint.h>

// Urzadzenie USB MIDI (USB Audio Class 1.0, MIDIStreaming), bez sterownikow:
// Windows, Linux i macOS widza je jako "STM32 Chiptune".
// Odebrane komunikaty trafiaja do midi_queue.

void usb_midi_init(void);
int  usb_midi_configured(void);

// Z petli glownej: wznawia odbior MIDI wstrzymany przy pelnej kolejce i zwalnia
// nuty z USB, gdy magistrala zamilkla (wyjety kabel, uspiony komputer).
void usb_midi_poll(void);

// To samo urzadzenie ma tez wejscie audio (USB Audio Class 1.0, mono 16 bit,
// 48000 Hz), widoczne jako mikrofon "STM32 Chiptune". Przerwanie audio
// dokleja tu kazdy wyrenderowany blok; gdy komputer nie nagrywa, nic sie nie dzieje.
void usb_audio_write(const int16_t *pcm, unsigned n);

extern volatile uint32_t usb_audio_underruns, usb_audio_frames;   // do podgladu przez SWD
