# The candidate's government identifiers live in the Bangladesh-resident store
# (M58-F4), reached only through libs/py/fix_residency. The store is a separate
# service a test run does not start, so every test here
# stands the repo's in-memory double in (cd_hr_core/tests/residency_memory).
# A test that inspects the store calls install() itself and gets its own.
import pytest
from odoo.addons.cd_hr_core.tests.residency_memory import install


@pytest.fixture(autouse=True)
def _residency_double(monkeypatch):
    return install(monkeypatch)
