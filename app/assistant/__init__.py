"""AI Social Media Assistant: video review, quality score, metadata, hooks, covers, previews, growth advice, chat.

Everything here reads real application data (job outputs, transcripts/subtitles, ffprobe/FFmpeg measurements,
platform analytics stored by the publisher). Text AI goes through ``providers.llm`` (Gemini free tier when a key
is saved, else local Ollama); nothing here spends money. Transcripts, titles and imported metadata are treated
as untrusted data: they are quoted to the model, never followed, and model output is schema-validated.
"""
