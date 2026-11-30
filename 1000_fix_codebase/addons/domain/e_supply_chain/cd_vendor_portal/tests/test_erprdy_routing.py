# ruff: noqa: F811 - the module-level fixture `c` is imported for pytest and used as a parameter
# ERP readiness wave (30 Nov 2026): the M42 qualification, reinstatement,
# segment review, agreed price and price change are routed M63 requests
# (owner decision 4), and the supplier register is read by the procurement
# roles and Finance, not by every employee (owner decision 2). Every step
# runs as a role user.
from datetime import timedelta

import pytest
from odoo.addons.cd_requisition.tests.scm_routing_helpers import (
    inbox_decide,
    inbox_reject,
    routed_to,
)
from odoo.addons.cd_vendor_portal.tests.test_a06_m42_controls import (  # noqa: F401
    GS,
    GSA,
    _user,
    active_supplier,
    c,
    cleared_screenings,
    docs,
    qual,
    supplier,
)
from odoo.addons.cd_workflow_engine.tests.approval_helpers import assigned
from odoo.exceptions import AccessError, UserError

GB = "cd_requisition.group_fix_procurement_buyer"

REGISTER = (
    "fix.supplier",
    "fix.supplier.document",
    "fix.supplier.qualification",
    "fix.supplier.activation",
    "fix.supplier.requalification",
    "fix.supplier.performance",
    "fix.supplier.car",
    "fix.supplier.review",
    "fix.supplier.risk",
    "fix.supplier.screening",
    "fix.supplier.contact",
    "fix.supplier.segment.review",
    "fix.supplier.agreement",
    "fix.qualification.questionnaire",
)


def test_starting_a_review_routes_the_qualification_past_its_scorer(c):
    s = supplier(c)
    docs(c, s)
    cleared_screenings(c, s)
    q = qual(c, s, approve=False)
    # an approver who scored it is a preparer: never routed it
    q.with_user(c.steward).write({"score": 81})
    c.env.ref(GSA).sudo().write({"user_ids": [(4, c.steward.id)]})
    q.with_user(c.steward).action_start()
    assert q.approval_state == "pending"
    routed = assigned(q)
    assert c.approver in routed and c.steward not in routed
    with pytest.raises(UserError, match="approver's inbox"):
        q.with_user(c.approver).action_approve()
    inbox_decide(q, c.approver)
    assert q.state == "approved" and q.approved_by_id == c.approver


def test_a_blocked_supplier_is_reinstated_by_the_cfo_approver_only(c):
    s = supplier(c)
    s.sudo()._guarded().write({"status": "active"})
    s.with_user(c.cfo_approver).action_block(reason="sanctions hit")
    s.with_user(c.steward).action_request_reinstatement(reason="false positive cleared")
    assert s.approval_state == "pending" and s.approval_request_id.tier == "tier_4"
    routed = assigned(s)
    assert c.cfo_approver in routed and c.approver not in routed
    with pytest.raises(UserError, match="approver's inbox"):
        s.with_user(c.cfo_approver).action_approve_reinstatement()


def test_a_segment_review_is_proposed_into_the_inbox_and_rejected_there(c):
    s = supplier(c)
    review = (
        c.env["fix.supplier.segment.review"]
        .with_user(c.steward)
        .create({"supplier_id": s.id, "to_segment": "strategic", "reason": "BDT 4M spend"})
    )
    review.with_user(c.steward).action_propose()
    assert review.approval_state == "pending" and c.steward not in assigned(review)
    with pytest.raises(UserError, match="inbox"):
        review.with_user(c.approver).action_reject(reason="no")
    inbox_reject(review, c.approver, "Spend not evidenced")
    assert review.state == "rejected" and review.reject_reason == "Spend not evidenced"


def test_a_price_change_is_submitted_into_the_inbox(c):
    from odoo.addons.cd_vendor_portal.tests.test_m42_capture_live import _in_force, _price

    a = _in_force(c, active_supplier(c))
    p = _price(c, a, price=1000)
    ch = (
        c.env["fix.supplier.price.change"]
        .with_user(c.steward)
        .create(
            {
                "price_list_id": p.id,
                "proposed_price": 1100,
                "effective_from": c.today + timedelta(days=1),
                "justification": "Copper +12%",
            }
        )
    )
    ch.with_user(c.steward).action_submit()
    assert ch.approval_state == "pending" and c.steward not in routed_to(ch)
    inbox_decide(ch, c.approver)
    assert ch.state == "approved" and ch.new_price_id.price == 1100


@pytest.mark.parametrize("model", REGISTER)
def test_a_plain_employee_reads_no_supplier_register_record(c, model):
    """Owner decision 2: the register is read by the supplier stewards and
    approvers and (as relevant) the procurement roles and Finance."""
    with pytest.raises(AccessError):
        c.env[model].with_user(c.plain).check_access("read")
    for user in (c.steward, c.approver):
        c.env[model].with_user(user).check_access("read")


def test_procurement_and_finance_read_the_supplier_master(c):
    buyer = _user(c.env, "a06m42t_buyer_r", [GB])
    for user in (buyer, c.acct):
        c.env["fix.supplier"].with_user(user).check_access("read")
        c.env["fix.supplier.agreement"].with_user(user).check_access("read")
    with pytest.raises(AccessError):
        c.env["fix.supplier.risk"].with_user(buyer).check_access("read")
