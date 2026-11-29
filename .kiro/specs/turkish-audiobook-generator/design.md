# Design Document

## Overview

A Python command-line tool, packaged in Docker, that turns an EPUB or text-based PDF into a folder of per-chapter MP3 files using a cloud TTS service (Azure Neural TTS by default).

The build is a pipeline of stages. Each stage writes its result to disk, so every stage can be inspected and re-run, and the expensive stage (speech synthesis) can be resumed.

```
book file ──► Reader ──► Book model ──► Cleaner/Normalizer ──► Chunker
                                                                  │
 MP3 files ◄── Encoder/Tagger ◄── Chapter assembler ◄── TTS provider (+ cache)
```

## Technology choices

| Concern | Choice | Reason |
|---|---|---|
| Language | Python 3.12 | Installed already; strong text and audio libraries |
| CLI | Typer | Simple commands with generated `--help` |
| EPUB | `ebooklib` + `beautifulsoup4` | Reads chapters, metadata and cover |
| PDF | `pymupdf` | Fast, gives text blocks with positions (needed for header/footer removal) and outline |
| Turkish numbers | Own small module (number → words) | Few dependencies; Turkish rules are well defined. Revisit if a good library exists at implementation time |
| TTS (default) | Azure Speech SDK for Python, REST fallback | Turkish neural voices `tr-TR-EmelNeural` and `tr-TR-AhmetNeural` |
| Audio | `ffmpeg` (via subprocess) | Concatenation, loudness normalization, MP3 encoding |
| Tags | `mutagen` | ID3 title, album, artist, track, cover |
| Tests | `pytest` | Standard |

## Project layout

```
audiobook/
├── Dockerfile
├── pyproject.toml
├── README.md
├── .env.example            # AZURE_SPEECH_KEY, AZURE_SPEECH_REGION
├── books/                  # input (mounted into container)
├── output/                 # results (mounted into container)
└── src/audiobook/
    ├── cli.py              # Typer commands
    ├── config.py           # settings: voice, rate, intro, max part minutes
    ├── model.py            # Book, Chapter dataclasses
    ├── readers/
    │   ├── base.py         # BookReader protocol + format dispatch
    │   ├── epub.py
    │   └── pdf.py
    ├── text/
    │   ├── clean.py        # artifacts, whitespace, footnote markers
    │   ├── normalize.py    # numbers, dates, abbreviations
    │   ├── pronounce.py    # user pronunciation file
    │   └── chunk.py        # sentence-aware splitting
    ├── tts/
    │   ├── base.py         # TTSProvider protocol
    │   └── azure.py
    ├── cache.py            # chunk audio cache
    ├── audio.py            # ffmpeg: join, loudnorm, split, encode
    ├── tagging.py          # mutagen
    └── pipeline.py         # orchestrates stages, resume, progress
```

## Components

### Book model (`model.py`)
```python
@dataclass
class Chapter:
    index: int          # 1-based reading order
    title: str          # may be empty
    text: str           # cleaned paragraphs separated by blank lines

@dataclass
class Book:
    title: str
    author: str
    cover: bytes | None
    chapters: list[Chapter]
```

### Readers (`readers/`)
`read_book(path) -> Book` picks the reader by file extension.

**EPUB:** walk the spine in order, convert each document's HTML to paragraphs (headings become the chapter title). Skip documents flagged as cover, table of contents, copyright or navigation, and documents with almost no text. Merge very short consecutive sections into the previous chapter so a book isn't split into dozens of tiny files. If the file is encrypted (the `META-INF/encryption.xml` or `rights.xml` markers, or unreadable content), raise `ProtectedBookError`.

**PDF:**
1. Extract text blocks per page with positions.
2. Detect repeated headers/footers: text that appears in the top or bottom margin on many pages, ignoring digits. Drop them, and drop bare page numbers.
3. Rejoin lines into paragraphs; remove hyphenation at line ends (`ya-\nzar` → `yazar`), treating Turkish words carefully (only join when the next line starts with a lowercase letter).
4. Chapters: use the PDF outline if present. Otherwise match headings (`BÖLÜM 3`, `Birinci Bölüm`, short all-caps lines, numbered titles). If nothing is found, split into parts of a maximum length.
5. If total extractable text is below a threshold per page, raise `ScannedPdfError`.
6. Write cleaned chapter text files for inspection (see Data layout).

### Text processing (`text/`)
Applied to each chapter in order: `clean` → `pronounce` (user replacements) → `normalize` → `chunk`.

- **clean:** removes footnote markers (superscript digits, `[1]`), collapses whitespace, standardizes quotes and dashes.
- **normalize:** expands cardinals (`1453` → `bin dört yüz elli üç`), ordinals (`3.` / `3'üncü`), years, dates (`12.05.1980`), times, percentages, currency (`₺`, `TL`) and a table of common abbreviations (`Dr.`, `Prof.`, `vb.`, `vs.`, `örn.`). Turkish suffixes attached with an apostrophe (`1990'larda`) keep the suffix. Casing uses Turkish rules (`İ`→`i`, `I`→`ı`) and never Python's default `.lower()` on those letters.
- **pronounce:** a `pronunciations.txt` file with `word=replacement` lines, applied as whole-word replacements.
- **chunk:** splits on sentence boundaries to at most `max_chars` (default 2,000, below the provider limit). A sentence longer than the limit is split at commas, then at spaces. Chunks never cut inside a word. A paragraph break is kept as a pause marker so the chapter assembler can add a short silence.

### TTS provider (`tts/`)
```python
class TTSProvider(Protocol):
    name: str
    max_chars: int
    def synthesize(self, text: str, voice: str, rate: float) -> bytes: ...  # returns audio bytes (MP3 or WAV)
    def list_voices(self, locale: str = "tr-TR") -> list[Voice]: ...
```
`AzureProvider` builds SSML (`<speak>` with `<voice>` and `<prosody rate=...>`), escapes XML characters in the text, requests a fixed output format, and retries temporary errors (HTTP 429, 5xx, timeouts) with exponential backoff and jitter, up to 5 attempts. Non-retryable errors (bad credentials, bad voice name) fail immediately with a clear message. Credentials come from environment variables `AZURE_SPEECH_KEY` and `AZURE_SPEECH_REGION`, and are never logged.

Adding a provider means adding one file in `tts/` that implements the protocol and registering its name in `config`.

### Cache (`cache.py`)
Each synthesized chunk is saved as `cache/<provider>/<sha256>.mp3` where the hash covers `provider + voice + rate + chunk text`. A cache hit skips the API call. Editing a chapter's text changes only the hashes of the affected chunks, so only those are re-synthesized. Writes go to a temporary file and are renamed, so an interrupted run never leaves a half-written file.

### Audio (`audio.py`)
For each chapter:
1. Gather the chunk audio files in order, inserting short silence files between paragraphs (about 0.6 s) and between the title announcement and the body (about 1 s).
2. Concatenate with ffmpeg's concat demuxer.
3. Apply loudness normalization (`loudnorm`, target about -16 LUFS) so volume is consistent across chapters. Done once on the chapter result, not per chunk.
4. Encode to MP3 (mono, 64–96 kbps is enough for speech and keeps files small for sharing).

**Optional splitting:** if `--max-part-minutes` is set and the chapter is longer, the assembler divides the chapter's paragraph list into parts of roughly equal duration using each chunk's known duration (read with ffprobe), cutting only at paragraph boundaries. Each part is encoded as its own MP3 named `NN - Title (1 of 3).mp3`. Without the option, one file per chapter is produced. Changing the option later reuses the cache, so re-splitting costs no new API calls.

### Tagging (`tagging.py`)
Writes ID3 tags with `mutagen`: title (chapter title), album (book title), artist (author), track number (`index/total`) and the cover image. For split parts, the title includes the part number.

### File names
`NN - Title.mp3` with `NN` zero-padded to the width needed for the chapter count. Turkish characters are kept. Only characters not allowed in file names (`/ : * ? " < > |`) are removed, and titles are trimmed to a sensible length. Untitled chapters become `Bölüm N`.

### Intro
Unless disabled, the first output file starts with a spoken line: "{title}, {author}." (e.g. "Kitabın adı, yazar adı.") followed by a pause, before the first chapter's title and text. Spoken chapter titles are announced at the start of each chapter file.

### Pipeline (`pipeline.py`)
```
build(book_path, options):
    book = read_book(book_path)                # also writes text/ files
    select chapters per --chapters
    for chapter in chapters:
        if output file(s) exist and chapter fingerprint unchanged: skip
        chunks = process_text(chapter)
        for chunk in chunks: audio = cache.get_or_synthesize(chunk)
        assemble, normalize, encode, tag
        update state
        report progress
```
A small `state.json` per book records, for each chapter, a fingerprint of its text and settings plus the output file names. A chapter is skipped only when its fingerprint matches and its output files exist.

On failure after retries: stop, leave the cache and finished chapters intact, and report the failing chapter and chunk. Running the same command again continues from there.

### CLI (`cli.py`)
| Command | Behavior |
|---|---|
| `build BOOK [--voice] [--rate] [--chapters 3-5] [--no-intro] [--max-part-minutes N] [--provider]` | Full pipeline |
| `preview BOOK [--chapter N] [--paragraphs 3]` | Synthesizes a short excerpt to `preview.mp3` |
| `chapters BOOK` | Lists detected chapters with titles and character counts |
| `estimate BOOK` | Total characters and estimated duration; no API calls. Duration is estimated from characters at about 14–15 characters per second at rate 1.0 |
| `voices` | Lists available Turkish voices for the provider |

Errors are caught at the top level and shown as one-line messages with a suggested fix and a non-zero exit code. A `--verbose` flag shows details.

## Data layout

```
output/<book-slug>/
├── text/               # cleaned chapter text, one .txt per chapter (inspect and edit)
├── cache/              # synthesized chunks
├── mp3/                # final per-chapter files — the files to send to the listener
├── state.json
└── build.log
```
If a file exists in `text/` and the user edited it, `build` uses the edited version. This is how the user fixes extraction mistakes, especially in PDFs.

## Configuration
Defaults live in `config.py` and can be overridden by a `config.toml` next to the books, then by command-line flags. Settings: provider, voice, rate, intro on/off, max part minutes, max chunk characters, output bitrate. Secrets are only read from environment variables or a `.env` file listed in `.gitignore` and `.dockerignore`.

## Docker
- Base image `python:3.12-slim`, with `ffmpeg` installed from apt.
- Entry point is the `audiobook` command.
- Run example:
  ```
  docker run --rm --env-file .env \
    -v "$PWD/books:/books" -v "$PWD/output:/output" \
    audiobook build /books/kitap.epub
  ```
- The image is the same on Apple Silicon (arm64). No GPU is needed because synthesis happens in the cloud.

## Error handling summary
| Situation | Behavior |
|---|---|
| DRM-protected EPUB | `ProtectedBookError`, message explains a DRM-free file is required |
| Scanned PDF | `ScannedPdfError`, message explains OCR isn't supported |
| Missing credentials | Message names the missing environment variable |
| Temporary API failure | Retries with backoff, then stops with chapter/chunk reported |
| Invalid voice | Message suggests the `voices` command |
| Invalid chapter selection | Message shows the valid range |
| ffmpeg failure | Shows the ffmpeg error output, keeps intermediate files |

## Testing strategy
Tests are written alongside implementation tasks and focus on logic that is easy to get wrong:
- Turkish number, date and abbreviation normalization (table-driven cases).
- Turkish casing for `I/ı/İ/i`.
- Chunker never exceeds the limit or splits inside words.
- PDF header/footer removal and de-hyphenation on small sample inputs.
- Cache keys change when text, voice or rate change.
- Pipeline resume, using a fake TTS provider that returns short silent audio, including a simulated mid-run failure.
- File naming with Turkish characters and forbidden characters.

The fake provider also lets the whole pipeline run in tests without network access or cost.

## Risks and open points
- **Pronunciation of names and foreign words:** neural voices sometimes misread these. The pronunciation file is the remedy.
- **PDF quality varies:** extraction is heuristic. The editable `text/` folder and `chapters` command exist for this reason.
- **Provider pricing and limits change:** check Azure's current free tier and per-character price before a first full build. `estimate` gives the character count to compare against it.
- **Number-to-words:** a custom module is planned. If a maintained Turkish library is found during implementation, it can replace it behind the same function.

## Publishing as a podcast (Requirement 9)

All code lives in `src/audiobook/publish/` and registers its commands from one call at the bottom of `cli.py`.

```
state.json (from build) ──► publisher ──► feed.py (RSS + page) ──► storage.py ──► S3-compatible bucket
```

- **`feed.py`:** builds the RSS 2.0 feed with iTunes tags (`itunes:type` serial, episode numbers, durations, cover) and the show page, a large-print HTML page whose button opens the feed through the `podcast://` address. Both are pure functions, tested without a network.
- **`storage.py`:** a small `Storage` protocol (`exists`, `upload_file`, `put_bytes`, `list_keys`, `delete_keys`). `S3Storage` implements it with boto3 and works with any S3-compatible service. Checksum headers are set to "when required", because several S3-compatible services reject the newer default. `MemoryStorage` records every write for tests. Credentials come from `S3_ENDPOINT`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_BUCKET` and `PUBLIC_BASE_URL`.
- **`publisher.py`:** maps `state.json` (chapter to files plus a content fingerprint) to episodes.
  - **Remote names:** `<chapter>-<first 8 characters of the fingerprint>[-pN].mp3`. A name therefore identifies its content. Existing files of the same size are skipped, and a changed chapter yields a new name and a new episode ID.
  - **Upload order:** audio and cover first, then the feed and page last, so the feed never points at a missing file. Files in the show folder that are no longer referenced are deleted afterwards.
  - **Secret address:** `<ascii slug>-<random token>`, created once and recorded in `output/<book>/publish.json` (no secrets, only the folder name, date and label). `--new-feed` appends a second entry. A dry run does not write it.
  - **Dates:** episode dates are placed in the past (90 days back plus one hour per episode), so apps never hide episodes as future releases.
- **`cli.py` (publish):** `publish` and `unpublish`. `audiobook.command` passes `config.yaml` and `.env` to them like to the other commands.

### Verification done
Unit tests use `MemoryStorage`. The full flow was also run against a local S3-compatible server in Docker, then checked over plain HTTP: feed content type, Turkish characters, file sizes against the feed, byte-range requests (needed for seeking), identical downloads, cover and page. Not verified: the real Cloudflare R2 service, and how Apple Podcasts on an iPhone reacts to the feed and to the page's button. These need a first test with the real account and an iPhone.

### Known limits
- The free `r2.dev` address is rate-limited by Cloudflare and not meant for production. A custom domain would replace it.
- Apple Podcasts keeps its own listening position per episode. A replaced chapter starts again.
- Private feeds are stored on the device where they were added, so each device needs the show added once.

## Voice cloning with XTTS (Requirement 10)

- **Why a separate server:** Docker on a Mac cannot use the GPU, and the model needs about 2 GB of memory. `tools/xtts_server.py` therefore runs natively (in `.venv-xtts`, built by `tools/setup_xtts.sh`) and listens on 127.0.0.1 only. The `xtts` provider (`tts/xtts.py`) calls it over HTTP from the container (`host.docker.internal`).
- **Voices:** a voice is a file `voices/<name>.wav`. The server computes the voice's conditioning once and again if the file changes. `GET /voices` returns each name with a fingerprint of its file.
- **Cache safety:** providers may define `cache_voice_id(voice)`. The pipeline uses it (name plus fingerprint) in the cache key and in chapter fingerprints, so a re-recording under the same name never reuses old audio. Other providers are unaffected.
- **Piece length:** the provider sends at most 220 characters per request, because XTTS warns of truncated audio for Turkish above 226. The model's own sentence splitter is turned off (it needs a large extra library).
- **Preparing recordings:** `tools/prepare_voice.py` (run inside the Docker image, which has ffmpeg) trims leading silence, applies a high-pass filter and loudness normalization, and cuts at the last pause within 28 seconds. It warns about clipping, very short recordings and constant noise.
- **Version pins:** PyTorch 2.8 and transformers 4.57. Newer PyTorch needs native ffmpeg libraries, and newer transformers breaks XTTS.
- **Measured:** about 1.6 times slower than playback on an Apple M1 with 8 GB, in steady state. CPU and GPU (MPS) were equally fast, so the CPU is used.
