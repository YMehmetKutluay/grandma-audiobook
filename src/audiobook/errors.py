"""Error types. Every AudiobookError message is shown to the user as-is."""


class AudiobookError(Exception):
    """Base class for expected, user-facing errors."""


class UnsupportedFormatError(AudiobookError):
    pass


class ProtectedBookError(AudiobookError):
    pass


class ScannedPdfError(AudiobookError):
    pass


class BookReadError(AudiobookError):
    pass


class ConfigError(AudiobookError):
    pass


class TTSError(AudiobookError):
    """Non-retryable synthesis failure."""


class TTSTemporaryError(TTSError):
    """Retryable synthesis failure (rate limit, server error, timeout)."""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class AudioError(AudiobookError):
    pass


class SelectionError(AudiobookError):
    pass


class BuildError(AudiobookError):
    """A build stopped part-way. Finished work is kept; run the same command again to continue."""
