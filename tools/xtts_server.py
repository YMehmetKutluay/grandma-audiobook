"""A small local text-to-speech server for XTTS v2 voice cloning.

Runs natively on the Mac (not in Docker), because Docker cannot use the Mac's GPU and the model is big. The audiobook
tool, running in Docker, sends it text and receives audio. It only listens on this computer (127.0.0.1).

Start it with ./xtts.command. The first start downloads the model (about 3.5 GB), and every start loads it, which takes about a minute.

Voices are reference recordings: voices/<name>.wav (mono, at least 10 seconds of clean speech, prepared by
tools/prepare_voice.py). The whole recording is used.
"""

import hashlib
import io
import json
import math
import os
import re
import sys
import tempfile
import time
from urllib.parse import urlsplit
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VOICES_DIR = Path(os.environ.get("XTTS_VOICES_DIR", ROOT / "voices"))
PORT = int(os.environ.get("XTTS_PORT", "8020"))
DEVICE = os.environ.get("XTTS_DEVICE", "cpu")
LICENSE_MARKER = ROOT / ".venv-xtts" / ".license-accepted"
# Seconds of the recording that shape the speaking style (pace, expression). The library default is 6, which ignores
# most of a recording. "all" uses the whole recording, a number caps it. The recording is split into clips of under 30
# seconds, because the model cuts each clip at 30 seconds.
_COND = os.environ.get("XTTS_GPT_COND_LEN", "all").strip().lower()
GPT_COND_LEN = None if _COND == "all" else int(_COND)
SETUP_VERSION = "call" if GPT_COND_LEN is None else f"c{GPT_COND_LEN}"  # part of the voice's identity: audio made with another setup is not reused
MAX_TEXT_CHARS = 400  # XTTS truncates Turkish pieces longer than about 226 characters; the tool sends at most 220
NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,60}")
MODEL_NAME = "tts_models/multilingual/multi-dataset/xtts_v2"

if not LICENSE_MARKER.exists():
    sys.exit("The XTTS license has not been accepted. Run tools/setup_xtts.sh first (it explains the license).")
os.environ["COQUI_TOS_AGREED"] = "1"

import numpy as np  # noqa: E402
from reference_clips import split_reference  # noqa: E402
import soundfile as sf  # noqa: E402
from TTS.api import TTS  # noqa: E402

print(f"Loading XTTS v2 on {DEVICE} (about a minute)...", flush=True)
_started = time.time()
MODEL = TTS(MODEL_NAME).to(DEVICE).synthesizer.tts_model
SAMPLE_RATE = 24000
print(f"Model ready after {time.time() - _started:.0f}s.", flush=True)

_latents: dict[str, tuple[str, object, object]] = {}  # voice -> (file hash, gpt latent, speaker embedding)


def voice_file(name: str) -> Path | None:
    if not NAME_RE.fullmatch(name):
        return None
    path = VOICES_DIR / f"{name}.wav"
    return path if path.is_file() else None


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:10]


def list_voices() -> dict[str, str]:
    return {p.stem: f"{file_hash(p)}-{SETUP_VERSION}" for p in sorted(VOICES_DIR.glob("*.wav")) if NAME_RE.fullmatch(p.stem)}


def latents_for(name: str, path: Path):
    digest = file_hash(path)
    cached = _latents.get(name)
    if cached is None or cached[0] != digest:  # computed once per voice, and again if the recording changes
        with tempfile.TemporaryDirectory() as folder:
            clips, total = split_reference(path, Path(folder))
            style_seconds = math.ceil(total) if GPT_COND_LEN is None else min(GPT_COND_LEN, math.ceil(total))
            gpt_latent, speaker_embedding = MODEL.get_conditioning_latents(
                audio_path=[str(clip) for clip in clips], gpt_cond_len=style_seconds, gpt_cond_chunk_len=6
            )
        cached = (digest, gpt_latent, speaker_embedding)
        _latents[name] = cached
    return cached[1], cached[2]


def synthesize(text: str, voice: str, speed: float, language: str) -> bytes:
    path = voice_file(voice)
    gpt_latent, speaker_embedding = latents_for(voice, path)
    # The audiobook tool already sends sentence-sized pieces (at most about 250 characters), so XTTS's own
    # splitter, which needs a large extra library, is not used.
    out = MODEL.inference(text, language, gpt_latent, speaker_embedding, speed=speed, enable_text_splitting=False)
    wav = out["wav"]
    wav = wav.cpu().numpy() if hasattr(wav, "cpu") else np.asarray(wav)
    buffer = io.BytesIO()
    sf.write(buffer, wav.astype(np.float32), SAMPLE_RATE, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: bytes, content_type: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    @property
    def route(self) -> str:
        """The request path. Clients behind a proxy may send a full URL instead of just the path."""
        return urlsplit(self.path).path

    def do_GET(self) -> None:  # noqa: N802
        if self.route == "/health":
            self._json(200, {"status": "ok", "device": DEVICE})
        elif self.route == "/voices":
            self._json(200, {"voices": list_voices()})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.route != "/synthesize":
            return self._json(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            request = json.loads(self.rfile.read(length) or b"{}")
            text = str(request["text"]).strip()
            voice = str(request["voice"])
            speed = float(request.get("speed", 1.0))
            language = str(request.get("language", "tr"))
        except (KeyError, ValueError, json.JSONDecodeError):
            return self._json(400, {"error": "Expected JSON with 'text' and 'voice'."})
        if not text or len(text) > MAX_TEXT_CHARS:
            return self._json(400, {"error": f"Text must be 1 to {MAX_TEXT_CHARS} characters."})
        if voice_file(voice) is None:
            return self._json(404, {"error": f"Voice '{voice}' not found. Available: {', '.join(list_voices()) or 'none'}"})
        started = time.time()
        try:
            audio = synthesize(text, voice, max(0.5, min(speed, 2.0)), language)
        except Exception as exc:  # report the problem to the caller instead of dropping the connection
            print(f"ERROR: {exc.__class__.__name__}: {exc}", flush=True)
            return self._json(500, {"error": f"{exc.__class__.__name__}: {exc}"})
        seconds = (len(audio) - 44) / (SAMPLE_RATE * 2)
        print(f"{len(text):4d} chars -> {seconds:5.1f}s audio in {time.time() - started:5.1f}s", flush=True)
        self._send(200, audio, "audio/wav")

    def log_message(self, format: str, *args) -> None:  # silence the default per-request log lines
        pass


if __name__ == "__main__":
    server = HTTPServer(("127.0.0.1", PORT), Handler)  # one request at a time: the model cannot run two at once
    print(f"Listening on http://127.0.0.1:{PORT}. Voices: {', '.join(list_voices()) or 'none yet'}. Ctrl+C stops.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
