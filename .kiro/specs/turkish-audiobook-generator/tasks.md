# Implementation Plan

- [x] 1. Project scaffolding
  - Create `pyproject.toml`, `src/audiobook` package, `.gitignore`, `.dockerignore`, `.env.example`, `books/` and `output/` folders
  - Add `config.py` with defaults and `model.py` with `Book` and `Chapter`
  - _Requirements: 8.1, 4.5_

- [x] 2. Turkish text processing
  - [x] 2.1 `text/clean.py`: footnote markers, whitespace, quotes and dashes
    - _Requirements: 3.1_
  - [x] 2.2 `text/normalize.py`: Turkish casing, numbers, ordinals, dates, times, currency, abbreviations
    - _Requirements: 3.2, 3.3_
  - [x] 2.3 `text/pronounce.py`: user pronunciation file
    - _Requirements: 3.5_
  - [x] 2.4 `text/chunk.py`: sentence-aware chunking
    - _Requirements: 3.4_
  - [x] 2.5 Tests for 2.1 to 2.4

- [x] 3. Book readers
  - [x] 3.1 `readers/epub.py` with skipping of non-reading content and DRM detection
    - _Requirements: 1.1, 1.2, 1.3_
  - [x] 3.2 `readers/pdf.py`: header/footer removal, de-hyphenation, paragraphs, chapter detection, scanned-PDF error
    - _Requirements: 2.1 to 2.5_
  - [x] 3.3 `readers/base.py`: format dispatch and writing cleaned chapter text to `text/` (using edited files when present)
    - _Requirements: 2.6_
  - [x] 3.4 Tests with small generated EPUB and PDF samples

- [x] 4. TTS layer
  - [x] 4.1 `tts/base.py` provider protocol and `tts/fake.py` test provider
    - _Requirements: 4.6_
  - [x] 4.2 `tts/azure.py` with SSML, retries and credential handling
    - _Requirements: 4.1 to 4.5_
  - [x] 4.3 `cache.py` with atomic writes and hashed keys, plus tests
    - _Requirements: 6.1, 6.3_

- [x] 5. Audio assembly
  - [x] 5.1 `audio.py`: silence, concatenation, loudness normalization, MP3 encoding, probing durations
    - _Requirements: 5.1, 5.4_
  - [x] 5.2 Optional splitting into parts at paragraph boundaries
    - _Requirements: 5.5_
  - [x] 5.3 `tagging.py` and file naming helpers, plus tests
    - _Requirements: 5.2, 5.3, 5.7_

- [x] 6. Pipeline
  - [x] 6.1 `pipeline.py`: build flow, intro, chapter announcements, state file, skip/resume, chapter selection, progress
    - _Requirements: 5.8, 6.2, 6.4, 6.5, 4.4_
  - [x] 6.2 Pipeline tests with the fake provider, including a simulated mid-run failure and resume

- [x] 7. Command line
  - [x] 7.1 `cli.py`: `build`, `preview`, `chapters`, `estimate`, `voices`; friendly errors and exit codes
    - _Requirements: 7.1 to 7.4, 8.3, 8.4_

- [x] 8. Docker and documentation
  - [x] 8.1 `Dockerfile` with Python and ffmpeg; verify the image builds and commands run
    - _Requirements: 8.1, 8.2_
  - [x] 8.2 `README.md` with setup, Azure credential steps, first build and the PDF editing workflow
    - _Requirements: 8.5_

- [x] 9. Final check
  - Run the full test suite and an end-to-end build of a sample EPUB using the fake provider inside Docker

- [x] 10. Publish as a private podcast
  - [x] 10.1 `publish/feed.py`: RSS feed and show page
  - [x] 10.2 `publish/storage.py`: S3-compatible storage, credentials from `.env`, in-memory fake
  - [x] 10.3 `publish/publisher.py`: episodes from `state.json`, secret folder, upload only new files, delete outdated ones, new feed, unpublish, dry run
  - [x] 10.4 `publish` and `unpublish` commands, wired into `audiobook.command`
  - [x] 10.5 Tests, plus an end-to-end run against a local S3-compatible server
  - [x] 10.6 README section
    - _Requirements: 9.1 to 9.9_
  - [ ] 10.7 First real run against Cloudflare R2 and an iPhone (needs the user's account and phone)

- [x] 11. Voice cloning with XTTS
  - [x] 11.1 Local voice server, setup script and `xtts` provider
  - [x] 11.2 Cache identity that follows the recording (`cache_voice_id`)
  - [x] 11.3 `tools/prepare_voice.py` and `xtts-test.command` (quick test and `--full`)
  - [x] 11.4 `docs/voice-sample.md` and README section
    - _Requirements: 10.1 to 10.7_
  - [ ] 11.5 Listening test with the second family member's recording, then decide on a full book
