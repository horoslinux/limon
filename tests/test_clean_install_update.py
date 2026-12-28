from unittest.mock import Mock

from limon.services import update


def test_clean_install_update_preserves_extras(tmp_path, monkeypatch):
    (tmp_path / ".limon-extras").write_text("claude,openai", encoding="utf-8")
    monkeypatch.setattr(update.sys, "prefix", str(tmp_path))
    monkeypatch.setattr(update, "latest_version", lambda: "9.0.0")
    call = Mock(return_value=0)
    monkeypatch.setattr(update.subprocess, "call", call)
    assert update.run_update(say=lambda _: None) == 0
    args = call.call_args.args[0]
    assert args[:5] == [update.sys.executable, "-m", "pip", "install", "--upgrade"]
    assert args[5] == "limon[claude,openai] @ git+https://github.com/horoslinux/limon.git@v9.0.0"


def test_clean_install_rejects_invalid_extras(tmp_path, monkeypatch):
    (tmp_path / ".limon-extras").write_text("invalid", encoding="utf-8")
    monkeypatch.setattr(update.sys, "prefix", str(tmp_path))
    monkeypatch.setattr(update, "latest_version", lambda: "9.0.0")
    call = Mock()
    monkeypatch.setattr(update.subprocess, "call", call)
    assert update.run_update(say=lambda _: None) == 1
    call.assert_not_called()


def test_update_without_release_does_not_install(monkeypatch):
    monkeypatch.setattr(update, "latest_version", lambda: None)
    call = Mock()
    monkeypatch.setattr(update.subprocess, "call", call)
    assert update.run_update(say=lambda _: None) == 1
    call.assert_not_called()


def test_check_only_does_not_install(monkeypatch):
    monkeypatch.setattr(update, "latest_version", lambda: "9.0.0")
    call = Mock()
    monkeypatch.setattr(update.subprocess, "call", call)
    assert update.run_update(check_only=True, say=lambda _: None) == 0
    call.assert_not_called()
