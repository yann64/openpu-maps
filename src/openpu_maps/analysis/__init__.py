"""Structural analysis of downloaded packs — the first reverse-engineering entry point.

Deliberately format-agnostic: this package only reports structure (entry counts, sizes,
extensions) without assuming anything about TomTom's internal map format. Format-specific
parsers live in openpu_maps.formats, added incrementally as they are identified.
"""
