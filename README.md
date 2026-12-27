# Turkish audiobook generator

Turns a Turkish **EPUB** or text-based **PDF** into a folder of MP3 files, one per chapter, read in a **cloned voice**:
a recording of about a minute of someone's voice is enough. The voice engine (XTTS v2) runs on your own Mac, so the
recording never leaves it. The rest runs in Docker. You can then publish the book as a private podcast that opens in
Apple Podcasts on an iPhone.

Output files are named like `03 - Bölüm başlığı.mp3`, tagged with title, book, author, track number and cover,
and have even loudness. A short spoken introduction (book title and author) starts the first file, and each
chapter begins by announcing its title.

## What you need

1. A **Mac with Apple silicon** and **Docker**.
2. A **DRM-free** book file (`.epub` preferred, or a text-based `.pdf`). Copy-protected files are rejected,
   and this tool does not remove protection. Scanned PDFs (pictures of pages) are rejected too, because they need OCR.
3. A **recording of the voice** you want (about a minute, see step 3 below).
4. Only for the podcast: a **Google Cloud Storage** bucket (or another S3-compatible storage), see
   [Publishing as a podcast](#publishing-as-a-podcast-for-apple-podcasts-on-the-iphone).

## One-time setup

1. **Build the image:** `docker build -t audiobook .` (`./audiobook.command` also does it the first time).
2. **Install the voice engine:** `tools/setup_xtts.sh`. It downloads about 1 GB, plus a model of about 3.5 GB on
   first use, and asks you to accept the model license: XTTS v2 is for personal, non-commercial use only. To remove
   it all again, delete the `.venv-xtts` folder and `~/.cache/huggingface/hub/models--tts-hub--XTTS-v2`.
3. **Record the voice.** The person records the text in [docs/voice-sample.md](docs/voice-sample.md) with a phone.
   A Turkish handout for them is in `docs/voice-sample-tr.pdf`. Save the file in `voices/`, for example
   `voices/mom.m4a` (any common audio format works), and set `voice: mom` in `config.yaml`.
4. **Try the voice** on the first chapter of the book (see "Trying a voice", below).

## Everyday use

Put the book in the `books/` folder. All results go to `output/<book name>/`.

**Start the voice server first** and leave its window open. Rendering needs it:
```
./xtts.command
```
Wait for the line `Listening on http://127.0.0.1:8020`. The model uses about 2 GB of memory.

Use the helper script `audiobook.command` instead of typing Docker commands. It builds the image the first time,
loads `.env` when it is there, mounts the folders and passes everything else to the tool:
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
| List the voice recordings | `audiobook voices` |
| Hear a 3-paragraph sample | `audiobook preview /books/kitap.epub --chapter 1` |
| Convert the whole book | `audiobook build /books/kitap.epub` |

The files to send are in **`output/<book name>/mp3/`**.

**How long it takes.** XTTS runs about 1.5 to 2 times slower than playback. A whole book of 7 hours 44 minutes of
audio took about 13 hours on a MacBook. Keep the Mac plugged in and put it on a long job overnight
(`caffeinate -i ./audiobook.command build ...` keeps it awake), and close heavy apps: the Mac runs short of memory
quickly.

### Trying a voice
`xtts-test.command` prepares a recording, starts the voice server, renders, and stops the server again:
```
./xtts-test.command mom --quick   # the first 3 paragraphs of chapter 3, about 3 minutes
./xtts-test.command mom           # the whole of chapter 3, about 50 minutes
./xtts-test.command               # uses the newest recording in voices/
```
It prepares `voices/mom.wav` (a clean clip of up to 28 seconds) from the original recording. Results go to
`output/xtts-test/mom/`, one folder per voice, so you can compare recordings. Chapter 3 is the first real chapter of
the Huxley book. To test another chapter, change `CHAPTER` at the top of `xtts-test.command`.
If you record again under the same name, the tool treats it as a new voice and does not reuse old audio.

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
for a whole book. A changed pause only reassembles audio that is already stored, so it is quick.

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

## A cover photo

Put a picture next to the book, in the `books/` folder, named like the book (`Aldous Huxley - Cesur Yeni Dünya.jpg`)
or simply `cover.jpg` (`.jpeg` and `.png` work too). It replaces the cover inside the EPUB, if there is one. The
tool crops it to a centered square, sizes it to 2000 x 2000 pixels (Apple Podcasts asks for 1400 to 3000) and turns
iPhone photos the right way up. It becomes the picture of the show and of every episode in the Podcasts app, and it
is stored inside each MP3 (lock screen and car displays). The `books/` folder is not committed to git.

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
1. In console.cloud.google.com, create a project (for example `grandma-audiobook`) and enable billing for it.
2. **Cloud Storage, Create bucket.** Use a random name such as `audio-k3x9q2`, the region `europe-west3` (Frankfurt),
   storage class Standard, and uniform access control. Leave "Enforce public access prevention" off.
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
   S3_BUCKET=audio-k3x9q2
   PUBLIC_BASE_URL=https://storage.googleapis.com/audio-k3x9q2
   ```

**Amazon S3 instead:** create a bucket in `eu-central-1`, switch off "Block all public access" and add a bucket policy
that allows `s3:GetObject` for everyone:
```
{"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": "*",
  "Action": "s3:GetObject", "Resource": "arn:aws:s3:::audio-k3x9q2/*"}]}
```
Create an access key for a user that may read and write the bucket. In `.env` use
`S3_ENDPOINT=https://s3.eu-central-1.amazonaws.com`, `S3_REGION=eu-central-1` and
`PUBLIC_BASE_URL=https://audio-k3x9q2.s3.eu-central-1.amazonaws.com`. This has not been tried with the tool.

### Publishing a book
Build the book first, then:
```
./audiobook.command publish "Aldous Huxley - Cesur Yeni Dünya.epub"
```
It uploads the finished MP3s and the cover, then prints two addresses:
- **Link to send.** A page with one big button that opens the show in Apple Podcasts. Open it in Safari on the iPhone.
  If the button does not open Podcasts, use the feed address.
- **Feed address.** In Apple Podcasts: **Library**, the **...** menu, **Follow a Show by URL**, paste, **Follow**.

Notes:
- Everything sits under a long random folder name, so only people with the link can find it. Anyone who has the link
  can listen, so do not post it publicly.
- Run `publish` again whenever you rebuild. Only new or changed files are uploaded, and the old versions of changed
  chapters are deleted. A changed chapter appears in the app as a new episode.
- Only chapters that have been built are published. Unbuilt chapters are listed in the output.
- `publish --dry-run` writes the feed to `output/<book>/podcast/` without uploading. It needs no storage settings.
- Podcasts keep their own listening position. If you replace the audio of a chapter she has started, she starts that
  chapter again.
- To publish a book somewhere else than the folder `output/`, give the same `-o` folder to `build` and `publish`.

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
That is why this tool uses Google. You can test another address from abroad the same way. If only the name lookup is
the problem, set the DNS of the iPhone's Wi-Fi to `1.1.1.1` and `8.8.8.8` (Settings, Wi-Fi, the `i`, Configure DNS,
Manual). Until the link is fixed, an iPhone on mobile data can follow the show and download every episode. Downloaded
episodes play on any Wi-Fi.

## Other ways to send the files

The MP3 files in `output/<book>/mp3/` are standard files with chapter numbers in their names and tags. They play in
order in the Files app and in most audio apps. Per-chapter files stay small (about 0.5 MB per minute at the default
quality). Sending them yourself (cloud folder, AirDrop, messaging) works, but the iPhone will not remember a listening
position across separate files. The podcast route above does.

## How it works

`book file → chapters → cleaned text → Turkish normalization (numbers, dates, abbreviations, acronyms) → spoken verb
forms → sentence chunks → cloned voice (cached) → chapter audio with pauses → loudness normalization → MP3 + tags`

Folder layout for each book:
```
output/<book>/
├── text/    editable chapter text
├── cache/   synthesized pieces (this is what makes re-runs quick)
├── mp3/     the finished files
├── podcast/ the feed written by publish
├── state.json, publish.json, build.log
```

## Adding another voice provider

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

- No DRM removal. No OCR for scanned PDFs.
- A cloned voice is random: the same sentence comes out slightly different each time, and now and then a word is
  mispronounced or loses a syllable. There is no automatic check for this yet.
- Pronunciation of foreign names and unusual words can need entries in the `pronunciations:` section of `config.yaml`.
- PDF chapter detection is heuristic. Check it with `chapters` and edit the files in `text/`.
- Numbers written like `5. Sonra` at the start of a sentence are read as cardinal numbers; `3. kat` (followed by a
  lowercase word) is read as an ordinal ("üçüncü kat").
