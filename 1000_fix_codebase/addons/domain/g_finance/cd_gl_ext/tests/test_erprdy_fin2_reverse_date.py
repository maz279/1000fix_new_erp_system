# ERP readiness round-2 finance journey (1 Dec 2026), P3: the P03 Reverse
# action always dated the reversal today. A wrong entry of an open period is
# now reversed on its own date (Reverse on Original Date); an entry of a
# closed period is reversed today, as before.
# ruff: noqa: F811  (fixtures are imported and used as parameters)
import types
from datetime import timedelta

import pytest
from odoo.addons.cd_gl_ext.tests.test_a08_m19_controls import (  # noqa: F401 (fixture)
    approve_as,
    c,
    draft_je,
)
from odoo.exceptions import UserError

pytestmark = [pytest.mark.financial]


def _approved_je(c, day):
    move, _log = draft_je(c, c.acct, 1000.0, d=day)
    approval = c.env["fix.journal.approval"].search([("move_id", "=", move.id)])
    approve_as(c, approval, c.mgr)
    assert move.state == "posted" and move.date == day
    return move


def _reversal_of(c, move):
    return c.env["account.move"].search([("reversed_entry_id", "=", move.id)])


def _workspace(c, user, move, method, reason):
    import odoo.addons.cd_p03_portal.controllers.p03_generic_api as g

    ctl = g.P03GenericApiController()
    fn = getattr(g.P03GenericApiController.model_action, "original_endpoint", None) or (
        g.P03GenericApiController.model_action
    )
    old = getattr(g, "request", None)
    try:
        g.request = types.SimpleNamespace(env=c.env(user=user.id))
        return fn(ctl, model="account.move", ids=move.ids, method=method, kwargs={"reason": reason})
    finally:
        g.request = old


def test_reverse_on_original_date_while_its_period_is_open(c):
    day = c.today.replace(day=1) - timedelta(days=5)  # last month, still open
    original = _approved_je(c, day)
    res = _workspace(c, c.acct, original, "action_fix_reverse_manual_original", "wrong account")
    assert res.get("success"), res
    reversal = _reversal_of(c, original)
    assert reversal.date == day, "the reversal was not dated on the original's date"
    approval = c.env["fix.journal.approval"].search([("move_id", "=", reversal.id)])
    assert reversal.state == "draft" and approval.approval_state == "pending"
    approve_as(c, approval, c.mgr2)
    assert reversal.state == "posted" and reversal.date == day


def test_reverse_default_stays_today(c):
    day = c.today.replace(day=1) - timedelta(days=5)
    original = _approved_je(c, day)
    res = _workspace(c, c.acct, original, "action_fix_reverse_manual", "wrong account")
    assert res.get("success"), res
    assert _reversal_of(c, original).date == c.today


def test_reverse_on_original_date_refused_in_a_closed_period(c):
    day = c.today.replace(day=1) - timedelta(days=5)
    original = _approved_je(c, day)
    c.co.sudo().write({"fiscalyear_lock_date": c.today.replace(day=1) - timedelta(days=1)})
    with pytest.raises(UserError, match="closed: reverse it on today's date"):
        original.with_user(c.acct).action_fix_reverse_manual_original(reason="late")
    assert not _reversal_of(c, original)
    # today's reversal still works
    original.with_user(c.acct).action_fix_reverse_manual(reason="late")
    assert _reversal_of(c, original).date == c.today


def test_reverse_on_original_date_needs_a_reason_and_the_role(c):
    original = _approved_je(c, c.today)
    res = _workspace(c, c.plain, original, "action_fix_reverse_manual_original", "x")
    assert not res.get("success"), "a basic employee reversed a journal"
    res = _workspace(c, c.acct, original, "action_fix_reverse_manual_original", "")
    assert not res.get("success"), "a reversal with no reason"
