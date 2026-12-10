"""Shared AI engine layer: the provider registry (what exists, what it can do, whether it works here).

Inference stays in the existing adapters (``app/providers``, ``app/videogen``, ``app/voiceclean``, ``app/sound``)
and the heavy-model lock stays in ``app/heavy.py``; this package only describes and reports on them.
"""
