#!/bin/bash
# Starts the local voice-cloning server. Keep this window open while building or previewing with provider: xtts.
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv-xtts/bin/python ]; then
  echo "XTTS is not set up yet. Run: tools/setup_xtts.sh" >&2
  exit 1
fi
if curl -s --noproxy '*' -m 2 http://127.0.0.1:8020/health >/dev/null 2>&1; then
  echo "The voice server is already running."
  exit 0
fi
exec .venv-xtts/bin/python tools/xtts_server.py
