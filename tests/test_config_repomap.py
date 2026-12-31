from pathlib import Path

from ratchet.config import load_model_config
from ratchet.repomap import est_tokens, repo_map, symbols

FIXTURE = Path(__file__).parent / "fixtures" / "sample_repo"
TOML = '''default = "a"
[models.a]
model = "anthropic/x"
[models.l]
model = "ollama_chat/y"
api_base = "http://localhost:11434"
'''


def test_config_profiles_and_overrides(tmp_path):
    p = tmp_path / "ratchet.toml"
    p.write_text(TOML)
    assert load_model_config(p, env={}).model == "anthropic/x"
    c = load_model_config(p, env={"RATCHET_MODEL": "l"})
    assert (c.model, c.api_base) == ("ollama_chat/y", "http://localhost:11434")
    assert load_model_config(p, env={"RATCHET_MODEL": "gpt-4o"}).model == "gpt-4o"  # raw litellm string
    assert load_model_config(p, env={"RATCHET_MODEL": "l", "RATCHET_API_BASE": "http://h/v1"}).api_base == "http://h/v1"


def test_bundled_defaults_have_local_default_and_groq_profile(tmp_path):
    c = load_model_config(tmp_path / "missing.toml", env={})
    assert c.model.startswith("ollama_chat/")
    assert load_model_config(tmp_path / "missing.toml", env={"RATCHET_MODEL": "groq"}).model.startswith("groq/")


def test_repomap_extracts_symbols_and_respects_budget():
    assert "def bulk_discount(subtotal: float, qty: int) -> float:" in [s for _, s in symbols(FIXTURE / "shop.py")]
    full = repo_map(FIXTURE, 5000)
    assert "class Stock:" in full and "def remove" in full
    small = repo_map(FIXTURE, 60)
    assert est_tokens(small) <= 80 and "more files not shown" in small


def test_repomap_survives_unreadable_files_and_skips_environments(tmp_path):
    (tmp_path / "ok.py").write_text("def fine():\n    pass\n")
    (tmp_path / "latin.py").write_bytes(b"x = '\xe9'\n")
    (tmp_path / "gone.py").symlink_to(tmp_path / "nowhere.py")
    (tmp_path / "venv").mkdir()
    (tmp_path / "venv" / "dep.py").write_text("def dep():\n    pass\n")
    out = repo_map(tmp_path)
    assert "fine" in out and "dep" not in out
