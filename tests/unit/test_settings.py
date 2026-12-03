import pytest
from pydantic import ValidationError

from app.settings import EnvSettings, REPO_ROOT, load_config


def test_example_config_loads_with_safe_defaults(tmp_path):
    cfg = load_config(EnvSettings(config_file=REPO_ROOT / "config" / "config.example.yaml", _env_file=None))
    assert cfg.app.bind_host == "127.0.0.1"
    assert cfg.ai.mode == "manual"
    assert cfg.bullets_per_article == 2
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
    bad.write_text("processing:\n  summary_bullets_per_articel: 5\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_config(EnvSettings(config_file=bad, _env_file=None))


def test_env_overrides_paths_and_mode(tmp_path):
    env = EnvSettings(config_file="config/config.example.yaml", data_dir=tmp_path, ai_mode="openai", _env_file=None)
    cfg = load_config(env)
    assert cfg.data_dir == tmp_path
    assert cfg.ai.mode == "openai"


def test_secrets_are_not_repr_exposed():
    env = EnvSettings(openai_api_key="sk-secret-value", _env_file=None)
    assert "sk-secret-value" not in repr(env)


def test_config_written_for_the_local_ai_version_still_loads(tmp_path):
    """One config.yaml is shared across versions; ai.mode: local + a local: section must not break startup."""
    cfg_file = tmp_path / "c.yaml"
    cfg_file.write_text("ai:\n  mode: local\n  local:\n    model: qwen3:8b\n    auto_after_collection: true\n",
                        encoding="utf-8")
    cfg = load_config(EnvSettings(config_file=cfg_file, _env_file=None))
    assert cfg.ai.mode == "local" and cfg.ai.local.model == "qwen3:8b"  # typed section on this branch
