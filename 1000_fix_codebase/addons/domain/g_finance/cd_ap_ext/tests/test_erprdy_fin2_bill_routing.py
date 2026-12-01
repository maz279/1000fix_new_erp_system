# ERP readiness round 2 (1 Dec 2026), N4 (P2, owner decision 4): a vendor
# bill's approval goes through the approval engine.
#
# fix.vendor.invoice.action_approve read the AP matrix directly: an
# Accounting Administrator pressed Approve and the bill posted with no
# request and no inbox task (seen by both the finance and the supply-chain
# round-2 journeys). Each matrix level is now a routed request
# (fix.vendor.invoice.approval); the approver decides it from the inbox, and
# that decision runs the bill's own approve with all of its checks.
# ruff: noqa: F811  (fixtures are imported and used as parameters)
import types

import pytest
from odoo.addons.cd_ap_ext.tests.bill_routing_helpers import (
    bill_approve,
    bill_assigned,
    bill_level,
    bill_task,
    request_bill,
)
from odoo.addons.cd_ap_ext.tests.test_a08_m52_controls import (
    bill,
    c,  # noqa: F401 - the shared fixture
    refused,
)
from odoo.exceptions import UserError

pytestmark = [pytest.mark.financial]


def test_n4_direct_approve_is_refused_even_for_an_administrator(c):
    b = bill(c, 10000.0)
    b.with_user(c.acc1).action_submit_approval()
    for user in (c.acc2, c.mgr):
        err = refused(c.env, lambda u=user: b.with_user(u).action_approve())
        assert err and "approver's inbox" in str(err), err
    assert b.approval_state == "to_approve" and not b.move_id


def test_n4_level_request_routed_and_decided_from_the_inbox(c):
    b = bill(c, 10000.0)  # created by acc1
    b.with_user(c.acc1).action_submit_approval()
    b.with_user(c.acc1).action_request_approval(justification="month-end spares")
    level = bill_level(b)
    assert level.level == 1 and level.approval_state == "pending"
    assert b.routed_approval_state == "pending"
    routed = bill_assigned(b)
    assert c.acc2 in routed and c.mgr in routed
    assert c.acc1 not in routed, "the creator / submitter was routed their own bill"
    assert c.plain not in routed and c.bill not in routed
    # a second request while one is pending is refused
    assert refused(c.env, lambda: b.with_user(c.acc1).action_request_approval())
    bill_task(b, c.acc2).with_user(c.acc2).action_approve()
    b.invalidate_recordset()
    assert b.approval_state == "approved" and b.move_id.state == "posted"
    assert level.state == "approved" and level.approval_state == "approved"
    log = b.approval_log_ids.filtered(lambda r: r.action == "approve")
    assert log.user_id == c.acc2


def test_n4_two_levels_each_from_its_own_inbox(c):
    b = bill(c, 600000.0)
    b.with_user(c.acc1).action_submit_approval()
    bill_approve(b, c.acc2)
    assert b.approval_levels_required == 2 and b.approval_state == "to_approve"
    # the second level is requested at once, for the same requester
    second = bill_level(b)
    assert second.level == 2 and second.approval_state == "pending"
    assert second.approval_request_id.requested_by_id == c.acc1
    routed = bill_assigned(b)
    assert c.mgr in routed
    assert c.acc2 not in routed and c.acc3 not in routed, "level 2 needs the manager group"
    assert refused(c.env, lambda: bill_approve(b, c.acc3))
    bill_approve(b, c.mgr)
    assert b.approval_state == "approved" and b.move_id.state == "posted"


def test_n4_segregation_of_duties_kept(c):
    """The creator (when a colleague submits) is never routed the bill, and a
    forged task context does not let them decide."""
    b = bill(c, 10000.0, by=c.acc1)
    b.with_user(c.acc2).action_submit_approval()
    level = request_bill(b, c.acc2)
    assert c.acc1 not in bill_assigned(b) and c.acc2 not in bill_assigned(b)
    task = level.approval_request_id.task_ids[:1]
    with pytest.raises(UserError, match="Segregation"):
        level.with_user(c.acc1).with_context(fix_approval_task=task)._fin_check_routed_decision()
    bill_approve(b, c.acc3)
    assert b.approval_state == "approved"


def test_n4_recall_and_reject_from_the_inbox(c):
    b = bill(c, 10000.0)
    b.with_user(c.acc1).action_submit_approval()
    b.with_user(c.acc1).action_request_approval()
    level = bill_level(b)
    # only the requester recalls
    assert refused(c.env, lambda: b.with_user(c.acc2).action_recall_approval())
    b.with_user(c.acc1).action_recall_approval()
    assert level.state == "void" and level.approval_state == "none"
    assert b.routed_approval_state == "none" and b.approval_state == "to_approve"
    # requested again and rejected from the inbox: the bill is rejected
    b.with_user(c.acc1).action_request_approval()
    task = bill_task(b, c.acc2)
    task.with_user(c.acc2).action_reject(comment="wrong vendor")
    b.invalidate_recordset()
    assert b.approval_state == "rejected" and not b.move_id
    assert not bill_level(b)


def test_n4_rejecting_the_bill_withdraws_its_pending_request(c):
    b = bill(c, 10000.0)
    b.with_user(c.acc1).action_submit_approval()
    b.with_user(c.acc1).action_request_approval()
    level = bill_level(b)
    b.with_user(c.acc2).action_reject()
    assert level.state == "void" and level.approval_state == "none"
    assert level.approval_request_id.state != "pending"


def test_n4_bill_screen_offers_request_and_recall(c):
    """The P03 AP approval screen requests and recalls; Approve is gone."""
    import odoo.addons.cd_p03_portal.controllers.p03_generic_api as g

    b = bill(c, 10000.0)
    b.with_user(c.acc1).action_submit_approval()
    ctl = g.P03GenericApiController()
    fn = getattr(g.P03GenericApiController.model_action, "original_endpoint", None) or (
        g.P03GenericApiController.model_action
    )
    old = getattr(g, "request", None)
    try:
        g.request = types.SimpleNamespace(env=c.env(user=c.mgr.id))
        res = fn(ctl, model="fix.vendor.invoice", ids=b.ids, method="action_approve", kwargs={})
        assert not res.get("success"), "the screen still approves a bill directly"
        g.request = types.SimpleNamespace(env=c.env(user=c.acc1.id))
        res = fn(
            ctl,
            model="fix.vendor.invoice",
            ids=b.ids,
            method="action_request_approval",
            kwargs={"justification": "screen"},
        )
        assert res.get("success"), res
        assert bill_level(b).approval_state == "pending"
        res = fn(
            ctl, model="fix.vendor.invoice", ids=b.ids, method="action_recall_approval", kwargs={}
        )
        assert res.get("success"), res
    finally:
        g.request = old
    assert b.routed_approval_state == "none"
