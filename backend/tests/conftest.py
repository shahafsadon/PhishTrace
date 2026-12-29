from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def samples() -> Path:
    """Locate the shared synthetic fixtures independently of the working directory."""
    return Path(__file__).resolve().parents[2] / "samples" / "synthetic"
