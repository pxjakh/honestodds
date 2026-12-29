import pytest

from honestodds.walkforward import build_world


@pytest.fixture(scope="session")
def world():
    return build_world()
