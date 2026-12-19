from pathlib import Path

import pytest

from ontoslice import Pipeline, load_config

FIXTURES = Path(__file__).parent / "fixtures"
ROOT = Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def private_cache(tmp_path, monkeypatch, request):
    """Keep tests away from the user's cache (the network tests do use it)."""
    if "network" not in request.keywords:
        monkeypatch.setenv("ONTOSLICE_CACHE", str(tmp_path / "cache"))


@pytest.fixture
def config():
    return load_config(FIXTURES / "test.yaml")


@pytest.fixture
def pipeline(config):
    return Pipeline(config)


@pytest.fixture
def note():
    return (ROOT / "examples" / "discharge_note.txt").read_text()
