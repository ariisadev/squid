"""Keep automated tests isolated from any host provider configuration."""
import pytest


@pytest.fixture(autouse=True)
def isolate_provider(monkeypatch):
    for name in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL", "ANTHROPIC_API_KEY",
                 "ANTHROPIC_MODEL"):
        monkeypatch.delenv(name, raising=False)
