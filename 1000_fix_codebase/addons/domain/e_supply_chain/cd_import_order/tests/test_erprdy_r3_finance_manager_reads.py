# ERP readiness round-3 journeys (2 Dec 2026), RH-2 (P2 regression, finance).
#
# The finance managers and the CFO hold account.group_account_manager
# ("Administrator"), which here does not imply "Show Full Accounting
# Features" (account.group_account_user). Once base.group_user lost its read
# on the import registers (aca3e40bc), the M51 SD & AT Liability pack failed
# for them ("You are not allowed to access 'Bill of Entry'"), and the same
# root left them without the LC settlements, the AR impairment lines, the
# loyalty wallets and the other registers the accountant reads. The
# Administrator and the read-only auditor now read what the accountant reads.
# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
import pytest
from odoo.addons.cd_import_order.tests.test_a06_m44_controls import (  # noqa: F401
    _user,
    assess_and_pay,
    boe,
    c,
    stage_shipped,
)
from odoo.addons.cd_p03_portal.controllers.a08.m51 import sd_at_liability

FINANCE_READS = (
    "fix.import.boe",
    "fix.import.boe.line",
    "fix.import.lc",
    "fix.import.lc.payment",
    "fix.import.landed",
    "fix.ap.lc.settlement",
    "fix.ar.impairment.line",
    "fix.loyalty.wallet",
)


@pytest.mark.parametrize(
    "group", ["account.group_account_manager", "account.group_account_readonly"]
)
def test_finance_manager_runs_the_sd_at_liability_pack(c, group):
    stage_shipped(c)
    bill = assess_and_pay(c, boe(c))
    user = _user(c.env, "r3.fin.%s.%s" % (group.split(".")[1], c.tag), c.ou, group)
    assert not user.has_group("account.group_account_user")
    env = c.env(user=user.id)
    for model in FINANCE_READS:
        env[model].check_access("read")
    pack = sd_at_liability(env)
    assert bill.boe_no in [row["boe"] for row in pack["rows"]]
