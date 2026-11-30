# ERP readiness wave (30 Nov 2026), owner decision 4: capital budgets and
# projects, depreciation changes and verification variances are approved from
# the M63 inbox. Real methods, real role users.
import pytest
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

from . import test_a08_m49_controls as _base

c = _base.c

pytestmark = [pytest.mark.financial]


def test_every_asset_approval_is_routed_and_refuses_a_direct_approve(c):
    assert_routed_models(c.env, "cd_fixed_asset_ext")


def test_a_capital_budget_goes_to_another_manager_and_its_tier_follows_the_amount(c):
    icp = c.env["ir.config_parameter"].sudo()
    icp.set_param(CFO_BAND_PARAM, "5000000")
    small = _base.budget(c, amount=1_000_000.0, by=c.mgr)
    assert small._approval_tier() == "tier_2"
    with pytest.raises(UserError, match="approver's inbox"):
        small.with_user(c.mgr2).action_approve()
    small.with_user(c.mgr).action_request_approval()
    assert small.approval_request_id.tier == "tier_2"
    routed = assigned(small)
    assert c.mgr2 in routed
    assert c.mgr not in routed and c.acc1 not in routed
    inbox_task(small, c.mgr2).with_user(c.mgr2).action_approve()
    assert small.state == "approved" and small.approved_by_id == c.mgr2
    big = _base.budget(c, amount=9_000_000.0, by=c.mgr)
    assert big._approval_tier() == "tier_4"
    # above the CFO band only a DOFA Tier 4 holder with the finance role is
    # asked, and a manager without Tier 4 is refused even holding a task
    cfo = role_user(
        c.env, "rt_fa_cfo", [ACC_USER, ACC_MGR, DOFA_T4], ou=big.operating_unit_id or None
    )
    # in the budget's company (the suite runs its own)
    cfo.sudo().write({"company_ids": [(4, big.company_id.id)], "company_id": big.company_id.id})
    big.with_user(c.mgr).action_request_approval()
    assert big.approval_request_id.tier == "tier_4"
    routed = assigned(big)
    assert cfo in routed and c.mgr2 not in routed
    task = inbox_task(big, cfo)
    with pytest.raises(AccessError, match="CFO"):
        big.with_user(c.mgr2).with_context(fix_approval_task=task)._fin_check_routed_decision()
    task.with_user(cfo).action_approve()
    assert big.state == "approved" and big.approved_by_id == cfo
