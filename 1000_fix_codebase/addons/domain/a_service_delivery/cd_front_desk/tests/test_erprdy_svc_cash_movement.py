# ERP readiness fix wave (30 Nov 2026), stream svc - owner decision 4.
#
# fix.cash.movement.action_approve (a petty expense above the limit, a staff
# advance) was decided by pressing Approve on the record. It is now a routed
# M63 request: the maker never decides it, the Branch Managers decide it from
# the inbox, and when the business rules a DOFA ladder for cash-outs the tier
# follows the amount. `odoo_env` (via m04) rolls everything back.
import pytest
from odoo.exceptions import UserError

from . import test_a02_p0_m04 as p0

m04 = p0.m04

TIER3 = "cd_entity_config.group_dofa_tier_3"


def _advance(m, amount=300.0):
    shift = m.shift(as_user=m.manager_cashier, operator=m.manager_cashier_emp)
    return (
        m.env["fix.cash.movement"]
        .with_user(m.manager_cashier)
        .create(
            {
                "shift_id": shift.id,
                "movement_type": "staff_advance",
                "amount": amount,
                "reason": "Rider fuel",
                "employee_id": m.cashier2_emp.id,
            }
        )
    )


def test_a_cash_out_is_approved_from_the_branch_managers_inbox_only(m04):
    mv = _advance(m04)
    with pytest.raises(UserError, match="approver's inbox"), m04.env.cr.savepoint():
        mv.with_user(m04.manager).action_approve()
    mv.with_user(m04.manager_cashier).action_request_approval(justification="fuel")
    req = mv.approval_request_id
    assert req.amount == 300.0 and not req.tier
    assigned = req.task_ids.mapped("assigned_user_id")
    assert m04.manager in assigned and m04.manager_cashier not in assigned
    req.task_ids.filtered(lambda t: t.assigned_user_id == m04.manager).with_user(
        m04.manager
    ).action_approve(comment="ok")
    assert mv.state == "approved" and mv.approved_by_id == m04.manager


def test_a_changed_amount_voids_the_pending_request(m04):
    mv = _advance(m04)
    mv.with_user(m04.manager_cashier).action_request_approval()
    mv.with_user(m04.manager_cashier).write({"amount": 450.0})
    assert mv.approval_state == "none"


def test_a_ruled_ladder_tiers_the_cash_out_by_its_amount(m04):
    env = m04.env
    ladder = env["fix.dofa.ladder"].create(
        {
            "name": "SVC cash-out ladder (test)",
            "target_model": "fix.cash.movement",
            "basis": "ruling",
            "threshold_ids": [
                (0, 0, {"upper_bound": 1000.0, "tier": "tier_2"}),
                (0, 0, {"upper_bound": 999999999.0, "tier": "tier_3"}),
            ],
        }
    )
    ladder._guarded().write({"in_force": True})
    director = (
        m04.env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "SVC Director",
                "login": "svc.director@svc.test",
                "group_ids": [(6, 0, [env.ref("base.group_user").id, env.ref(TIER3).id])],
            }
        )
    )
    mv = _advance(m04, amount=5000.0)
    assert mv._approval_tier() == "tier_3"
    mv.with_user(m04.manager_cashier).action_request_approval(justification="large advance")
    req = mv.approval_request_id
    assert req.tier == "tier_3"
    assert m04.manager not in req.task_ids.mapped("assigned_user_id")
    req.task_ids.filtered(lambda t: t.assigned_user_id == director).with_user(
        director
    ).action_approve(comment="ok")
    assert mv.state == "approved"
