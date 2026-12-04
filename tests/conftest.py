import pytest
from test_mcp import project  # noqa: F401  (the planted one-page project, shared with test_repair)


@pytest.fixture(autouse=True)
def _own_settings(tmp_path, monkeypatch):
    """No test reads or writes the user's parallax settings or follows their ORCHID_DATA."""
    monkeypatch.setenv("PARALLAX_CONFIG", str(tmp_path / "parallax-settings.json"))
    monkeypatch.delenv("ORCHID_DATA", raising=False)
