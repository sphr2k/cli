import pytest
import sphr2k_cli.deps as deps


def test_require_commands_missing(monkeypatch):
    monkeypatch.setattr(deps.shutil, "which", lambda n: None if n == "kubectl" else "/bin/" + n)
    with pytest.raises(SystemExit):
        deps.require_commands("kubectl", "jq")


def test_require_commands_ok(monkeypatch):
    monkeypatch.setattr(deps.shutil, "which", lambda n: "/bin/" + n)
    deps.require_commands("kubectl", "jq")  # should not raise
