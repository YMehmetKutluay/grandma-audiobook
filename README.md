# Turkish audiobook generator

Turns a Turkish **EPUB** or text-based **PDF** into a folder of MP3 files, one per chapter, read by a natural
cloud voice (Azure Neural TTS). Runs on your laptop in Docker. You then send the MP3 files to the listener.

Output files are named like `03 - Bölüm başlığı.mp3`, tagged with title, book, author, track number and cover,
and have even loudness. A short spoken introduction (book title and author) starts the first file, and each
chapter begins by announcing its title.

## What you need

1. **Docker** (already installed).
2. A **DRM-free** book file (`.epub` preferred, or a text-based `.pdf`). Copy-protected files are rejected,
   and this tool does not remove protection. Scanned PDFs (pictures of pages) are rejected too, because they need OCR.
3. An **Azure Speech** key (see below).

## One-time setup

### 1. Get an Azure Speech key
1. Create an Azure account at <https://azure.microsoft.com/free> and sign in to the Azure portal.
2. Create a **Speech** resource (search "Speech" in "Create a resource"). Pick a region close to you, e.g. *West Europe*.
   Azure's free (F0) pricing tier is enough to try it out. Check Azure's current pricing page for the allowance and
   the price per character before converting a full book. The `estimate` command shows how many characters a book needs.
3. Open the resource, go to **Keys and Endpoint**, and copy **Key 1** and the **Location/Region**.

### 2. Save the key
```
cp .env.example .env
```
Edit `.env` and fill in `AZURE_SPEECH_KEY` and `AZURE_SPEECH_REGION` (for example `westeurope`).
`.env` is ignored by git and Docker builds, so the key is never committed.

### 3. Build the image
```
docker build -t audiobook .
```

## Everyday use

Put the book in the `books/` folder, then run these from the project folder. All results go to `output/<book name>/`.

Use the helper script `audiobook.command` instead of typing Docker commands. It builds the image the first time,
loads `.env`, mounts the folders and passes everything else to the tool:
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
| List Turkish voices | `audiobook voices` |
| Hear a 3-paragraph sample | `audiobook preview /books/kitap.epub --chapter 1` |
| Convert the whole book | `audiobook build /books/kitap.epub` |

The sample is saved as `output/<book>/preview.mp3`. Change the voice, speed or pauses in `config.yaml` (below) and
run `preview` again until it sounds right, then run the full build. A slightly slower speed such as 0.9 is often
easier to follow.

The files to send are in **`output/<book name>/mp3/`**.

### Options for `build`
You normally set voice, speed and pauses in `config.yaml`. These options do the same for a single run and
override the file:

| Option | What it does |
|---|---|
| `--voice tr-TR-EmelNeural` | Choose the voice (see `voices`) |
| `--rate 0.9` | Speaking speed, between 0.5 and 2.0 (1.0 is normal) |
| `--chapters 3-5` | Only build these chapters (`3`, `3-5`, or `1,3,5-7`) |
| `--no-intro` | No spoken title and author at the start |
| `--max-part-minutes 30` | Split chapters longer than 30 minutes into parts, such as `03 - Title (1 of 2).mp3`. By default every chapter is one file. |
| `--refresh-text` | Throw away your manual text edits and extract the book again |

You can change this later: run `build` again with `--max-part-minutes 30` (or without it to go back to one file
per chapter). Already generated speech is reused, so this costs nothing extra and the old files are replaced.

### If a build stops
A network problem or an Azure limit can stop a long build. Nothing is lost: finished chapters and every
synthesized piece are kept. Run **the same command again** and it continues from where it stopped.
Details are in `output/<book>/build.log`.

If Azure's free tier limits requests per minute, set `requests_per_minute: 15` in `config.yaml` (below).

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
voice: tr-TR-EmelNeural      # or tr-TR-AhmetNeural
rate: 0.9                    # speaking speed: 0.5 to 2.0, 1.0 is normal
pause_paragraph: 0.8         # seconds of silence between paragraphs
pause_title: 1.5             # seconds of silence after the chapter title
pause_scene_break: 2.0       # seconds of silence for a scene break such as "* * *"
pause_sentence: 0.5         # seconds of silence after each sentence (0 = off)
soften_future_verbs: true   # cloned voice only: read a sentence-final "olacak" as "olucak"
soften_present_verbs: false # cloned voice only: read a sentence-final "geliyor" as "geliyo"
intro: true                  # speak the book title and author at the start
max_part_minutes:            # empty = one file per chapter; 30 = split chapters longer than 30 minutes
```

Each `build` and `preview` prints the voice, speed and pauses it is using, so you can confirm the file was read.
Options typed on the command line override `config.yaml` for that run only. An invalid value (for example
`rate: fast`) stops with a message naming the setting.

If you change the voice, speed or pauses after chapters are built, those chapters are rebuilt. A changed voice or
speed asks Azure for new audio, which uses characters again. A changed pause only reassembles audio that is
already stored, so it costs nothing.

**Pronunciation fixes** go in the `pronunciations:` section of `config.yaml`, one word per line
(`Beethoven: Betoven`). They are not case sensitive and match whole words. A `pronunciations.txt` file next to the
book (`word = replacement` per line) still works and is combined with them.

A `config.yaml` or `config.toml` placed next to a book in `books/` is only used when the tool is run without
`./audiobook.command`, or when you pass `--config` yourself.

## Voice cloning with XTTS (read in a recorded voice)

Instead of an Azure voice, the tool can imitate a voice from a recording of about a minute. It uses the free XTTS v2
model, which runs on your own Mac, so the recording never leaves it. It is much slower than Azure: about 1.6 times
slower than playback, so a 30-minute chapter takes about 50 minutes. The model license allows personal,
non-commercial use only.

1. **One-time setup:** `tools/setup_xtts.sh` (about 1 GB, plus a model of about 3.5 GB downloaded on first use). It asks you to accept
   the license. Remove it all by deleting the `.venv-xtts` folder and
   `~/.cache/huggingface/hub/models--tts-hub--XTTS-v2`.
2. **Record the text** in [docs/voice-sample.md](docs/voice-sample.md). A Turkish handout for the person who
   records is in `docs/voice-sample-tr.pdf`. Save the recording in `voices/`, for
   example `voices/mom.m4a`. Any common audio format works.
3. **Try it on the first chapter:**
   ```
   ./xtts-test.command mom          # quick test: first 3 paragraphs of chapter 3, about 3 minutes
   ./xtts-test.command mom --full   # the whole of chapter 3, about 50 minutes
   ```
   The command prepares the recording (`voices/mom.wav`, a clean clip of up to 28 seconds), starts the voice server,
   renders, and stops the server again. Results go to `output/xtts-test/mom/`, one folder per voice, so you can
   compare recordings. Chapter 3 is the first real chapter of the Huxley book. To test another chapter, change
   `CHAPTER` at the top of `xtts-test.command`.
4. **Use it for a whole book:** set `provider: xtts` and `voice: mom` in `config.yaml`, start the server with
   `./xtts.command` (leave that window open), and build into a separate folder so the Azure files are not replaced:
   `./audiobook.command build "book.epub" -o /output/xtts`.

Notes:
- `xtts.command` only starts the voice server. Rendering is done by `audiobook.command`.
- If you record again under the same name, the tool treats it as a new voice and does not reuse old audio.
- Keep the Mac plugged in during long builds, and close heavy apps: the model needs about 2 GB of memory.
- XTTS reads Turkish best in pieces under about 220 characters, so the tool sends short pieces.

## Publishing as a podcast (for Apple Podcasts on the iPhone)

`publish` turns a built book into a private podcast. The listener follows it once in the Apple Podcasts app.
After that, chapters appear in the app, play in order, and the app remembers where she stopped. When you rebuild a
chapter, you run `publish` again and the new version arrives in her app without anyone handling files.

Storage costs: Cloudflare R2 had a free tier of 10 GB of storage with free downloads when this was written. Check
Cloudflare's current pricing before relying on it.

### One-time setup (Cloudflare R2)
1. Create a free account at cloudflare.com and enable **R2 Object Storage** (it may ask for a payment card).
2. **Create a bucket** with a random name such as `audio-k3x9q2`.
3. In the bucket's **Settings**, under **Public access**, enable the **R2.dev subdomain** and copy its address
   (`https://pub-....r2.dev`). Cloudflare says this address is rate-limited and not meant for production. That is
   fine for one listener. If it ever causes trouble, connect a custom domain to the bucket instead.
4. In R2, open **Manage API tokens** and create a token with **Object Read & Write** for this bucket. Copy the
   Access Key ID, the Secret Access Key (shown only once) and the S3 endpoint
   (`https://<account-id>.r2.cloudflarestorage.com`).
5. Put these in `.env` (see `.env.example`). Never share or commit this file:
   ```
   S3_ENDPOINT=https://<account-id>.r2.cloudflarestorage.com
   S3_ACCESS_KEY_ID=...
   S3_SECRET_ACCESS_KEY=...
   S3_BUCKET=audio-k3x9q2
   PUBLIC_BASE_URL=https://pub-xxxxxxxx.r2.dev
   ```
6. Run `./audiobook.command update-image` once, so the Docker image contains the publishing code.

Any other S3-compatible storage (for example Backblaze B2) works the same way. Only the `.env` values change.

### Publishing a book
```
./audiobook.command publish "Aldous Huxley - Cesur Yeni Dünya.epub"
```
It uploads the finished MP3s and the cover, then prints two addresses:
- **Link to send.** A page with one big button that opens the show in Apple Podcasts. Open it in Safari on the iPhone.
  I could not test this button on an iPhone while building it. If it does not open Podcasts, use the feed address.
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

### A photo for the podcast
Put a picture next to the book, in the `books/` folder, named like the book (`Aldous Huxley - Cesur Yeni Dünya.jpg`)
or simply `cover.jpg` (`.jpeg` and `.png` work too). It replaces the cover inside the EPUB, if there is one. The
tool crops it to a centered square, sizes it to 2000 x 2000 pixels (Apple Podcasts asks for 1400 to 3000) and turns
iPhone photos the right way up. It appears as the show's picture and on every episode in the Podcasts app, and
inside each MP3 (lock screen and car displays). The `books/` folder is not committed to git.
For a person with poor eyesight, pick a photo with one clear subject and strong contrast. Send a square photo if you
can: otherwise the middle square is used and the edges are cut off.
Adding or changing the picture re-tags every chapter (fast, no new speech) and `publish` uploads them again as new
episodes, because the picture is part of the MP3 files.
### The link does not open on some Wi-Fi networks (Turkey)
Symptom: the link works on mobile data but not on a home Wi-Fi. The files are fine, the network is the problem.
**What was measured.** With a free measurement service (Globalping) I opened each address from probes inside Turkey.
From four Türk Telekom connections, the `r2.dev` address opened on one and failed on three with a secure-connection
error, while `www.cloudflare.com` opened on all four. So it is not all of Cloudflare, it is the `r2.dev` address.
Backblaze B2 failed the same way on Türk Telekom. Amazon S3 (Frankfurt and Ireland), Google Cloud Storage and Bunny
opened on all four, and on all other Turkish providers tested. Reports on the Cloudflare community forum describe the
same: Turkish providers interfering with Cloudflare traffic, mostly Türk Telekom. A custom domain on Cloudflare uses
the same company's network, so it may or may not help. Amazon S3 and Google Cloud Storage opened fine.
**To check from another country:** the measurement service can test a Turkish provider for you, so you do not need to
be there. `python3 tools/check_link.py` tests from the computer it runs on, so it only helps when run on the Wi-Fi
that causes trouble.
**The fix is to move the files to Google Cloud Storage** (or Amazon S3, below). Only `.env` changes. Google needs no
new account if you already have a Google one, but it needs a Cloud project with billing switched on (a card). The
free monthly allowance is far above what one book needs. Set a budget alert anyway.
*I have not published to Google Cloud Storage or Amazon S3 yet. The tool's storage code is generic, but a first run
may need a small adjustment. Google's own listing example uses the older call, and this tool needs listing to delete
outdated files.*
#### Google Cloud Storage
The menus may have moved since this was written.
1. In console.cloud.google.com, create a project (for example `grandma-audiobook`) and enable billing for it.
2. **Cloud Storage, Create bucket.** Use a random name such as `audio-k3x9q2`, the region `europe-west3` (Frankfurt),
   storage class Standard, and uniform access control. Leave "Enforce public access prevention" off.
3. Open the bucket's **Permissions** tab, choose **Grant access**, enter `allUsers` as the principal and give it the
   role **Storage Object Viewer**. This makes the files readable for anyone who has the link.
4. **IAM and admin, Service accounts:** create one named `uploader`. Back in the bucket's **Permissions** tab, grant
   that service account the role **Storage Object Admin**. The tool needs it to upload, list and delete files.
5. **Cloud Storage, Settings, Interoperability:** create a key for the `uploader` service account. Copy the access key
   and the secret (shown only once).
6. Put these in `.env`:
   ```
   S3_ENDPOINT=https://storage.googleapis.com
   S3_REGION=auto
   S3_ACCESS_KEY_ID=...
   S3_SECRET_ACCESS_KEY=...
   S3_BUCKET=audio-k3x9q2
   PUBLIC_BASE_URL=https://storage.googleapis.com/audio-k3x9q2
   ```
7. Run `publish ... --new-feed`. The show gets a new address, so it has to be followed again.
#### Amazon S3 (alternative)
1. In AWS, create a bucket in `eu-central-1` (Frankfurt) with a random name. Under Permissions, switch off "Block all
   public access", and add this bucket policy (replace the name):
   ```
   {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": "*",
     "Action": "s3:GetObject", "Resource": "arn:aws:s3:::audio-k3x9q2/*"}]}
   ```
2. Create an access key for a user that may read and write this bucket.
3. Set in `.env`:
   ```
   S3_ENDPOINT=https://s3.eu-central-1.amazonaws.com
   S3_REGION=eu-central-1
   S3_ACCESS_KEY_ID=...
   S3_SECRET_ACCESS_KEY=...
   S3_BUCKET=audio-k3x9q2
   PUBLIC_BASE_URL=https://audio-k3x9q2.s3.eu-central-1.amazonaws.com
   ```
4. Run `publish ... --new-feed`.
**If only the name lookup is the problem** (the tool says other DNS servers work): on the iPhone, Settings, Wi-Fi, the
`i` next to the network, Configure DNS, Manual, and use `1.1.1.1` and `8.8.8.8`.
**Until it is fixed:** with the iPhone on mobile data (or a hotspot), follow the show and download all episodes in the
Podcasts app. Downloaded episodes play on any Wi-Fi.
### Trying a different voice or speed without disturbing her
Build the new version, then publish it as a separate show: `publish "book.epub" --new-feed --label v2`. She gets a
second show ("Title (v2)") with its own address. Compare the two, then remove the old one with `unpublish`.
Because the show's address changes, your sister adds it once more. Later `publish` runs update the newest show.

### Removing a show
`./audiobook.command unpublish "book.epub"` deletes the latest show from the storage. Add `--all` to delete every show
of that book. Your local MP3 files are never touched.

### Removing the feature
Delete `src/audiobook/publish/`, the last block in `src/audiobook/cli.py` (the `_register_publish` call), the
`boto3` line in `pyproject.toml`, the `publish|unpublish` entries in `audiobook.command`, and the `S3_...` lines in
`.env.example`.

## Other ways to send the files

The MP3 files in `output/<book>/mp3/` are standard files with chapter numbers in their names and tags. They play in
order in the Files app and in most audio apps. Per-chapter files stay small (about 0.5 MB per minute at the default
quality). Sending them yourself (cloud folder, AirDrop, messaging) works, but the iPhone will not remember a listening
position across separate files. The podcast route above does.

## How it works

`book file → chapters → cleaned text → Turkish normalization (numbers, dates, abbreviations) → sentence chunks →
Azure voice (cached) → chapter audio → loudness normalization → MP3 + tags`

Folder layout for each book:
```
output/<book>/
├── text/    editable chapter text
├── cache/   synthesized pieces (this is what makes re-runs free)
├── mp3/     the finished files
├── state.json, build.log
```

## Adding another voice provider

Implement the `TTSProvider` protocol in `src/audiobook/tts/base.py` in a new file under `src/audiobook/tts/`, then
register it in `PROVIDERS` in `src/audiobook/tts/__init__.py`. Nothing else changes.

## Development

Run the test suite (no internet or Azure key needed; a silent fake voice stands in for Azure):
```
docker run --rm --entrypoint pytest audiobook /app/tests
```
To try the whole pipeline without an Azure account or any cost, use the fake provider. It produces a quiet tone,
not speech: `audiobook build /books/kitap.epub --provider fake --voice fake-voice`

## Limits

- No DRM removal. No OCR for scanned PDFs.
- Pronunciation of foreign names and unusual words can need entries in the `pronunciations:` section of `config.yaml`.
- PDF chapter detection is heuristic. Check it with `chapters` and edit the files in `text/`.
- Numbers written like `5. Sonra` at the start of a sentence are read as cardinal numbers; `3. kat` (followed by a
  lowercase word) is read as an ordinal ("üçüncü kat").
