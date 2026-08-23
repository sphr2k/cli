from __future__ import annotations

from sphr2k_cli.fuzzy_selector.textual.bindings import (
    install_priority_binding,
    textual_key_name,
)


def test_textual_key_name_passes_alnum_and_sequences_through() -> None:
    assert textual_key_name("a") == "a"
    assert textual_key_name("5") == "5"
    assert textual_key_name("ctrl+f") == "ctrl+f"
    assert textual_key_name("escape") == "escape"


def test_textual_key_name_translates_symbol_keys() -> None:
    assert textual_key_name("-") == "minus"
    assert textual_key_name("/") == "slash"
    assert textual_key_name("@") == "at"
    assert textual_key_name("_") == "underscore"
    assert textual_key_name("+") == "plus"
    assert textual_key_name("\\") == "backslash"


def test_install_priority_binding_uses_priority_flag() -> None:
    # The compatibility adapter MUST install the binding with priority=True so
    # configured selector keys win over focused-widget / default bindings. This
    # locks the private-API workaround: if the installed binding ever loses its
    # priority flag (e.g. after a Textual upgrade changes the API), this fails.
    calls: list[tuple[str, str, bool]] = []

    class _FakeBindings:
        def bind(
            self,
            key: str,
            action: str,
            description: str = "",
            *,
            priority: bool = False,
        ) -> None:
            calls.append((key, action, priority))

    class _FakeApp:
        _bindings = _FakeBindings()

    install_priority_binding(_FakeApp(), "tab", "toggle_mark", "Mark row")
    assert calls == [("tab", "toggle_mark", True)]
