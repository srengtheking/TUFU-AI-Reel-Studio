"""Telegram bot: remote control and publishing approval over the official Telegram Bot API (long polling).

Modules: ``config`` (settings, pairing, who may control the bot), ``client`` (Bot API over HTTPS, token never logged),
``outbox`` (durable, deduplicated message queue), ``cards`` (approval message + buttons, texts in English/Khmer),
``handlers`` (commands, buttons, text edits), ``runner`` (the single polling process: ``python -m app.telegram``).
"""
