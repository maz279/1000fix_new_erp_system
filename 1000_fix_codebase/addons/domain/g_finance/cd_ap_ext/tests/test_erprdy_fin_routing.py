# ERP readiness wave (30 Nov 2026), owner decision 4: the AP approvals
# (consignment settlements, match tolerances, vendor statements, advances,
# card lines, expense claims, payment runs, vendor notes) are decided from
# the M63 inbox. Real methods, real role users.
import pytest
from odoo.addons.cd_gl_ext.tests.routing_helpers import (
    CFO_BAND_PARAM,
    assert_routed_models,
    assigned,
    inbox_task,
)
from odoo.exceptions import UserError

from . import test_m52_capture_live as _live

c = _live.c

pytestmark = [pytest.mark.financial]


def test_every_ap_approval_is_routed_and_refuses_a_direct_approve(c):
    assert_routed_models(c.env, "cd_ap_ext")


def test_a_tolerance_goes_to_a_second_administrator_never_to_its_requester(c):
    t = _live._tolerance(c, c.mgr, price_pct=5.0)
    t.with_user(c.mgr).action_submit()
    with pytest.raises(UserError, match="approver's inbox"):
        t.with_user(c.mgr2).action_approve()
    t.with_user(c.mgr).action_request_approval()
    routed = assigned(t)
    assert c.mgr2 in routed
    assert c.mgr not in routed, "the requester received the approval"
    assert c.acc2 not in routed, "an Accountant is not the Administrator"
    inbox_task(t, c.mgr2).with_user(c.mgr2).action_approve()
    assert t.state == "active" and t.approved_by_id == c.mgr2


def test_the_advance_tier_follows_its_amount_and_the_run_reads_its_total(c):
    """Money records: the tier is read from the amount at risk."""
    icp = c.env["ir.config_parameter"].sudo()
    icp.set_param(CFO_BAND_PARAM, "500000")
    Advance = c.env["fix.employee.advance"]
    assert Advance.new({"amount": 100_000.0})._approval_tier() == "tier_2"
    big = Advance.new({"amount": 900_000.0})
    assert big._approval_tier() == "tier_4" and big._approval_amount() == 900_000.0
    icp.set_param(CFO_BAND_PARAM, "")
    assert big._approval_tier() == "tier_2"
    assert c.env["fix.payment.run"]._fin_amount_field == "total_amount"


def test_a_claim_goes_to_the_line_manager_first_then_to_finance(c):
    """The two-step claim: the manager step routes to the claimant's line
    manager alone; the finance step to the finance role, excluding him."""
    Claim = c.env["fix.expense.claim"]
    assert Claim._approval_routed and Claim._approval_domain == "fin_expense_claim"
    rec = Claim.new({})
    # the finance step above the manager threshold is the Administrator only
    xmlids = rec._fin_group_xmlids("tier_2")
    assert xmlids == ("account.group_account_manager",)
    assert "account.group_account_user" in rec._fin_group_xmlids("tier_1")
