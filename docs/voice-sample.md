# Voice sample: text to read for voice cloning

This is the text to read aloud when recording a voice for the XTTS voice cloning (see "Voice cloning" in the README).
Reading time is about one minute. The recording becomes a reference that the tool imitates when it reads a book.

The same text should be used for every recording, so different voices and different takes can be compared fairly.
It contains every Turkish letter (ç, ğ, ı, İ, ö, ş, ü), a question, an exclamation and a bit of dialogue.

A Turkish handout for the person who records, without the technical steps, is in [voice-sample-tr.md](voice-sample-tr.md) (PDF: `voice-sample-tr.pdf`).

## Text

Sabahın erken saatleriydi. Güneş, evlerin çatılarından yavaşça yükseliyor, sokaktaki kuşlar neşeyle ötüyordu. Ayşe Hanım, elinde sıcak bir çay bardağıyla pencerenin önüne oturdu ve bahçeye baktı. Kayısı ağacının dalları çiçek açmıştı; hafif bir rüzgar esiyor, beyaz yapraklar yavaşça yere süzülüyordu.

"Bugün hava ne kadar güzel!" dedi kendi kendine. Sonra gülümseyerek ekledi: "Torunum şimdi uyanmıştır. Belki İstanbul'dan beni arar."

Öğleye doğru mutfakta yemek hazırlamaya başladı. Önce soğanları doğradı, ardından domatesleri ekledi. Güzel kokular evin her köşesine yayıldı. Yemek bitince sofrayı kurdu, ekmeği dilimledi ve sessizce bekledi. Neden mi? Çünkü en güzel yemekler, sevdiklerimizle paylaşıldığında lezzetlenir.

## How to record

- Read it the way you would read to the listener: calm and warm, not rushed, not whispered. The clone copies the pace
  and the expression of the recording.
- Use a quiet room without fans, a humming fridge, music or street noise. Soft furnishings (curtains, a sofa, a bed)
  reduce echo.
- Hold the phone about 20 cm from the mouth, and do not cover the microphone.
- If you stumble, pause and read that sentence again. Keep it as one continuous recording.
- On an iPhone, Voice Memos works well (Settings, Voice Memos, Audio Quality, Lossless if offered). Do not use noise
  reduction or enhancement effects.
- Any common audio format is fine (`.m4a`, `.mp3`, `.wav`). The tool converts it.

## What to do with the recording

1. Save it in the `voices/` folder under the name the voice should have, for example `voices/mom.m4a`. Use only
   letters, digits, `-` and `_` in the name. The `voices/` folder is not part of the git repository.
2. Run `./xtts-test.command mom`. It prepares the recording, starts the voice server, and reads a short excerpt of
   the first chapter in that voice.
3. Listen to the result, then record again if needed and give the new recording a new name (`mom2`), so the results
   can be compared side by side.
