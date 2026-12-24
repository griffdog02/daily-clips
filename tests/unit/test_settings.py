import pytest
from pydantic import ValidationError

from app.settings import EnvSettings, REPO_ROOT, load_config


def test_example_config_loads_with_safe_defaults(tmp_path):
    cfg = load_config(EnvSettings(config_file=REPO_ROOT / "config" / "config.example.yaml", _env_file=None))
    assert cfg.app.bind_host == "127.0.0.1"
    assert cfg.database_url.startswith("sqlite:///")


def test_missing_config_falls_back_to_example(tmp_path):
    example = tmp_path / "site.example.yaml"
    example.write_text((REPO_ROOT / "config" / "config.example.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    cfg = load_config(EnvSettings(config_file=tmp_path / "site.yaml", _env_file=None))
    assert cfg.using_example_config and cfg.config_path == example


def test_missing_config_and_example_fails_loudly(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_config(EnvSettings(config_file=tmp_path / "nope.yaml", _env_file=None))


def test_unknown_yaml_key_is_rejected(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("processing:\n  max_articles_per_ru: 5\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_config(EnvSettings(config_file=bad, _env_file=None))


def test_env_overrides_paths(tmp_path):
    env = EnvSettings(config_file="config/config.example.yaml", data_dir=tmp_path, _env_file=None)
    cfg = load_config(env)
    assert cfg.data_dir == tmp_path


def test_old_config_with_ai_and_outputs_still_starts(tmp_path, caplog):
    cfg_file = tmp_path / "c.yaml"
    cfg_file.write_text(
        "processing:\n"
        "  max_articles_per_run: 40\n"
        "  summary_bullets_per_article: 5\n"
        "  max_themes: 5\n"
        "  max_bullets_per_theme: 2\n"
        "ai:\n"
        "  mode: local\n"
        "  local:\n"
        "    model: qwen3:8b\n"
        "outputs:\n"
        "  title: Daily Clips\n"
        "  include_excerpts: true\n",
        encoding="utf-8",
    )
    with caplog.at_level("WARNING"):
        cfg = load_config(EnvSettings(config_file=cfg_file, _env_file=None))
    assert cfg.processing.max_articles_per_run == 40
    assert cfg.app.bind_host == "127.0.0.1"
    assert any("Ignoring retired configuration keys" in rec.message for rec in caplog.records)
