#!/bin/bash
# Runs the audiobook tool in Docker.
#
#   ./audiobook.command                      pick a book from books/ and convert it (also works by double-clicking)
#   ./audiobook.command kitap.epub           convert books/kitap.epub (same as: build kitap.epub)
#   ./audiobook.command preview kitap.epub   any command: build, preview, chapters, estimate, voices, --help
#   ./audiobook.command build kitap.epub --rate 0.9 --chapters 1-3
#   ./audiobook.command calibrate            set the voice's speed and pauses to match its recording (build does it once, too)
#
# Voice, speed, pauses and other settings are read from config.yaml in this folder.
# Options typed on the command line override config.yaml for that run.
#   ./audiobook.command publish kitap.epub   publish the built book as a private podcast (see README)
#   ./audiobook.command update-image         rebuild the Docker image after changing the code


cd "$(dirname "$0")" || exit 1
IMAGE=audiobook

pause_if_double_clicked() {
  if [ -z "${1:-}" ] && [ -t 0 ] && [ "${INTERACTIVE:-0}" = "1" ]; then
    echo
    read -r -p "Press Enter to close..." _
  fi
}

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker was not found. Install and start Docker Desktop first." >&2
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "Docker is not running. Start Docker Desktop and try again." >&2
  exit 1
fi

build_image() {
  echo "Building the Docker image (this takes a few minutes the first time)..."
  docker build -t "$IMAGE" . || exit 1
}

if [ "${1:-}" = "update-image" ]; then
  build_image
  exit 0
fi
if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  build_image
fi

mkdir -p books output

# No arguments: let the user choose a book.
INTERACTIVE=0
if [ $# -eq 0 ]; then
  INTERACTIVE=1
  files=()
  while IFS= read -r f; do files+=("$f"); done < <(cd books && ls -1 | grep -iE '\.(epub|pdf)$')
  if [ ${#files[@]} -eq 0 ]; then
    echo "No .epub or .pdf files found in the books/ folder. Copy a book there and run this again."
    pause_if_double_clicked ""
    exit 1
  fi
  echo "Which book do you want to convert?"
  select choice in "${files[@]}"; do
    [ -n "${choice:-}" ] && break
  done
  set -- build "$choice"
fi

# "kitap.epub" alone means "build kitap.epub".
case "$1" in
  *.epub|*.EPUB|*.pdf|*.PDF) set -- build "$@" ;;
esac

# Turn file names that exist in books/ into container paths.
args=()
for a in "$@"; do
  name="${a#books/}"
  if [ -f "books/$name" ]; then
    args+=("/books/$name")
  else
    args+=("$a")
  fi
done

# The .env file holds the storage settings. Only publishing needs it.
env_args=()
if [ -f .env ]; then
  env_args=(--env-file .env)
else
  case "${args[0]}" in
    publish|unpublish)
      if ! printf '%s\n' "${args[@]}" | grep -q -e '--dry-run'; then
        echo "Missing .env file with your storage settings. Run: cp .env.example .env  and fill it in (see README)." >&2
        pause_if_double_clicked ""
        exit 1
      fi
      ;;
  esac
fi

tty_args=()
[ -t 0 ] && [ -t 1 ] && tty_args=(-it)

# Settings come from config.yaml in this folder (unless --config is given explicitly).
config_mount=()
case "${args[0]}" in
  build|preview|chapters|estimate|publish|unpublish|calibrate)
    if [ -f config.yaml ] && ! printf '%s\n' "${args[@]}" | grep -q -- '^--config'; then
      case "${args[0]}" in
        build|calibrate) config_mount=(-v "$PWD/config.yaml:/config.yaml") ;;  # writable: calibrating a voice saves its result here
        *) config_mount=(-v "$PWD/config.yaml:/config.yaml:ro") ;;
      esac
      args+=(--config /config.yaml)
    fi
    ;;
esac
# Calibrating a voice needs the original recording and the text it reads.
voice_mounts=()
case "${args[0]}" in
  build|calibrate)
    [ -d voices ] && voice_mounts+=(-v "$PWD/voices:/voices:ro")
    [ -d docs ] && voice_mounts+=(-v "$PWD/docs:/docs:ro")
    ;;
esac

# Only one conversion of a given book at a time: two at once would overwrite each other's files.
name_args=()
if [ "${args[0]}" = "build" ]; then
  book_arg=""
  for a in "${args[@]}"; do
    case "$a" in *.epub|*.EPUB|*.pdf|*.PDF) book_arg="$a"; break ;; esac
  done
  container="audiobook-build-$(printf '%s' "$book_arg" | cksum | cut -d' ' -f1)"
  if [ -n "$(docker ps -q --filter "name=^${container}$")" ]; then
    echo "This book is already being converted (in another window?). Wait for it to finish, or stop it first." >&2
    pause_if_double_clicked ""
    exit 1
  fi
  name_args=(--name "$container")
fi

docker run --rm ${name_args[@]+"${name_args[@]}"} ${tty_args[@]+"${tty_args[@]}"} ${env_args[@]+"${env_args[@]}"} \
  ${config_mount[@]+"${config_mount[@]}"} ${voice_mounts[@]+"${voice_mounts[@]}"} \
  -v "$PWD/books:/books" \
  -v "$PWD/output:/output" \
  "$IMAGE" "${args[@]}"
status=$?

if [ "${args[0]}" = "build" ] && [ $status -eq 0 ]; then
  echo
  echo "Finished. The MP3 files are in the output/ folder (output/<book name>/mp3)."
  open output 2>/dev/null || true
fi
pause_if_double_clicked ""
exit $status
