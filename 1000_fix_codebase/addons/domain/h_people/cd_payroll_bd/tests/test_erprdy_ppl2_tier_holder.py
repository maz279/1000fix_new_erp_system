# ruff: noqa: F811 - the shared pytest fixtures are imported by name and taken as arguments
# ERP readiness round 2 (1 Dec 2026), N1: a DOFA tier holder decides a routed
# people approval.
#
# Once a ladder is ruled for a people model, the engine routes an amount above
# the role approver's limit to the tier's holder (a director, the CFO). That
# holder holds no payroll or HR group, so the inbox decision died with an
# AccessError reading the record. The decision now applies under the engine's
# authority (sudo of the apply step, bound to the deciding task); the
# requester, the creator, the preparer and the subject are still refused.
from datetime import date

import pytest
from odoo import Command
from odoo.addons.cd_payroll_bd.tests.test_a09_m56_r2 import (  # noqa: F401
    calculated,
    decide,
    routed_to,
    task_of,
    w,
)
from odoo.exceptions import AccessError, UserError

pytestmark = [pytest.mark.financial]

TIER_4 = "cd_entity_config.group_dofa_tier_4"
PAYROLL_GROUPS = (
    "cd_payroll_bd.group_payroll_officer",
    "cd_payroll_bd.group_payroll_manager",
    "cd_payroll_bd.group_payroll_release",
)


def _user(w, login, *groups):
    ids = [w.env.ref("base.group_user").id] + [w.env.ref(g).id for g in groups]
    return (
        w.env["res.users"]
        .sudo()
        .with_context(no_reset_password=True)
        .create(
            {
                "name": login,
                "login": "%s-%d@ppl2.test" % (login, w.co.id),
                "company_id": w.co.id,
                "company_ids": [Command.set([w.co.id])],
                "group_ids": [Command.set(ids)],
            }
        )
    )


def _rule_ladder(w, model):
    """A ruled ladder: up to 10 needs nobody above the role, beyond it tier 4."""
    ladder = (
        w.env["fix.dofa.ladder"]
        .sudo()
        .create(
            {
                "name": "PPL2 %s ladder (test bands)" % model,
                "target_model": model,
                "basis": "ruling",
                "company_id": w.co.id,
                "threshold_ids": [
                    Command.create({"upper_bound": 10.0, "tier": "tier_0"}),
                    Command.create({"upper_bound": 1e12, "tier": "tier_4"}),
                ],
            }
        )
    )
    ladder.action_put_in_force(reference="TEST-RULING-PPL2")
    return ladder


def _offcycle(w, employee, amount=600000.0):
    oc = w.as_(w.officer)["fix.payroll.offcycle"].create(
        {
            "employee_id": employee.id,
            "payment_type": "arrear",
            "amount": amount,
            "reason": "PPL2 arrear",
            "payment_date": date(2026, 12, 1),
        }
    )
    oc.action_request_approval()
    oc.invalidate_recordset()
    return w.env["fix.payroll.offcycle"].browse(oc.id)


def _forge_task(rec, user):
    """A task that reached a conflicted user anyway (the belt-and-braces case
    the decision-time checks exist for)."""
    req = rec.sudo().approval_request_id
    req._open_tasks([(user, None)])


def test_a_tier_holder_with_no_payroll_group_decides_a_600k_offcycle_from_the_inbox(w):
    t4 = _user(w, "ppl2t4", TIER_4)
    assert not any(t4.has_group(g) for g in PAYROLL_GROUPS)
    _rule_ladder(w, "fix.payroll.offcycle")
    oc = _offcycle(w, w.karim)
    assert oc.approval_request_id.tier == "tier_4"
    assert t4 in routed_to(w, oc)
    # the holder cannot press approve outside the inbox (nor even read the record)
    with pytest.raises((AccessError, UserError)), w.env.cr.savepoint():
        w.as_(t4)["fix.payroll.offcycle"].browse(oc.id).action_approve()
    decide(w, oc, t4)
    assert (oc.state, oc.approval_state) == ("approved", "approved")
    assert oc.approved_by_id == t4
    assert oc.approval_request_id.state == "approved"
    assert oc.approval_request_id.decided_by_id == t4


def test_a_tier_holder_decides_a_ruled_payroll_release(w):
    t4 = _user(w, "ppl2t4run", TIER_4)
    _rule_ladder(w, "fix.payroll.period")
    p = calculated(w)
    p.action_request_approval()
    p.invalidate_recordset()
    assert p.approval_request_id.tier == "tier_4" and t4 in routed_to(w, p)
    decide(w, p, t4)
    assert p.state == "approved" and p.approved_by_id == t4


def test_the_requester_holding_the_tier_is_never_routed_and_refused_if_a_task_reaches_him(w):
    requester = _user(w, "ppl2t4req", TIER_4, "cd_payroll_bd.group_payroll_officer")
    other = _user(w, "ppl2t4other", TIER_4)
    _rule_ladder(w, "fix.payroll.offcycle")
    oc = w.as_(requester)["fix.payroll.offcycle"].create(
        {"employee_id": w.karim.id, "payment_type": "arrear", "amount": 600000.0}
    )
    oc.action_request_approval()
    oc = w.env["fix.payroll.offcycle"].browse(oc.id)
    routed = routed_to(w, oc)
    assert other in routed and requester not in routed
    _forge_task(oc, requester)
    with pytest.raises(UserError, match="Segregation of duties|requested, prepared"):
        task_of(w, oc, requester).action_approve()
    oc.invalidate_recordset()
    assert oc.state == "draft" and oc.approval_state == "pending"


def test_the_employee_paid_holding_the_tier_is_refused_by_the_decision_time_check(w):
    subject = _user(w, "ppl2t4subject", TIER_4)
    w.karim.sudo().user_id = subject
    other = _user(w, "ppl2t4other2", TIER_4)
    _rule_ladder(w, "fix.payroll.offcycle")
    oc = _offcycle(w, w.karim)
    routed = routed_to(w, oc)
    assert other in routed and subject not in routed
    # the engine's own check knows the requester and creator, not the
    # subject: the people mixin's decision-time check refuses him, under the
    # engine's authority too
    _forge_task(oc, subject)
    with pytest.raises(UserError, match="requested, prepared or are the subject"):
        task_of(w, oc, subject).action_approve()
    oc.invalidate_recordset()
    assert oc.state == "draft" and not oc.approved_by_id
