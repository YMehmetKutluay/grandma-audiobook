#!/bin/bash
# One-time setup of the local XTTS v2 voice cloning environment in .venv-xtts (about 1 GB, plus a model of about 3.5 GB downloaded on first use).
#   tools/setup_xtts.sh                    asks you to accept the model license
#   tools/setup_xtts.sh --accept-license   accept it without asking
# To remove everything again, delete the .venv-xtts folder and ~/.cache/huggingface/hub/models--tts-hub--XTTS-v2
set -e
cd "$(dirname "$0")/.."

if ! command -v uv >/dev/null 2>&1; then
  echo "This setup needs 'uv' (a Python installer). Install it with: brew install uv" >&2
  exit 1
fi

cat <<'EOF'
XTTS v2 is released under the Coqui Public Model License: personal and non-commercial use only.
You may not sell the generated audio or use it commercially. The recordings you clone must be of voices you
have the right to use (your own, or someone who agreed).
EOF
if [ "${1:-}" != "--accept-license" ]; then
  read -r -p "Do you accept these terms? (yes/no) " answer
  [ "$answer" = "yes" ] || { echo "Not accepted. Nothing installed."; exit 1; }
fi

# PyTorch only supports Apple Silicon with a native (arm64) Python. Some Macs have Intel tools running through
# Rosetta, so ask uv explicitly for an arm64 Python 3.12.
uv python install 3.12 --python-platform aarch64-apple-darwin >/dev/null 2>&1 || true
rm -rf .venv-xtts
uv venv --python cpython-3.12-macos-aarch64-none .venv-xtts

# These versions work together. Newer PyTorch needs native ffmpeg libraries, and newer transformers breaks XTTS.
uv pip install --python .venv-xtts/bin/python \
  "torch==2.8.*" "torchaudio==2.8.*" "coqui-tts" "transformers>=4.57,<5" soundfile six

touch .venv-xtts/.license-accepted
echo "Done. Start the voice server with ./xtts.command"
