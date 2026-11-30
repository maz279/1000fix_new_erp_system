# ERP readiness wave (30 Nov 2026), owner decision 4: the IFRS 15 principal /
# agent position (D-03) is approved from the M63 inbox.
import pytest
from odoo.addons.cd_gl_ext.tests.routing_helpers import (
    assert_routed_models,
    assigned,
    inbox_task,
)
from odoo.exceptions import UserError

from . import test_m53_capture_live as _live

c = _live.c

pytestmark = [pytest.mark.financial]


def test_every_settlement_approval_is_routed_and_refuses_a_direct_approve(c):
    assert_routed_models(c.env, "cd_settlement_ext")


def test_a_position_goes_to_another_administrator_never_to_its_requester(c):
    p = _live._position(c, c.mgr)
    p.with_user(c.mgr).action_submit()
    with pytest.raises(UserError, match="approver's inbox"):
        p.with_user(c.mgr2).action_approve()
    p.with_user(c.mgr).action_request_approval()
    routed = assigned(p)
    assert c.mgr2 in routed
    assert c.mgr not in routed and c.acct not in routed
    inbox_task(p, c.mgr2).with_user(c.mgr2).action_approve()
    assert p.state == "active" and p.approved_by_id == c.mgr2


def test_a_rejected_position_voids_its_pending_request(c):
    """The request follows the record: once the record leaves the awaiting
    state through its own action, the pending request is voided."""
    p = _live._position(c, c.acct)
    p.with_user(c.acct).action_submit()
    p.with_user(c.acct).action_request_approval()
    req = p.approval_request_id
    assert req.state == "pending"
    p.sudo()._guarded().write({"state": "draft"})
    assert p.approval_state == "none" and req.state == "voided"
