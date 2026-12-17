import os

import pytest

from oca.capserver import CAP_DIR, CapServer


@pytest.fixture(scope="session")
def cap():
    if not (CAP_DIR / "node_modules").exists():
        if os.environ.get("OCA_REQUIRE_CAP"):
            pytest.fail("cap/node_modules missing (OCA_REQUIRE_CAP=1)")
        pytest.skip("CAP service not installed: run `npm ci` in cap/")
    with CapServer() as s:
        yield s
