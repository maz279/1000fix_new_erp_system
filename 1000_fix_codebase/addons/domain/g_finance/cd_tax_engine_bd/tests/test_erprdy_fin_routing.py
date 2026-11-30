# ERP readiness wave (30 Nov 2026), owner decision 4: the CFO's step on a
# statutory master row (activation, sign-off), VAT register corrections, 9.1
# amendments and TDS/VDS corrections are decided from the M63 inbox.
from datetime import timedelta

import pytest
from odoo.addons.cd_gl_ext.tests.routing_helpers import (
    assert_routed_models,
    assigned,
    inbox_task,
)
from odoo.exceptions import UserError

from . import test_a08_m51_controls as _base

c = _base.c

pytestmark = [pytest.mark.tax, pytest.mark.financial]


def test_every_tax_approval_is_routed_and_refuses_a_direct_approve(c):
    assert_routed_models(c.env, "cd_tax_engine_bd")


def _proposal(c):
    return c.as_(c.mgr)["fix.tax.rate"].create(
        {
            "tax_kind": "tds",
            "code": "service_general",
            "name": "routed",
            "section": "ITA 2023 s.90",
            "rate": 12.0,
            "date_from": c.today + timedelta(days=20),
            "company_id": c.co.id,
        }
    )


def test_an_unconfirmed_proposal_cannot_go_to_the_cfo(c):
    new = _proposal(c)
    with pytest.raises(UserError, match="verify-with-adviser"):
        new.with_user(c.mgr).action_request_approval()


def test_the_cfo_activates_a_confirmed_proposal_from_the_inbox(c):
    new = _proposal(c)
    new.with_user(c.mgr).action_record_adviser_verification("ADV-ROUTED")
    with pytest.raises(UserError, match="approver's inbox"):
        new.with_user(c.filer).action_activate()
    new.with_user(c.mgr).action_request_approval()
    routed = assigned(new)
    assert c.filer in routed
    # the proposer / confirmer and an Accountant are never asked
    assert c.mgr not in routed and c.acct not in routed
    inbox_task(new, c.filer).with_user(c.filer).action_approve()
    assert new.state == "active" and new.activated_by_id == c.filer
    assert new.approval_state == "approved"
