from __future__ import annotations

import random
import time
from collections.abc import Callable

from ..errors import ConfigError, TTSTemporaryError
from .base import TTSProvider, Voice

__all__ = ["TTSProvider", "Voice", "create_provider", "synthesize_with_retry", "PROVIDERS"]


def _azure() -> TTSProvider:
    from .azure import AzureProvider

    return AzureProvider()


def _xtts() -> TTSProvider:
    from .xtts import XttsProvider

    return XttsProvider()


def _fake() -> TTSProvider:
    from .fake import FakeProvider

    return FakeProvider()


# Register new providers here.
PROVIDERS: dict[str, Callable[[], TTSProvider]] = {"azure": _azure, "xtts": _xtts, "fake": _fake}


def create_provider(name: str) -> TTSProvider:
    try:
        factory = PROVIDERS[name]
    except KeyError:
        raise ConfigError(f"Unknown TTS provider '{name}'. Available: {', '.join(sorted(PROVIDERS))}.") from None
    return factory()


def synthesize_with_retry(
    provider: TTSProvider,
    text: str,
    voice: str,
    rate: float,
    attempts: int = 5,
    sleep: Callable[[float], None] = time.sleep,
) -> bytes:
    """Call provider.synthesize, retrying temporary failures with exponential backoff and jitter."""
    delay = 2.0
    for attempt in range(1, attempts + 1):
        try:
            return provider.synthesize(text, voice, rate)
        except TTSTemporaryError as exc:
            if attempt == attempts:
                raise TTSTemporaryError(f"{exc} Gave up after {attempts} attempts.") from exc
            wait = exc.retry_after if exc.retry_after else delay + random.uniform(0, 1)
            sleep(min(wait, 120))
            delay *= 2
    raise AssertionError("unreachable")
