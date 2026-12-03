# ERP readiness round 4 (3 Dec 2026), approver edit rights.
#
# Round 3 gave the DOFA tier groups WRITE on the service-area approvable
# models (cash movement, cash shift, walk-in, counter sale, service order,
# estimate, SO approval / part exemption, claims, workshop job / part line /
# waiver) only so the routed tier holder could apply the decision from the
# M63 inbox. Every tier holder could then edit those records directly. The
# decision now applies under the engine's authority, and only for the routed
# tier holder of the record's pending request (fix.approvable.mixin
# _approval_engine_env); the tier groups keep read only.
#
# A real tier holder (a director holding only Tier 3) decides a cash-out
# from the inbox and it applies; the same director cannot write the record
# through the ORM or the P03 workspace save; the maker is still excluded.
# ruff: noqa: F811  (the P0 suite's fixtures are imported and used as parameters)
import pytest
from odoo.addons.cd_front_desk.tests.test_a02_p0_m04 import (  # noqa: F401
    call,
    m04,
)
from odoo.addons.cd_workflow_engine.models.fix_approval_engine import TASK_KEY
from odoo.exceptions import AccessError, UserError

from .test_erprdy_svc_cash_movement import _advance

TIER3 = "cd_entity_config.group_dofa_tier_3"


def _ladder_and_director(m, login="r4.director@svc.test", ladder=True):
    env = m.env
    if ladder:
        _ladder(env)
    return _director(env, login)


def _director(env, login):
    groups = [env.ref("base.group_user").id, env.ref(TIER3).id]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create({"name": "R4 Director %s" % login, "login": login, "group_ids": [(6, 0, groups)]})
    )


def _ladder(env):
    ladder = env["fix.dofa.ladder"].create(
        {
            "name": "R4 cash-out ladder (test)",
            "target_model": "fix.cash.movement",
            "basis": "ruling",
            "threshold_ids": [
                (0, 0, {"upper_bound": 1000.0, "tier": "tier_2"}),
                (0, 0, {"upper_bound": 999999999.0, "tier": "tier_3"}),
            ],
        }
    )
    ladder._guarded().write({"in_force": True})
    return ladder


def _routed(m, director, amount=5000.0):
    mv = _advance(m, amount=amount)
    mv.with_user(m.manager_cashier).action_request_approval(justification="large advance")
    req = mv.approval_request_id
    assert req.tier == "tier_3"
    task = req.task_ids.filtered(lambda t: t.assigned_user_id == director)
    assert task, req.task_ids.mapped("assigned_user_id.name")
    return mv, req, task


def test_r4_the_routed_tier_holder_decides_from_the_inbox_and_it_applies(m04):
    director = _ladder_and_director(m04)
    mv, req, task = _routed(m04, director)
    task.with_user(director).action_approve(comment="approved within tier 3")
    assert req.state == "approved"
    assert mv.state == "approved" and mv.approved_by_id == director


def test_r4_the_tier_holder_rejects_from_the_inbox(m04):
    director = _ladder_and_director(m04)
    mv, req, task = _routed(m04, director)
    task.with_user(director).action_reject(comment="no budget this month")
    assert req.state == "rejected" and mv.approval_state == "rejected"
    assert mv.state != "approved"


def test_r4_the_tier_holder_cannot_edit_the_record_directly(m04, call):
    director = _ladder_and_director(m04)
    mv, _req, task = _routed(m04, director)
    # reading it in the inbox is fine
    assert mv.with_user(director).read(["reason"])[0]["reason"] == "Rider fuel"
    with pytest.raises(AccessError), m04.env.cr.savepoint():
        mv.with_user(director).write({"reason": "edited by the director"})
    res = call(
        m04.env(user=director.id),
        "model_write",
        model="fix.cash.movement",
        record_id=mv.id,
        values={"reason": "edited by the director"},
    )
    assert "error" in res, res
    mv.invalidate_recordset()
    assert mv.reason == "Rider fuel"
    # nor does holding the deciding task in context open a direct write: the
    # engine applies only the decision, never a field edit
    with pytest.raises(AccessError), m04.env.cr.savepoint():
        mv.with_user(director).with_context(**{TASK_KEY: task}).write({"reason": "x"})


def test_r4_the_maker_is_still_excluded_even_holding_the_tier(m04):
    # the cashier who raised the advance also holds Tier 3: never routed to
    # him, and the director's task in his hands opens nothing
    m04.manager_cashier.sudo().write({"group_ids": [(4, m04.env.ref(TIER3).id)]})
    director = _ladder_and_director(m04)
    mv, req, task = _routed(m04, director)
    assert m04.manager_cashier not in req.task_ids.mapped("assigned_user_id")
    with pytest.raises(UserError), m04.env.cr.savepoint():
        task.with_user(m04.manager_cashier).action_approve(comment="self")
    forged = mv.with_user(m04.manager_cashier).with_context(**{TASK_KEY: task.sudo()})
    assert not forged._approval_engine_env().env.su
    assert mv.state != "approved"


def test_r4_a_tier_holder_off_the_request_gets_no_engine_rights(m04):
    director = _ladder_and_director(m04)
    other = _ladder_and_director(m04, login="r4.other.director@svc.test", ladder=False)
    mv, req, task = _routed(m04, director)
    # another Tier 3 holder carrying someone else's task is not elevated
    stranger = mv.with_user(other).with_context(**{TASK_KEY: task.sudo()})
    if other not in req.task_ids.mapped("assigned_user_id"):
        assert not stranger._approval_engine_env().env.su
    # the routed director is, while the request is pending
    mine = mv.with_user(director).with_context(**{TASK_KEY: task.sudo()})
    engine = mine._approval_engine_env()
    assert engine.env.su and engine.env.user == director
