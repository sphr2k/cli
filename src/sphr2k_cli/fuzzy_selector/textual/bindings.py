"""Compatibility adapter for Textual priority key bindings.

Why the private API is required
-------------------------------
Textual's public dynamic binding API (``App.bind``) does not expose the
``priority`` flag. Configured selector keys (e.g. ``tab`` to mark a row,
``enter`` to run an action) MUST win over the focused widget's own bindings
(notably ``DataTable``'s built-in ``tab`` handling). Without priority, the
focused widget swallows the key and the selector action never fires.

We therefore call the private ``App._bindings.bind(..., priority=True)`` API.
It is isolated behind :func:`install_priority_binding` so this single
workaround lives in exactly one place. If a future Textual release exposes
priority on the public API, replace the body of that function and keep its
signature; the rest of the framework is unaffected.
"""

from __future__ import annotations

import unicodedata
from typing import Any

from textual.app import App

_TEXTUAL_KEY_REPLACEMENTS = {
    "solidus": "slash",
    "reverse_solidus": "backslash",
    "commercial_at": "at",
    "hyphen_minus": "minus",
    "plus_sign": "plus",
    "low_line": "underscore",
}


def textual_key_name(key: str) -> str:
    """Translate a configured single-character key to Textual's key name.

    Alphanumeric keys and multi-character sequences (e.g. ``ctrl+f``) are
    returned unchanged; other single characters are mapped through
    :func:`unicodedata.name` (e.g. ``"-"`` -> ``"hyphen_minus"``).
    """
    if len(key) != 1 or key.isalnum():
        return key
    try:
        name = unicodedata.name(key).lower().replace("-", "_").replace(" ", "_")
    except ValueError:
        return key
    return _TEXTUAL_KEY_REPLACEMENTS.get(name, name)


def install_priority_binding(app: App[Any], key: str, action: str, description: str) -> None:
    """Bind ``key`` to ``action`` with priority over focused-widget bindings.

    See the module docstring for why the private ``_bindings`` API is used.
    """
    # Private API: Textual's public binding API does not expose `priority`.
    # This is the single sanctioned workaround (see module docstring).
    app._bindings.bind(textual_key_name(key), action, description, priority=True)  # pyright: ignore[reportPrivateUsage]
