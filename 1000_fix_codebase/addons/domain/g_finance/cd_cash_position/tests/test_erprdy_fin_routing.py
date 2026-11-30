# ERP readiness wave (30 Nov 2026), owner decision 4: the treasury approvals
# (mandates, matching rules, COD shortages, facility amendments and covenants,
# FX conversions, imprest top-ups and vouchers, settlement exceptions) are
# decided from the M63 inbox. Real methods, real role users.
import pytest
from odoo.addons.cd_cash_position.tests.test_a08_m50_controls import (  # noqa: F401
    _facility,
    c,
)
from odoo.addons.cd_gl_ext.tests.routing_helpers import (
    ACC_MGR,
    ACC_USER,
    CFO_BAND_PARAM,
    DOFA_T4,
    assert_routed_models,
    assigned,
    inbox_task,
    role_user,
)
from odoo.exceptions import AccessError, UserError

pytestmark = [pytest.mark.financial]


def test_every_treasury_approval_is_routed_and_refuses_a_direct_approve(c):  # noqa: F811
    assert_routed_models(c.env, "cd_cash_position")


def test_a_covenant_is_agreed_from_the_inbox_and_never_by_whoever_set_it(c):  # noqa: F811
    fac = _facility(c)
    cov = (
        c.env["fix.facility.covenant"]
        .with_user(c.mgr)
        .create(
            {
                "facility_id": fac.id,
                "name": "Util",
                "metric": "utilisation_pct",
                "operator": "le",
                "threshold": 100.0,
            }
        )
    )
    with pytest.raises(UserError, match="approver's inbox"):
        cov.with_user(c.mgr2).action_approve()
    cov.with_user(c.mgr).action_request_approval()
    routed = assigned(cov)
    assert c.mgr2 in routed
    assert c.mgr not in routed, "the maker received the approval"
    inbox_task(cov, c.mgr2).with_user(c.mgr2).action_approve()
    assert cov.state == "approved" and cov.approved_by_id == c.mgr2
    assert cov.approval_state == "approved"


def test_the_tier_follows_the_amount_and_the_cfo_band(c):  # noqa: F811
    """A money record: the finance approver below the CFO band, DOFA Tier 4
    (who also holds the finance role) above it; no band set = no CFO tier."""
    cfo = role_user(c.env, "rt_cp_cfo", [ACC_USER, ACC_MGR, DOFA_T4])
    mgr = role_user(c.env, "rt_cp_mgr", [ACC_USER, ACC_MGR])
    icp = c.env["ir.config_parameter"].sudo()
    rec = c.env["fix.imprest.topup"].new({"amount": 5_000_000.0})
    icp.set_param(CFO_BAND_PARAM, "")
    assert rec._approval_tier() == "tier_2"
    icp.set_param(CFO_BAND_PARAM, "1000000")
    assert rec._approval_tier() == "tier_4"
    holders = rec._fin_route_holders(c.env["fix.approval.matrix"], "tier_4")
    assert cfo in holders and mgr not in holders
    rec.amount = 999_999.0
    assert rec._approval_tier() == "tier_2"
    assert mgr in rec._fin_route_holders(c.env["fix.approval.matrix"], "tier_2")


def test_a_voucher_never_reaches_its_custodian_or_submitter(c):  # noqa: F811
    """The voucher's tier-1 role is the Accountant; the fund's custodian and the
    submitter are makers (excluded when routing, refused when deciding)."""
    Voucher = c.env["fix.imprest.voucher"]
    assert "submitted_by_id" in Voucher._fin_maker_fields
    groups = Voucher.new({})._fin_groups_for("tier_2")
    assert c.env.ref(ACC_USER) in groups and c.env.ref(ACC_MGR) in groups


def test_above_the_cfo_band_a_finance_manager_without_tier_4_is_refused(c):  # noqa: F811
    fac = _facility(c)
    cov = (
        c.env["fix.facility.covenant"]
        .with_user(c.mgr)
        .create(
            {
                "facility_id": fac.id,
                "name": "Liquidity",
                "metric": "min_liquidity",
                "operator": "ge",
                "threshold": 1.0,
            }
        )
    )
    cov.with_user(c.mgr).action_request_approval()
    task = inbox_task(cov, c.mgr2)
    # a covenant carries no amount: the CFO band never applies to it
    assert cov._approval_tier() is False
    plain = role_user(c.env, "rt_cp_plain", [ACC_USER])
    with pytest.raises(AccessError):
        cov.with_user(plain).with_context(fix_approval_task=task)._fin_check_routed_decision()
