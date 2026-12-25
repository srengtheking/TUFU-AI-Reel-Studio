"""Provider adapters (script, TTS, visuals, transcription). All optional providers fail with ProviderError."""


class ProviderError(RuntimeError):
    """A provider is unavailable or returned unusable output. Message is shown to the user."""


class NoRoom(RuntimeError):
    """The PC stayed short of memory for a whole wait. Not a ProviderError: a job must stop here with its finished parts,
    and not count line after line as failed after ten more minutes each."""
