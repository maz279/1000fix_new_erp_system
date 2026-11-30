# ERP readiness wave (30 Nov 2026), fin stream D1 (P0): the reversal of a
# manual journal entry.
#
# The audit (s2_je) reversed an approved manual journal three times with no
# approval: Odoo's reversal wizard as an accountant, the wizard as a manager,
# and _reverse_moves(cancel=True), all posted at once, because an exact mirror
# counted as "not manual". Now a reversal of a manual journal is drafted and
# routed to the same DOFA-tier approval (preparer excluded), queued in the
# posting log, posted only by the approver, and an entry is reversed once.
# ruff: noqa: F811  (fixtures are imported and used as parameters)
import types

import pytest
from odoo.addons.cd_gl_ext.tests.test_a08_m19_controls import (  # noqa: F401 (fixture)
    _user,
    approve_as,
    c,
    draft_je,
    task_for,
)
from odoo.exceptions import AccessError, UserError

pytestmark = [pytest.mark.financial]


def _approved_je(c, amount=1000.0):
    """A manual journal drafted by the accountant and approved by a manager."""
    move, _log = draft_je(c, c.acct, amount)
    approval = c.env["fix.journal.approval"].search([("move_id", "=", move.id)])
    approve_as(c, approval, c.mgr)
    assert move.state == "posted"
    return move


def _approval_of(c, move):
    return c.env["fix.journal.approval"].search([("move_id", "=", move.id)])


def _wizard_reverse(c, user, move):
    W = (
        c.env["account.move.reversal"]
        .with_user(user)
        .with_context(active_model="account.move", active_ids=move.ids)
    )
    wiz = W.create(
        {
            "move_ids": [(6, 0, move.ids)],
            "date": c.today,
            "reason": "D1 test",
            "journal_id": move.journal_id.id,
        }
    )
    wiz.refund_moves()
    return c.env["account.move"].search([("reversed_entry_id", "=", move.id)])


def test_d1_wizard_reversal_is_drafted_and_routed_not_posted(c):
    original = _approved_je(c, 1000.0)
    reversal = _wizard_reverse(c, c.acct, original)
    assert len(reversal) == 1
    assert reversal.state == "draft", "the wizard posted the reversal without approval"
    approval = _approval_of(c, reversal)
    assert approval.state == "pending" and approval.approval_state == "pending"
    assert approval.dofa_tier_required == "tier_2"
    assigned = approval.approval_request_id.task_ids.mapped("assigned_user_id")
    assert c.acct not in assigned and assigned & (c.mgr | c.mgr2)
    log = c.env["fix.journal.posting.log"].sudo().search([("move_id", "=", reversal.id)])
    assert log.state == "requested" and log.source == "manual"
    # the preparer cannot post it around the approval
    with pytest.raises(UserError, match="maker-checker"):
        reversal.with_user(c.acct).action_post()
    approve_as(c, approval, c.mgr2)
    assert reversal.state == "posted" and approval.state == "posted"
    assert log.state == "posted" and log.posted_by == c.mgr2
    net = sum((original.line_ids | reversal.line_ids).mapped("balance"))
    assert round(net, 2) == 0.0


def test_d1_reverse_moves_cancel_by_manager_is_routed_maker_excluded(c):
    original = _approved_je(c, 1000.0)
    reversal = original.with_user(c.mgr)._reverse_moves(
        [{"date": c.today, "ref": "D1 manager reversal"}], cancel=True
    )
    assert reversal.state == "draft"
    approval = _approval_of(c, reversal)
    assert approval.approval_state == "pending"
    assert not task_for(c, approval, c.mgr), "the manager who reversed it decides it"
    approve_as(c, approval, c.mgr2)
    assert reversal.state == "posted"


def test_d1_second_reversal_is_refused_even_for_superuser(c):
    original = _approved_je(c, 1000.0)
    first = _wizard_reverse(c, c.acct, original)
    assert first.state == "draft"
    # pending reversal: a second one is refused on every path
    with pytest.raises(UserError, match="already reversed"), c.env.cr.savepoint():
        _wizard_reverse(c, c.acct2, original)
    with pytest.raises(UserError, match="already reversed"), c.env.cr.savepoint():
        original.with_user(c.mgr)._reverse_moves([{"date": c.today}], cancel=True)
    with pytest.raises(UserError, match="already reversed"), c.env.cr.savepoint():
        original.sudo()._reverse_moves([{"date": c.today}], cancel=True)
    approve_as(c, _approval_of(c, first), c.mgr2)
    assert first.state == "posted"
    with pytest.raises(UserError, match="already reversed"), c.env.cr.savepoint():
        original.sudo()._reverse_moves([{"date": c.today}], cancel=True)
    live = c.env["account.move"].search(
        [("reversed_entry_id", "=", original.id), ("state", "!=", "cancel")]
    )
    assert live == first


def test_d1_reversal_tier_follows_the_amount(c):
    original, _log = draft_je(c, c.acct, 750000.0)
    approve_as(c, _approval_of(c, original), c.cfo)
    assert original.state == "posted"
    reversal = _wizard_reverse(c, c.acct, original)
    approval = _approval_of(c, reversal)
    assert approval.dofa_tier_required == "tier_4"
    assert not task_for(c, approval, c.mgr), "a Tier 2 manager got a Tier 4 reversal"
    assert task_for(c, approval, c.cfo)


def test_d1_workspace_reverse_action(c):
    import odoo.addons.cd_p03_portal.controllers.p03_generic_api as g

    original = _approved_je(c, 1000.0)
    ctl = g.P03GenericApiController()
    fn = getattr(g.P03GenericApiController.model_action, "original_endpoint", None) or (
        g.P03GenericApiController.model_action
    )
    old = getattr(g, "request", None)
    try:
        g.request = types.SimpleNamespace(env=c.env(user=c.plain.id))
        res = fn(
            ctl,
            model="account.move",
            ids=original.ids,
            method="action_fix_reverse_manual",
            kwargs={"reason": "x"},
        )
        assert not res.get("success"), "a basic employee reversed a journal"
        g.request = types.SimpleNamespace(env=c.env(user=c.acct.id))
        res = fn(
            ctl,
            model="account.move",
            ids=original.ids,
            method="action_fix_reverse_manual",
            kwargs={"reason": ""},
        )
        assert not res.get("success"), "a reversal with no reason"
        res = fn(
            ctl,
            model="account.move",
            ids=original.ids,
            method="action_fix_reverse_manual",
            kwargs={"reason": "wrong cost centre"},
        )
        assert res.get("success"), res
    finally:
        g.request = old
    reversal = c.env["account.move"].search([("reversed_entry_id", "=", original.id)])
    assert reversal.state == "draft" and _approval_of(c, reversal).approval_state == "pending"
    assert "wrong cost centre" in (_approval_of(c, reversal).reason or "")


def test_d1_api_refuses_non_accountant_and_non_manual(c):
    from odoo.addons.cd_gl_ext.models.fix_gl_ext import post_with_dimensions, reverse_journal_entry
    from odoo.addons.cd_gl_ext.tests.test_a08_m19_controls import _line_dims, _vals

    original = _approved_je(c, 1000.0)
    with pytest.raises((UserError, AccessError)):
        reverse_journal_entry(c.env(user=c.plain.id), original, reason="no role")
    engine, _d = post_with_dimensions(
        c.env, _vals(c, c.today, 300.0, ref="D1 engine posting"), _line_dims(c), source="api"
    )
    with pytest.raises(UserError, match="not a manual journal"):
        reverse_journal_entry(c.env(user=c.acct.id), engine, reason="engine's own")


def test_d1_engine_reverses_its_own_posting_under_its_token(c):
    """An engine posting (source api) is reversed by its engine with the M19
    token: posted at once, no approval created (cd_fpa allocation pattern)."""
    from odoo.addons.cd_gl_ext.models.fix_gl_ext import m19_context, post_with_dimensions
    from odoo.addons.cd_gl_ext.tests.test_a08_m19_controls import _line_dims, _vals

    engine, _d = post_with_dimensions(
        c.env, _vals(c, c.today, 300.0, ref="D1 engine posting"), _line_dims(c), source="api"
    )
    rev = (
        engine.with_user(c.acct)
        .with_context(**m19_context("api"))
        ._reverse_moves([{"date": c.today}], cancel=True)
    )
    assert rev.state == "posted" and not _approval_of(c, rev)


def test_d1_plain_user_role_cannot_reverse_by_wizard(c):
    original = _approved_je(c, 1000.0)
    plain = _user(c.env, "d1_plain_rev")
    with pytest.raises((AccessError, UserError)):
        _wizard_reverse(c, plain, original)
