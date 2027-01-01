# Turkish audiobook generator

Turns a Turkish **EPUB** or text-based **PDF** into a folder of MP3 files, one per chapter, read in a **cloned voice**:
a recording of about a minute of a person's voice is enough. Optionally it publishes the book as a **private podcast**
that opens in Apple Podcasts on an iPhone or in a free podcast app on an Android phone, so a listener who is not
comfortable with files can still follow along.

It was built so a grandmother with poor eyesight could listen to a Turkish novel in her daughter's voice. Everything
runs on your own Mac: the voice engine ([XTTS v2](https://huggingface.co/coqui/XTTS-v2)), the text processing (in
Docker), and the recordings, which never leave your computer. Only the finished audio goes to the storage you choose,
and only if you publish.

- Output files are named like `03 - Bölüm başlığı.mp3`, tagged with title, book, author, track number and cover, with
  even loudness. A short spoken introduction starts the first file, and each chapter begins with its title.
- The text processing is made for **Turkish**: numbers, dates, abbreviations, acronyms and the spoken form of verbs.
  Other languages would need changes (see [Limits](#limits)).

**Contents:** [Please read first](#please-read-first) · [What you need](#what-you-need) ·
[Quick start](#quick-start-your-first-book) · [Another book or voice](#another-book-or-another-voice) ·
[Everyday use](#everyday-use) · [Settings](#settings-configyaml) · [Cover photo](#a-cover-photo) ·
[Publishing](#publishing-as-a-podcast-for-apple-podcasts-on-the-iphone) · [Troubleshooting](#troubleshooting) ·
[How it works](#how-it-works) · [Development](#development) · [Limits](#limits)

## Please read first

- **Consent.** Only clone a voice with the permission of the person it belongs to. The recording stays in `voices/`,
  which git ignores. Do not publish it.
- **Copyright.** Use books you may legally convert, for personal or family listening. The tool rejects copy-protected
  books and does not remove protection. A published podcast is private only in the sense that its address is secret:
  anyone who has the link can listen, so do not share it or post it.
- **License.** XTTS v2 is released under the Coqui Public Model License, which allows **personal, non-commercial use
  only**. `tools/setup_xtts.sh` asks you to accept it.
- **Your own files.** The books, recordings, `.env` and everything in `output/` are ignored by git on purpose. Check
  `git status` before you commit, and never commit `.env`.

## What you need

1. A **Mac with Apple silicon** and **Docker**. The voice setup script is written for Apple silicon.
2. Memory and disk: about **10 GB of free disk** for the voice engine and model, and **8 GB of memory or more**. It
   ran on an 8 GB MacBook, but it swapped a lot, so close heavy apps while it works.
3. A **DRM-free book**: `.epub` preferred, or a text-based `.pdf`. Scanned PDFs (pictures of pages) are rejected,
   because they need OCR.
4. A **recording of the voice** (about a minute, see the quick start).
5. Only for the podcast: an account with an S3-compatible storage. [Google Cloud Storage](#one-time-setup-google-cloud-storage)
   is described and tested here. It needs a card for billing, but one book costs cents at most.

## Quick start: your first book

1. **Build the image:** `docker build -t audiobook .`
2. **Install the voice engine:** `tools/setup_xtts.sh`. It downloads about 1 GB, plus a model of about 3.5 GB on
   first use. To remove it all again, delete `.venv-xtts` and `~/.cache/huggingface/hub/models--tts-hub--XTTS-v2`.
3. **Record the voice.** The person reads the text in [docs/voice-sample.md](docs/voice-sample.md) with a phone, in a
   quiet room. A Turkish handout for them is in `docs/voice-sample-tr.pdf`. Save the file in `voices/` under a short
   name made of letters, digits, `-` and `_`, for example `voices/mom.m4a`. Any common audio format works.
4. **Put the book in `books/`** and set the voice in `config.yaml`: `voice: mom`.
5. **Try the voice.** `./xtts-test.command mom --quick` prepares the recording (it creates `voices/mom.wav`: the whole
   recording with the silence at both ends cut off and the volume evened out, which the build needs), starts the voice server, renders the first 3 paragraphs of
   chapter 3 in about 3 minutes, and stops the server. Listen to the result in `output/xtts-test/mom/`.
   `./xtts-test.command mom` without `--quick` renders the whole chapter (about 50 minutes). Chapter 3 is the first
   real chapter of the Huxley book the project was built on. For your book, change `CHAPTER` at the top of
   `xtts-test.command`. `./audiobook.command chapters your-book.epub` lists the chapters.
6. **Start the voice server** and leave its window open: `./xtts.command` (wait for `Listening on ...`).
7. **Convert the book** in a second window, keeping the Mac plugged in:
   `caffeinate -i ./audiobook.command build "your-book.epub"`. The first build with a new recording starts with a
   [calibration](#calibrating-a-voice) of 3 to 5 minutes. Then allow roughly **1.5 to 2 times the length of the
   audio**. A book of 7 hours 44 minutes took about 13 hours. The MP3 files appear in `output/<book>/mp3/`.
8. **Optional: publish** as a podcast, see below.

## Another book or another voice

Everything a run needs is in `books/` (the book), `voices/` (the recordings) and `config.yaml` (the settings). Each
book gets its own folder in `output/`, so books never mix.

**A new book**
1. Copy it into `books/`. Optionally add a cover photo next to it ([details](#a-cover-photo)).
2. `./audiobook.command chapters "new.epub"` lists the chapters and writes the editable text to
   `output/<book>/text/`. Check it and fix mistakes ([Fixing the text](#fixing-the-text-important-for-pdfs)).
3. Add pronunciations for names the voice reads wrongly to `config.yaml`.
4. Start `./xtts.command`, then `./audiobook.command build "new.epub"`.
5. `publish` creates a new show for this book on its own.

**A new voice**
1. Record it, save it in `voices/` under a new name, run `./xtts-test.command newname --quick` once to prepare it and
   to listen, then use it: `voice: newname` in `config.yaml`, or `--voice newname` for one run.
2. To keep the finished books of different voices apart, build into one folder per voice, for example
   `./audiobook.command build "book.epub" --voice newname -o /output/newname`. Use the same `-o` for `publish`.
   Speech that was already rendered is reused only for the same voice, speed and text.

Recordings are identified by name **and** by their content. If you record again under the same name, the tool treats
it as a new voice and renders everything again.

## Everyday use

Use the helper script `audiobook.command` instead of typing Docker commands. It builds the image the first time, loads
`.env` when it is there, mounts the folders and passes everything else to the tool. Start `./xtts.command` first:
```
./audiobook.command                         # pick a book from books/ and convert it (double-clicking in Finder works too)
./audiobook.command kitap.epub              # same as: build kitap.epub
./audiobook.command preview kitap.epub      # any command, with any options
./audiobook.command update-image            # rebuild the image after changing the code
```
In the table below, `audiobook <command> /books/kitap.epub` means `./audiobook.command <command> kitap.epub`.
File names in `books/` can be given without the folder.

| Step | Command |
|---|---|
| See the detected chapters | `audiobook chapters /books/kitap.epub` |
| See characters and approximate length | `audiobook estimate /books/kitap.epub` |
| List the voice recordings the server knows | `audiobook voices` |
| Match the voice's speed and pauses to its recording | `audiobook calibrate` |
| Hear a 3-paragraph sample | `audiobook preview /books/kitap.epub --chapter 1` |
| Convert the whole book | `audiobook build /books/kitap.epub` |

The files to send are in **`output/<book name>/mp3/`**.

**Time and memory.** XTTS runs about 1.5 to 2 times slower than playback on a MacBook. Start long jobs in the evening,
keep the Mac plugged in, and use `caffeinate -i` so it does not sleep. The voice server uses about 2 GB of memory.

### Options for `build`
You normally set speed and pauses in `config.yaml`. These options do the same for a single run and override the file:

| Option | What it does |
|---|---|
| `--voice mom` | Choose the recording (see `voices`) |
| `--rate 0.9` | Speaking speed, between 0.5 and 2.0 (1.0 is normal) |
| `--chapters 3-5` | Only build these chapters (`3`, `3-5`, or `1,3,5-7`) |
| `--no-intro` | No spoken title and author at the start |
| `--max-part-minutes 30` | Split chapters longer than 30 minutes into parts, such as `03 - Title (1 of 2).mp3`. By default every chapter is one file. |
| `--refresh-text` | Throw away your manual text edits and extract the book again |
| `--no-calibrate` | Do not calibrate the voice first, even if it has not been calibrated yet |
| `-o /output/name` | Write to `output/name/<book>/` instead of `output/<book>/` |

You can change the part length later: run `build` again with `--max-part-minutes 30` (or without it to go back to one
file per chapter). Already generated speech is reused, so this costs no new speech and the old files are replaced.

### If a build stops
A crash of the voice server or the Mac going to sleep can stop a long build. Nothing is lost: finished chapters and
every synthesized piece are kept. Start the voice server again if needed and run **the same command again**. It
continues from where it stopped. Details are in `output/<book>/build.log`.

## Fixing the text (important for PDFs)

The first time you run `chapters`, `estimate`, `preview` or `build`, the cleaned text of each chapter is saved to
`output/<book>/text/001.txt`, `002.txt`, and so on. The first line (`# Title`) is the chapter title that will be
announced. The rest is the text, with blank lines between paragraphs.

Open these files, fix extraction mistakes (stray headers, wrong chapter titles, broken words), save, and run `build`
again. **Only the changed chapters are regenerated.** Your edits are kept until you use `--refresh-text`.
Adding a comma where a reader would pause makes the voice pause there too.

## Settings: `config.yaml`

All settings live in **`config.yaml`** in the project folder. `./audiobook.command` passes it to the tool
automatically, so you edit the file once and don't retype options. Every setting is explained in the file itself.
The ones you are most likely to change:

```yaml
voice: mom                   # the recording voices/mom.wav
rate: 1.0                    # speaking speed: 0.5 to 2.0, 1.0 is normal
pause_paragraph: 0.6         # seconds of silence between paragraphs
pause_title: 1.0             # seconds of silence after the chapter title
pause_scene_break: 1.8       # seconds of silence for a scene break such as "* * *"
pause_sentence: 0.5          # seconds of silence after each sentence (0 = off)
soften_future_verbs: true    # read a sentence-final "olacak" as "olucak"
soften_present_verbs: false  # read a sentence-final "geliyor" as "geliyo"
intro: true                  # speak the book title and author at the start
max_part_minutes:            # empty = one file per chapter; 30 = split chapters longer than 30 minutes
```

Each `build` and `preview` prints the voice, speed and pauses it is using, so you can confirm the file was read.
Options typed on the command line override `config.yaml` for that run only. An invalid value (for example
`rate: fast`) stops with a message naming the setting.

If you change the voice or the speed after chapters are built, those chapters are rendered again, which takes hours
for a whole book. A changed pause only reassembles audio that is already stored, so it is quick. To compare speeds
first, render a few paragraphs with `./audiobook.command preview "book.epub" --chapter 3 --rate 0.9 -o /output/speed-test`.

**Spoken forms.** Spoken Turkish softens the last verb of a sentence ("olacak" is said "olucak"). The two `soften_`
settings respell those verbs in the text sent to the voice. The book text and the editable text files are not changed.

**Acronyms** are spelled out letter by letter, on their own: initials such as `F.S.` or `H.G.`, and capital letters
without a vowel such as `KŞM` or `TBMM`. Capital words that contain a vowel (`ABD`, `FBI`) are read as words, so list
them under `pronunciations:`.

**Pronunciation fixes** go in the `pronunciations:` section of `config.yaml`, one word per line
(`Beethoven: Betoven`, `ABD: a be de`). They are not case sensitive and match whole words. A `pronunciations.txt`
file next to the book (`word = replacement` per line) still works and is combined with them.

A `config.yaml` or `config.toml` placed next to a book in `books/` is only used when the tool is run without
`./audiobook.command`, or when you pass `--config` yourself.

## Calibrating a voice

A cloned voice does not read at the speed of the person it was cloned from, and it pauses differently. Calibration
measures that and fixes the three settings we control: `rate`, `pause_sentence` and `pause_paragraph`.

How it works: the person recorded a known text ([docs/voice-sample.md](docs/voice-sample.md)). The tool reads the
same text in the cloned voice, twice, and compares it with the recording: words per second of speech, and the
silence after a sentence and after a paragraph. The voice leaves some silence of its own between two pieces, so the
pause we add is the person's pause minus the voice's.

```
./audiobook.command calibrate                # the voice in config.yaml
./audiobook.command calibrate --voice dad    # another voice
./audiobook.command calibrate --dry-run      # show the numbers, change nothing
./audiobook.command calibrate --force        # do it again
```
It takes 3 to 5 minutes and needs the voice server running and the recording of the voice in `voices/` (the original
file, or the prepared `.wav` if that is longer than 30 seconds). A prepared clip from an older version of the tool
holds only the first 28 seconds of the text, so record the voice again or prepare it again from the original.

**It happens by itself once.** The first `build` for a voice that has not been calibrated runs it, writes the result
into `config.yaml`, and carries on with the new numbers. The result sits at the end of the file, one entry per voice:
```yaml
voices:
  mom:
    calibrated: true
    recording: mom@3fa9c1d2e4-c28
    rate: 0.94
    pause_sentence: 0.55
    pause_paragraph: 1.1
```
That entry is the flag. While it matches the recording, later builds skip the calibration. If you record again under
the same name, or the voice setup of the server changes, the recording no longer matches and the next build
calibrates again. The numbers of an entry win over the top-level `rate` and `pause_` settings for that voice, so
several voices can sit side by side. A `--rate` on the command line still wins over both. Delete an entry to
calibrate that voice again, or use `--no-calibrate` to skip it for one build.

What it cannot do: it sets the overall speed and the pauses after sentences and paragraphs, nothing else. It cannot
make the clone more expressive, it does not touch the short pauses at commas that the voice makes by itself, and it is
only as good as the recording. If the person did not read the sample text, or read it very differently from how
they read a book, the numbers will be off.

## A cover photo

Put a picture next to the book, in the `books/` folder, named like the book (`kitap.jpg` for `kitap.epub`) or simply
`cover.jpg` (`.jpeg` and `.png` work too). It replaces the cover inside the EPUB, if there is one. The tool crops it to
a centered square, sizes it to 2000 x 2000 pixels (Apple Podcasts asks for 1400 to 3000) and turns iPhone photos the
right way up. It becomes the picture of the show and of every episode in the Podcasts app, and it is stored inside each
MP3 (lock screen and car displays).

For a person with poor eyesight, pick a photo with one clear subject and strong contrast. Send a square photo if you
can: otherwise the middle square is used and the edges are cut off. Adding or changing the picture re-tags every
chapter (quick, no new speech), and `publish` then uploads the chapters again as new episodes.

## Publishing as a podcast (for Apple Podcasts on the iPhone)

`publish` turns a built book into a private podcast. The listener follows it once in the Apple Podcasts app.
After that, chapters appear in the app, play in order, and the app remembers where she stopped. When you rebuild a
chapter, you run `publish` again and the new version arrives in her app without anyone handling files.

The files go to an S3-compatible storage. Google Cloud Storage is the tested choice, see the note on Turkey below.

### One-time setup (Google Cloud Storage)
It needs a Google account and a Cloud project with billing switched on (a card). The free monthly allowance is far
above what one book needs. Set a budget alert anyway. The menus may have moved since this was written.
1. In console.cloud.google.com, create a project and enable billing for it.
2. **Cloud Storage, Create bucket.** Use a unique name of your own (this README calls it `my-audiobook-bucket`), the
   region `europe-west3` (Frankfurt), storage class Standard, and uniform access control. Leave "Enforce public access
   prevention" off.
3. Open the bucket's **Permissions** tab, choose **Grant access**, enter `allUsers` as the principal and give it the
   role **Storage Object Viewer**. This makes the files readable for anyone who has the link.
4. **IAM and admin, Service accounts:** create one named `uploader`. Back in the bucket's **Permissions** tab, grant
   that service account the role **Storage Object Admin**. The tool needs it to upload, list and delete files.
5. **Cloud Storage, Settings, Interoperability:** create a key for the `uploader` service account. Copy the access key
   and the secret (shown only once).
6. Copy `.env.example` to `.env` and fill in your values. Never share or commit this file:
   ```
   S3_ENDPOINT=https://storage.googleapis.com
   S3_REGION=auto
   S3_ACCESS_KEY_ID=...
   S3_SECRET_ACCESS_KEY=...
   S3_BUCKET=my-audiobook-bucket
   PUBLIC_BASE_URL=https://storage.googleapis.com/my-audiobook-bucket
   ```

**Amazon S3 instead:** create a bucket in `eu-central-1`, switch off "Block all public access" and add a bucket policy
that allows `s3:GetObject` for everyone:
```
{"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": "*",
  "Action": "s3:GetObject", "Resource": "arn:aws:s3:::my-audiobook-bucket/*"}]}
```
Create an access key for a user that may read and write the bucket. In `.env` use
`S3_ENDPOINT=https://s3.eu-central-1.amazonaws.com`, `S3_REGION=eu-central-1` and
`PUBLIC_BASE_URL=https://my-audiobook-bucket.s3.eu-central-1.amazonaws.com`. This has not been tried with the tool.

### Publishing a book
Build the book first, then:
```
./audiobook.command publish "kitap.epub"
```
It uploads the finished MP3s and the cover, then prints two addresses:
- **Link to send.** A page with large buttons. The same link works for both kinds of phone: on an iPhone it shows one
  button that opens the show in Apple Podcasts (open it in Safari), on an Android phone it shows the steps for
  AntennaPod (see below). On other devices it shows both. If a button does not work, use the feed address.
- **Feed address.** In Apple Podcasts: **Library**, the **...** menu, **Follow a Show by URL**, paste, **Follow**.
  In any Android podcast app: add a podcast by its RSS address or URL, and paste it. The page has a button that copies it.

Notes:
- Everything sits under a long random folder name, so only people with the link can find it. Anyone who has the link
  can listen, so do not post it publicly.
- Run `publish` again whenever you rebuild. Only new or changed files are uploaded, and the old versions of changed
  chapters are deleted. A changed chapter appears in the app as a new episode.
- Only chapters that have been built are published. Unbuilt chapters are listed in the output.
- `publish --dry-run` writes the feed to `output/<book>/podcast/` without uploading. It needs no storage settings.
- Podcasts keep their own listening position. If you replace the audio of a chapter she has started, she starts that
  chapter again.
- If you built with `-o`, give `publish` the same `-o`.

### Listening on an Android phone
Android has no podcast app that every phone has. Google Podcasts, which was the closest thing, was shut down in 2024.
Any podcast app that can add a show by its address works, because the feed is a standard podcast feed. The page
suggests **AntennaPod**: it is free, open source, has no account and no ads, and is in Google Play and F-Droid. The
button opens the show in it, ready to follow. The steps for the listener:
1. Open the link on the Android phone and install AntennaPod with the first button (free).
2. Tap the second button, **AntennaPod'da aç**, and tap **Subscribe** in the app.
3. The episodes appear in order, and the app keeps the listening position.

Other apps that accept a feed address: **Pocket Casts** (paste the address into the search field) and **Podcast
Addict** (add a podcast by URL). **Spotify** cannot follow a feed you paste in. **YouTube Music** is not built for
private feeds, I did not find a way. So there is no Spotify or YouTube button.

The button is AntennaPod's own link (`https://antennapod.org/deeplink/subscribe?url=...`). With the app installed, the
phone hands it straight to the app. Without the app, it opens a page on antennapod.org that explains how to install
it, and that site then sees the secret feed address. That is why the page asks to install the app first. The shorter
`antennapod-subscribe://https://...` link does not work: Chrome turns it into `antennapod-subscribe://https//...`,
AntennaPod adds `http://` in front and looks for a server called "https". If the button does not work for someone,
the address can be pasted in the app: **+**, **Add Podcast**, **Add podcast by RSS address**.

### Trying a different voice or speed without disturbing her
Build the new version, then publish it as a separate show: `publish "book.epub" --new-feed --label v2`. She gets a
second show ("Title (v2)") with its own address. Compare the two, then remove the old one with `unpublish`.
Because the show's address changes, she follows the new one once more. Later `publish` runs update the newest show.

### Removing a show
`./audiobook.command unpublish "book.epub"` deletes the latest show from the storage in `.env`. Add `--all` to delete
every show of that book. Your local MP3 files are never touched.

### If the link does not open on a home Wi-Fi (Turkey)
Symptom: the link works on mobile data but not on a home Wi-Fi. The files are fine, the network is the problem.
Cloudflare's free `r2.dev` address failed on three of four Türk Telekom connections when it was tested with probes
inside Turkey (the free Globalping service, globalping.io). Google Cloud Storage and Amazon S3 opened on all of them.
That is why this project uses Google. You can test another address from abroad the same way. If only the name lookup is
the problem, set the DNS of the iPhone's Wi-Fi to `1.1.1.1` and `8.8.8.8` (Settings, Wi-Fi, the `i`, Configure DNS,
Manual). Until the link is fixed, an iPhone on mobile data can follow the show and download every episode. Downloaded
episodes play on any Wi-Fi.

## Other ways to send the files

The MP3 files in `output/<book>/mp3/` are standard files with chapter numbers in their names and tags. They play in
order in the Files app and in most audio apps. Per-chapter files stay small (about 0.5 MB per minute at the default
quality). Sending them yourself (cloud folder, AirDrop, messaging) works, but the iPhone will not remember a listening
position across separate files. The podcast route above does.

## Troubleshooting

| Message or symptom | What to do |
|---|---|
| `Cannot reach the voice server` | Start `./xtts.command` and wait for `Listening`. If it is running, check that Docker Desktop is up. |
| `No voice recording named '...'` | The build needs `voices/<name>.wav`. Run `./xtts-test.command <name> --quick` once to create it from your recording, and check `voice:` in `config.yaml`. |
| `This book is already being converted` | Another build of the same book is running (look for another Terminal window or `docker ps`). Wait for it, or stop it. |
| `Not calibrating the voice` | The calibration needs the original recording (`voices/<name>.m4a` or similar) and `docs/voice-sample.md`. The build carries on with the settings in `config.yaml`. |
| `Missing .env file with your storage settings` | Only `publish` needs `.env`. Copy `.env.example` to `.env` and fill it in. |
| The Mac gets slow, the build crawls | Close other apps (especially browsers). XTTS needs about 2 GB and the Mac may swap. |
| A word is mispronounced or a syllable is missing | It is random, the same sentence can come out differently next time. For a name or a word that is always wrong, add it under `pronunciations:` in `config.yaml`. |
| The chapter is called `Bölüm 3` | The first line of its text file lost the `# Title` heading. Put `# Title` back. |
| The podcast link does not open on one Wi-Fi | See the note on Turkey above. |

## How it works

`book file → chapters → cleaned text → Turkish normalization (numbers, dates, abbreviations, acronyms) → spoken verb
forms → sentence chunks → cloned voice (cached, speed from the calibration) → chapter audio with pauses →
loudness normalization → MP3 + tags`

Folder layout for each book:
```
output/<book>/
├── text/    editable chapter text
├── cache/   synthesized pieces (this is what makes re-runs quick)
├── mp3/     the finished files
├── podcast/ the feed written by publish
├── state.json, publish.json, build.log
```

Where things are:
```
src/audiobook/       the tool: readers/ (EPUB, PDF), text/ (cleaning, Turkish rules), tts/ (voice providers),
                     publish/ (podcast feed and storage), pipeline.py, cli.py
tools/               xtts_server.py (the voice server), setup_xtts.sh, prepare_voice.py, render_pdf.py
docs/                the recording text and handouts (Markdown source and PDF)
tests/               the test suite
audiobook.command    runs the tool in Docker       xtts.command        starts the voice server
xtts-test.command    tries a recording             config.yaml         your settings
```

### Adding another voice provider
Implement the `TTSProvider` protocol in `src/audiobook/tts/base.py` in a new file under `src/audiobook/tts/`, then
register it in `PROVIDERS` in `src/audiobook/tts/__init__.py`. Nothing else changes.

## Development

Run the test suite (no voice server or internet needed; a silent fake voice stands in for XTTS):
```
./audiobook.command update-image
docker run --rm --entrypoint pytest audiobook /app/tests
```
To try the whole pipeline without the voice server, use the fake provider. It produces a quiet tone, not speech:
`audiobook build /books/kitap.epub --provider fake --voice fake-voice`

## Limits

- Turkish only. The text rules (numbers, dates, abbreviations, acronyms, spoken verb forms) and the voice request are
  written for Turkish. Another language needs changes in `src/audiobook/text/` and in the language sent to the voice
  server (`src/audiobook/tts/xtts.py`).
- No DRM removal. No OCR for scanned PDFs.
- The voice server uses the whole recording (up to two minutes, in clips of under 30 seconds) to copy the speaking style.
  The library default uses only the first 6 seconds. More of the recording matched the person more closely in
  measurements, but it is still a clone, not the person.
- A cloned voice is random: the same sentence comes out slightly different each time, and now and then a word is
  mispronounced or loses a syllable. There is no automatic check for this yet.
- The voice does not know where a human reader would pause between words without a comma. Adding commas to the
  editable text is the workaround.
- Pronunciation of foreign names and unusual words can need entries in the `pronunciations:` section of `config.yaml`.
- PDF chapter detection is heuristic. Check it with `chapters` and edit the files in `text/`.
- Numbers written like `5. Sonra` at the start of a sentence are read as cardinal numbers; `3. kat` (followed by a
  lowercase word) is read as an ordinal ("üçüncü kat").
- Apple silicon Macs only, as the voice setup is written.
