#!/bin/bash
# Try a cloned voice on the first chapter of the book. One command does everything:
# prepares the recording, starts the voice server, renders, and stops the server again.
#
#   ./xtts-test.command mom            the whole of chapter 3 (about 50 minutes, keep the Mac plugged in)
#   ./xtts-test.command mom --quick    quick test: the first 3 paragraphs of chapter 3 (about 3 minutes)
#   ./xtts-test.command               uses the newest recording in voices/
#
# "mom" is the name of a recording in the voices/ folder: voices/mom.m4a (or .mp3, .wav, ...).
# Results: output/xtts-test/<name>/ (one folder per voice, so recordings can be compared).
# See docs/voice-sample.md for the text to record.

CHAPTER=3        # 3 = "BİRİNCİ BÖLÜM", the first real chapter (1 = title page, 2 = preface)
PARAGRAPHS=3     # length of the --quick test

cd "$(dirname "$0")" || exit 1

name=""
full=1
for arg in "$@"; do
  case "$arg" in
    --quick) full=0 ;;
    --full) full=1 ;;
    -*) echo "Unknown option $arg" >&2; exit 1 ;;
    *) name="$arg" ;;
  esac
done

if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
  echo "Docker is not running. Start Docker Desktop and try again." >&2
  exit 1
fi
if [ ! -x .venv-xtts/bin/python ]; then
  echo "XTTS is not set up yet. Run: tools/setup_xtts.sh" >&2
  exit 1
fi
if ! docker image inspect audiobook >/dev/null 2>&1; then
  ./audiobook.command update-image || exit 1
fi

# Which voice?
audio_ext='\.(wav|m4a|mp3|aac|caf|flac|ogg|aiff)$'
if [ -z "$name" ]; then
  newest=$(ls -t voices 2>/dev/null | grep -iE "$audio_ext" | head -1)
  [ -n "$newest" ] || { echo "No recordings in voices/. Record the text in docs/voice-sample.md and save it there." >&2; exit 1; }
  name="${newest%.*}"
  echo "No voice given. Using the newest recording: $name"
fi
if ! printf '%s' "$name" | grep -qE '^[A-Za-z0-9_-]+$'; then
  echo "The voice name may only contain letters, digits, - and _ (got '$name')." >&2
  exit 1
fi

# Prepare voices/<name>.wav from the original recording when it is missing or older than the recording.
source_file=$(ls -t voices/"$name".* 2>/dev/null | grep -iE "$audio_ext" | grep -viE '\.wav$' | head -1)
wav="voices/$name.wav"
if [ -n "$source_file" ] && { [ ! -f "$wav" ] || [ "$source_file" -nt "$wav" ]; }; then
  echo "Preparing the recording $(basename "$source_file")..."
  docker run --rm --entrypoint python -v "$PWD/voices:/voices" \
    -v "$PWD/tools/prepare_voice.py:/prepare_voice.py:ro" audiobook \
    /prepare_voice.py "/voices/$(basename "$source_file")" "/voices/$name.wav" || exit 1
elif [ ! -f "$wav" ]; then
  echo "No recording named '$name' in voices/. Available: $(ls voices | grep -iE "$audio_ext" | sed -E 's/\.[^.]+$//' | sort -u | tr '\n' ' ')" >&2
  exit 1
fi

# Which book?
book=$(ls books 2>/dev/null | grep -iE '\.(epub|pdf)$' | head -1)
[ -n "$book" ] || { echo "No .epub or .pdf in books/." >&2; exit 1; }
echo "Book: $book | chapter $CHAPTER | voice: $name"

# Start the voice server unless it is already running.
mkdir -p output/xtts-test
started_server=0
stop_server() {
  if [ "$started_server" = "1" ]; then
    pkill -f "tools/xtts_server.py" 2>/dev/null
    echo "Voice server stopped."
  fi
}
trap stop_server EXIT
if curl -s --noproxy '*' -m 2 http://127.0.0.1:8020/health >/dev/null 2>&1; then
  echo "The voice server is already running."
else
  echo "Starting the voice server (about a minute)..."
  nohup caffeinate -i ./xtts.command > output/xtts-test/server.log 2>&1 &
  started_server=1
  ready=0
  for _ in $(seq 1 60); do
    if curl -s --noproxy '*' -m 2 http://127.0.0.1:8020/health >/dev/null 2>&1; then ready=1; break; fi
    sleep 5
  done
  if [ "$ready" != "1" ]; then
    echo "The voice server did not start. Last lines of output/xtts-test/server.log:" >&2
    tail -8 output/xtts-test/server.log >&2
    exit 1
  fi
fi

out="/output/xtts-test/$name"
if [ "$full" = "1" ]; then
  echo "Rendering the whole of chapter $CHAPTER. This takes a long time; progress is shown below."
  caffeinate -i ./audiobook.command build "$book" --provider xtts --voice "$name" --chapters "$CHAPTER" -o "$out"
  status=$?
else
  echo "Rendering a quick test: the first $PARAGRAPHS paragraphs of chapter $CHAPTER."
  caffeinate -i ./audiobook.command preview "$book" --provider xtts --voice "$name" --chapter "$CHAPTER" --paragraphs "$PARAGRAPHS" -o "$out"
  status=$?
fi

if [ $status -eq 0 ]; then
  result=$(find "output/xtts-test/$name" \( -name 'preview.mp3' -o -name "0$CHAPTER - *.mp3" \) -newer "$wav" 2>/dev/null | head -1)
  echo
  echo "Done. Listen to: ${result:-output/xtts-test/$name}"
  [ -n "$result" ] && open -R "$result" 2>/dev/null
fi
exit $status
