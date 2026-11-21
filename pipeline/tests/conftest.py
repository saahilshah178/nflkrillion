import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nflq import core  # noqa: E402


@pytest.fixture(scope="session")
def ctx():
    """Shared read-only database context; tests that need it are skipped when it is absent."""
    if not core.DB_PATH.exists():
        pytest.skip(f"no database at {core.DB_PATH} (set NFL_CACHE_DIR)")
    return core.make_ctx()
