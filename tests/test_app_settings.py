import json

from settings import app_settings
from settings.app_settings import AppSettings


def test_text_output_mode_defaults_to_typing():
    assert AppSettings().text_output_mode == "typing"


def test_llm_runtime_defaults_to_ollama():
    settings = AppSettings()

    assert settings.llm_runtime == "ollama"
    assert settings.mlx_model_size == "1.5b"


def test_text_output_mode_persists(monkeypatch, tmp_path):
    settings_file = tmp_path / "settings.json"
    monkeypatch.setattr(app_settings, "SETTINGS_FILE", settings_file)

    settings = AppSettings(text_output_mode="paste")
    settings.save()

    assert json.loads(settings_file.read_text())["text_output_mode"] == "paste"
    assert AppSettings.load().text_output_mode == "paste"
