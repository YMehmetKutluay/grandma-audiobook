import io
import wave
from dataclasses import replace

import numpy as np
import pytest

from audiobook import calibrate as cal
from audiobook import cli
from audiobook.config import Settings, load_settings, save_voice_profile, voice_profile
from audiobook.errors import AudiobookError, ConfigError
from audiobook.pipeline import prepare_paragraphs

SR = cal.SAMPLE_RATE


def speech(seconds: float) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    return (0.3 * np.sin(2 * np.pi * 150 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t))).astype(np.float32)


def quiet(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * SR), dtype=np.float32)


def wav_bytes(x: np.ndarray, rate: int = SR) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
    return out.getvalue()


class SpeechLikeProvider:
    """Answers with a tone as long as the text, with a little silence on both sides, like a real voice."""

    name = "speechlike"
    max_chars = 220
    audio_ext = "wav"
    calibratable = True
    spoken_spelling = False

    def __init__(self, seconds_per_char=0.06, edge=0.1):
        self.seconds_per_char = seconds_per_char
        self.edge = edge

    def cache_voice_id(self, voice):
        return f"{voice}@test-c28"

    def synthesize(self, text, voice, rate):
        return wav_bytes(np.concatenate([quiet(self.edge), speech(len(text) * self.seconds_per_char / rate), quiet(self.edge)]))


TEXT = (
    "Sabah erken saatlerdi ve herkes uyuyordu. Güneş yavaşça yükseldi. Kuşlar neşeyle ötmeye başladı. "
    "Ayşe pencereye gitti. Bahçeye baktı.\n\n"
    "Öğleye doğru yemek hazırladı. Önce soğanları doğradı. Sonra sofrayı kurdu. Ekmeği dilimledi. Sessizce bekledi."
)
SENTENCE_GAP, PARAGRAPH_GAP = 0.7, 1.2


def person_reading(seconds_per_char: float) -> np.ndarray:
    """The text read by a 'person' who pauses 0.7 s after a sentence and 1.2 s after a paragraph."""
    paragraphs = prepare_paragraphs(TEXT, replace(Settings(), pause_sentence=0.5), 220, [], None)
    parts = [quiet(0.4)]
    for p, paragraph in enumerate(paragraphs):
        for i, piece in enumerate(paragraph):
            parts.append(speech(len(piece) * seconds_per_char))
            if i < len(paragraph) - 1:
                parts.append(quiet(SENTENCE_GAP))
        if p < len(paragraphs) - 1:
            parts.append(quiet(PARAGRAPH_GAP))
    parts.append(quiet(0.4))
    return np.concatenate(parts)


# --- measuring ---------------------------------------------------------------------------------------------------
def test_analyze_finds_speech_and_pauses():
    x = np.concatenate([quiet(0.5), speech(1.0), quiet(0.6), speech(1.0), quiet(0.3), speech(1.0), quiet(0.5)])
    a = cal.analyze(x)
    assert a.start == pytest.approx(0.5, abs=0.06) and a.end == pytest.approx(4.4, abs=0.06)
    assert [round(g, 1) for g in a.gaps] == [0.6, 0.3]
    assert a.pause_time == pytest.approx(0.9, abs=0.1)
    assert a.speech_time == pytest.approx(3.0, abs=0.15)


def test_a_short_gap_is_not_a_pause_and_background_noise_is_not_speech():
    rng = np.random.default_rng(1)

    def noise(seconds):  # about 46 dB below the speech
        return rng.normal(0, 0.0015, int(seconds * SR)).astype(np.float32)

    x = np.concatenate([noise(0.5), speech(1.0), noise(0.08), speech(1.0), noise(0.8), speech(1.0), noise(0.5)])
    a = cal.analyze(x)
    assert a.pause_time == pytest.approx(0.8, abs=0.1)  # the 0.08 s gap is part of speech, not a pause


def test_gap_at_tolerates_a_boundary_just_before_the_gap():
    a = cal.Analysis(start=0.0, end=5.0, silences=[(1.0, 1.5), (3.0, 3.2)])
    assert a.gap_at(1.2) == pytest.approx(0.5)
    assert a.gap_at(0.97) == pytest.approx(0.5)  # inside the tolerance
    assert a.gap_at(2.0) == 0.0


def test_too_little_audio_is_an_error():
    with pytest.raises(AudiobookError):
        cal.analyze(quiet(0.01))


def test_wav_roundtrip_and_wrong_sample_rate():
    x = speech(0.3)
    assert np.allclose(cal.wav_to_float(wav_bytes(x)), x, atol=1e-3)
    with pytest.raises(AudiobookError, match="Unexpected audio"):
        cal.wav_to_float(wav_bytes(x, rate=16000))
    with pytest.raises(AudiobookError):
        cal.wav_to_float(b"not a wav")


# --- inputs ------------------------------------------------------------------------------------------------------
def test_sample_text_from_the_handout_and_from_plain_text(tmp_path):
    md = tmp_path / "voice-sample.md"
    md.write_text("# Title\nIntro.\n## Text\nBirinci paragraf.\nİkinci paragraf.\n## How to record\n- keep quiet\n", encoding="utf-8")
    assert cal.sample_text(md) == "Birinci paragraf.\n\nİkinci paragraf."
    tr = tmp_path / "tr.md"
    tr.write_text("# Başlık\n## Okunacak metin\nMerhaba dünya.\n", encoding="utf-8")
    assert cal.sample_text(tr) == "Merhaba dünya."
    plain = tmp_path / "plain.txt"
    plain.write_text("Bir.\nİki.\n", encoding="utf-8")
    assert cal.sample_text(plain) == "Bir.\n\nİki."
    with pytest.raises(ConfigError, match="not found"):
        cal.sample_text(tmp_path / "missing.md")


def test_find_recording_prefers_the_original_over_the_prepared_clip(tmp_path):
    assert cal.find_recording("mom", tmp_path) is None
    (tmp_path / "mom.wav").write_bytes(wav_bytes(speech(5.0)))  # a prepared clip: short
    assert cal.find_recording("mom", tmp_path) is None
    (tmp_path / "mom.m4a").write_bytes(b"x")
    assert cal.find_recording("mom", tmp_path).name == "mom.m4a"
    (tmp_path / "dad.wav").write_bytes(wav_bytes(np.concatenate([speech(20.0), speech(20.0)])))  # a long wav is an original
    assert cal.find_recording("dad", tmp_path).name == "dad.wav"


# --- from measurements to settings -------------------------------------------------------------------------------
def test_calibrate_end_to_end_with_a_voice_that_is_faster_and_pauses_less_than_the_person():
    provider = SpeechLikeProvider(seconds_per_char=0.06, edge=0.1)
    original = person_reading(seconds_per_char=0.075)  # the person speaks 25 percent slower
    result = cal.calibrate(provider, Settings(voice="mom", provider="speechlike"), original, TEXT, takes=2)
    assert 0.78 <= result.rate <= 0.92
    assert 0.35 <= result.pause_sentence <= 0.6  # 0.7 s minus the 0.2 s the voice leaves by itself
    assert 0.8 <= result.pause_paragraph <= 1.15  # 1.2 s minus the same
    assert result.takes == 2 and not result.notes
    assert result.profile("mom@x") == {
        "calibrated": True, "recording": "mom@x", "rate": result.rate,
        "pause_sentence": result.pause_sentence, "pause_paragraph": result.pause_paragraph,
    }
    assert "Suggested: rate" in cal.report(result)


def test_a_voice_that_already_pauses_more_than_the_person_gets_no_extra_pause():
    provider = SpeechLikeProvider(seconds_per_char=0.075, edge=0.6)  # 1.2 s of its own silence between pieces
    result = cal.calibrate(provider, Settings(voice="mom", provider="speechlike"), person_reading(0.075), TEXT, takes=1)
    assert result.pause_sentence == 0.0
    assert any("already pauses longer" in n for n in result.notes)


def test_a_recording_of_another_text_is_refused():
    original = np.concatenate([speech(0.4), quiet(0.5), speech(0.4)])  # far too little speech for this text
    with pytest.raises(AudiobookError, match="not plausible"):
        cal.calibrate(SpeechLikeProvider(), Settings(voice="mom", provider="speechlike"), original, TEXT, takes=1)


def test_the_rate_is_limited():
    provider = SpeechLikeProvider(seconds_per_char=0.2)  # a very slow voice against a normal person
    result = cal.calibrate(provider, Settings(voice="mom", provider="speechlike"), person_reading(0.05), TEXT, takes=1)
    assert result.rate in (cal.MIN_RATE, cal.MAX_RATE)
    assert any("limited" in n for n in result.notes)


# --- config.yaml -------------------------------------------------------------------------------------------------
CONFIG = """# my settings
provider: xtts
voice: mom   # the recording
rate: 1.0
pause_sentence: 0.5

# ------ words
pronunciations:
  # Beethoven: Betoven
"""


def profile(recording, rate, sentence, paragraph):
    return {"calibrated": True, "recording": recording, "rate": rate, "pause_sentence": sentence, "pause_paragraph": paragraph}


def test_saving_a_voice_keeps_the_comments_and_applies_only_to_that_voice(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    save_voice_profile(config, "mom", profile("mom@a", 0.9, 0.3, 0.6))
    text = config.read_text(encoding="utf-8")
    assert text.startswith("# my settings") and "voice: mom   # the recording" in text and "# Beethoven: Betoven" in text
    assert text.count("voices:") == 1 and "Calibrated voices" in text
    s = load_settings(config)
    assert (s.rate, s.pause_sentence, s.pause_paragraph, s.calibrated) == (0.9, 0.3, 0.6, True)
    assert load_settings(config, {"voice": "dad"}).rate == 1.0  # another voice has no entry: the top-level values
    assert load_settings(config, {"voice": "dad"}).calibrated is False
    assert load_settings(config, {"rate": 1.1}).rate == 1.1  # the command line wins
    assert voice_profile(config, "mom")["recording"] == "mom@a" and voice_profile(config, "dad") == {}


def test_saving_again_replaces_the_entry_and_adds_voices_without_duplicating_the_section(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    save_voice_profile(config, "mom", profile("mom@a", 0.9, 0.3, 0.6))
    save_voice_profile(config, "dad", profile("dad@b", 1.05, 0.0, 0.2))
    save_voice_profile(config, "mom", profile("mom@c", 0.85, 0.35, 0.7))
    text = config.read_text(encoding="utf-8")
    assert text.count("voices:") == 1 and text.count("Calibrated voices") == 1 and text.count("dad:") == 1
    assert voice_profile(config, "mom")["rate"] == 0.85 and voice_profile(config, "dad")["rate"] == 1.05
    assert load_settings(config, {"voice": "dad"}).rate == 1.05


def test_text_after_the_voices_section_survives_a_rewrite(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    save_voice_profile(config, "mom", profile("mom@a", 0.9, 0.3, 0.6))
    config.write_text(config.read_text(encoding="utf-8") + "\nintro: false\n", encoding="utf-8")
    save_voice_profile(config, "dad", profile("dad@b", 1.0, 0.1, 0.3))
    assert load_settings(config).intro is False
    assert voice_profile(config, "mom") and voice_profile(config, "dad")


def test_an_entry_without_the_calibrated_flag_is_ignored_and_bad_values_are_named(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG + "voices:\n  mom:\n    rate: 0.5\n", encoding="utf-8")
    assert load_settings(config).rate == 1.0
    config.write_text(CONFIG + "voices:\n  mom:\n    calibrated: true\n    rate: fast\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="voices.mom.rate"):
        load_settings(config)


def test_a_toml_config_cannot_hold_calibrations(tmp_path):
    config = tmp_path / "config.toml"
    config.write_text('voice = "mom"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="config.yaml"):
        save_voice_profile(config, "mom", {})


# --- build: calibrate once per recording --------------------------------------------------------------------------
@pytest.fixture
def calibration_setup(tmp_path, monkeypatch):
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    recording = tmp_path / "mom.wav"
    recording.write_bytes(wav_bytes(person_reading(0.075)))
    text = tmp_path / "voice-sample.md"
    text.write_text("## Text\n" + TEXT.replace("\n\n", "\n") + "\n## How to record\n", encoding="utf-8")
    monkeypatch.setattr(cal, "find_recording", lambda voice, folder: recording)
    monkeypatch.setattr(cal, "default_text_path", lambda: text)
    return config, recording, text


def test_build_calibrates_once_and_writes_the_result(calibration_setup):
    config, recording, text = calibration_setup
    settings = load_settings(config)
    assert settings.calibrated is False
    calibrated = cli._calibrate_if_needed(SpeechLikeProvider(), settings, config, {})
    assert calibrated.calibrated is True and calibrated.rate != 1.0
    assert voice_profile(config, "mom")["recording"] == "mom@test-c28"

    class Fails(SpeechLikeProvider):
        def synthesize(self, *args):
            raise AssertionError("the voice must not be asked again")

    again = cli._calibrate_if_needed(Fails(), load_settings(config), config, {})  # nothing is measured the second time
    assert again == load_settings(config)


def test_a_new_recording_under_the_same_name_is_calibrated_again(calibration_setup):
    config, recording, text = calibration_setup
    cli._calibrate_if_needed(SpeechLikeProvider(), load_settings(config), config, {})

    class NewRecording(SpeechLikeProvider):
        def cache_voice_id(self, voice):
            return f"{voice}@other-c28"

    cli._calibrate_if_needed(NewRecording(), load_settings(config), config, {})
    assert voice_profile(config, "mom")["recording"] == "mom@other-c28"


def test_without_the_original_recording_the_build_carries_on(calibration_setup, monkeypatch):
    config, recording, text = calibration_setup
    monkeypatch.setattr(cal, "find_recording", lambda voice, folder: None)
    settings = load_settings(config)
    assert cli._calibrate_if_needed(SpeechLikeProvider(), settings, config, {}) == settings
    assert voice_profile(config, "mom") == {}
