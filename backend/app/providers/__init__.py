"""Provider adapters (script, TTS, visuals, transcription). All optional providers fail with ProviderError."""


class ProviderError(RuntimeError):
    """A provider is unavailable or returned unusable output. Message is shown to the user."""
