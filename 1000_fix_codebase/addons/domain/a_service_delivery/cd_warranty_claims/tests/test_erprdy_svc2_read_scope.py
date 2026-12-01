"""ERP readiness round 2 (1 Dec 2026), N1 - owner decision 2 on warranty claims.

A user holding only base.group_user read every OEM warranty claim, its brand
decision, evidence, remittances and write-offs, and every protection policy
and claim. They are now read by the warranty roles (claims clerk / decision
officer, the M17 Warranty Officer), finance (read) for the money, and the
service workspaces for the claim and cover of the order they work. The
warranty roles read the M01 order a claim is raised on. ``odoo_env`` rolls
back.
"""

import pytest
from odoo.exceptions import AccessError

CLAIM_REGISTERS = (
    "fix.warranty.claim",
    "fix.warranty.claim.decision",
    "fix.warranty.evidence",
    "fix.warranty.transfer",
    "fix.warranty.recall",
    "fix.claim.appeal",
    "fix.warranty.void",
    "fix.protection.policy",
    "fix.protection.inspection",
    "fix.protection.reserve",
    "fix.protection.claim",
    "fix.warranty.claim.info.request",
    "fix.brand.remittance",
    "fix.brand.remittance.line",
    "fix.brand.reconciliation",
    "fix.claim.writeoff",
    "fix.defective.return",
    "fix.warranty.fraud.review",
    "fix.warranty.claim.submission",
)
MONEY = (
    "fix.warranty.claim",
    "fix.warranty.claim.decision",
    "fix.brand.remittance",
    "fix.brand.remittance.line",
    "fix.brand.reconciliation",
    "fix.claim.writeoff",
    "fix.protection.policy",
    "fix.protection.reserve",
    "fix.protection.claim",
)
WARRANTY_OFFICER = "cd_device_registry.group_warranty_officer"
FINANCE = "account.group_account_invoice"


@pytest.mark.parametrize("model", CLAIM_REGISTERS)
def test_a_plain_employee_is_refused_every_claim_register(wc, model):
    Model = wc.env[model].with_user(wc.plain)
    for operation in ("read", "write", "create"):
        with pytest.raises(AccessError):
            Model.check_access(operation)
    # the warranty roles read them all
    for user in (wc.clerk, wc.officer, wc.user("svc2_wty_officer", WARRANTY_OFFICER)):
        wc.env[model].with_user(user).check_access("read")


def test_a_plain_employee_cannot_read_a_claim(wc):
    claim = wc.claim()
    with pytest.raises(AccessError):
        claim.with_user(wc.plain).read(["claim_no", "claim_amount", "brand_id"])
    with pytest.raises(AccessError):
        wc.env["fix.warranty.claim"].with_user(wc.plain).search([("id", "=", claim.id)])
    # the clerk who works it reads it, and the order it is raised on
    assert claim.with_user(wc.clerk).read(["claim_no"])
    assert claim.service_order_id.with_user(wc.clerk).read(["name"])


@pytest.mark.parametrize("model", MONEY)
def test_finance_reads_the_claim_money_but_does_not_work_it(wc, model):
    finance = wc.user("svc2_finance", FINANCE)
    wc.env[model].with_user(finance).check_access("read")
    with pytest.raises(AccessError):
        wc.env[model].with_user(finance).check_access("create")


@pytest.mark.parametrize(
    "group", ["cd_rbac_ext.group_ws_front_desk", "cd_rbac_ext.group_ws_service_orders"]
)
def test_the_service_desk_reads_the_claim_and_cover_of_its_order(wc, group):
    claim = wc.claim()
    user = wc.user("svc2_desk", group)
    assert claim.with_user(user).read(["state"])
    wc.env["fix.protection.policy"].with_user(user).check_access("read")
    with pytest.raises(AccessError):
        claim.with_user(user).check_access("write")
    with pytest.raises(AccessError):
        wc.env["fix.claim.writeoff"].with_user(user).check_access("read")
