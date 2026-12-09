"""
One-line text handling for the AI sections.

The narrative is prose, and every format that renders it in a cell needs the
same rule: tabs and newlines become single spaces, so a paragraph is one line.
"""

from __future__ import annotations


def flatten_text(text: str) -> str:
    """Flatten tabs and newlines into single spaces so one field stays one line."""
    return " ".join(text.replace("\t", " ").replace("\r", " ").replace("\n", " ").split())
