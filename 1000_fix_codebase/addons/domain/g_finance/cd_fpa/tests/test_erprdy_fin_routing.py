# ERP readiness wave (30 Nov 2026), owner decision 4: a planned activity rate
# is approved from the M63 inbox, never by pressing Approve on the record.
import pytest
from odoo.addons.cd_gl_ext.tests.routing_helpers import (
    assert_routed_models,
    assigned,
    inbox_task,
)
from odoo.exceptions import UserError

from . import test_m54_capture_live as _live

c = _live.c

pytestmark = [pytest.mark.financial]


def test_every_fpa_approval_is_routed_and_refuses_a_direct_approve(c):
    assert_routed_models(c.env, "cd_fpa")


def test_a_rate_goes_to_another_administrator_never_to_its_preparer(c):
    rate = _live._rate(c, c.mgr)
    rate.with_user(c.mgr).action_submit()
    with pytest.raises(UserError, match="approver's inbox"):
        rate.with_user(c.mgr2).action_approve()
    rate.with_user(c.mgr).action_request_approval()
    routed = assigned(rate)
    assert c.mgr2 in routed
    assert c.mgr not in routed and c.acct not in routed
    inbox_task(rate, c.mgr2).with_user(c.mgr2).action_approve()
    assert rate.state == "approved" and rate.approved_by == c.mgr2
    assert rate.approval_state == "approved"


def test_a_draft_rate_cannot_be_sent_for_approval(c):
    rate = _live._rate(c, c.mgr)
    with pytest.raises(UserError, match="Nothing to approve"):
        rate.with_user(c.mgr).action_request_approval()
