# ruff: noqa: F811 - the module-level fixture `c` is imported for pytest and used as a parameter
# ERP readiness wave (30 Nov 2026): the M16 supplier proforma, advance and
# approved source are routed M63 requests (owner decision 4), and the
# procurement office records are read by the procurement roles and Finance
# (owner decision 2). Every step runs as a role user.
import pytest
from odoo.addons.cd_requisition.tests.scm_routing_helpers import inbox_decide, routed_to
from odoo.addons.cd_requisition.tests.test_supplier_proforma_advance import (  # noqa: F401
    _advance,
    _approved_proforma,
    _po,
    _proforma,
    c,
)
from odoo.addons.cd_workflow_engine.tests.approval_helpers import assigned, inbox_task
from odoo.exceptions import AccessError, UserError


def test_a_proforma_is_routed_past_its_recorder_and_decided_in_the_inbox(c):
    pi = _proforma(c, _po(c), user=c.buyer_approver)
    with pytest.raises(UserError, match="approver's inbox"):
        pi.with_user(c.approver).action_approve()
    routed = routed_to(pi, requester=c.buyer_approver)
    assert c.approver in routed and c.buyer_approver not in routed
    assert pi.approval_request_id.amount == pytest.approx(pi.amount)
    inbox_decide(pi, c.approver)
    assert pi.state == "approved" and pi.decided_by_id == c.approver


def test_requesting_an_advance_routes_it_and_the_reason_rides_with_it(c):
    pi = _approved_proforma(c)
    adv = _advance(c, pi, pi.amount / 2)
    adv.with_user(c.buyer).action_request(justification="Supplier terms: 50% before dispatch")
    assert adv.approval_state == "pending" and c.buyer not in assigned(adv)
    inbox_task(adv, c.approver).with_user(c.approver).action_approve()
    assert adv.state == "approved" and adv.above_cap
    assert adv.decision_reason == "Supplier terms: 50% before dispatch"


def test_cancelling_an_advance_withdraws_its_request(c):
    pi = _approved_proforma(c)
    adv = _advance(c, pi, 100.0)
    adv.with_user(c.buyer).action_request(justification="x")
    request = adv.approval_request_id
    adv.with_user(c.buyer).action_cancel()
    assert request.state == "voided" and not inbox_task(adv, c.approver)


def test_an_approved_source_is_requested_and_decided_in_the_inbox(c):
    source = (
        c.env["fix.procurement.approved.source"]
        .with_user(c.buyer)
        .create({"product_id": c.prod.id, "vendor_id": c.vendor.id, "agreed_price": 9500})
    )
    with pytest.raises(UserError, match="approver's inbox"):
        source.with_user(c.approver).action_approve()
    assert c.buyer not in routed_to(source)
    # a changed price voids the pending request
    source.with_user(c.buyer).write({"agreed_price": 9000})
    assert source.approval_state == "none"
    inbox_decide(source, c.approver)
    assert source.state == "approved" and source.approved_by_id == c.approver


@pytest.mark.parametrize(
    "model",
    [
        "fix.procurement.rfq",
        "fix.procurement.bid",
        "fix.procurement.award",
        "fix.procurement.blanket",
        "fix.purchase.proforma",
        "fix.purchase.advance",
        "fix.purchase.price.amendment",
    ],
)
def test_a_plain_employee_reads_no_procurement_office_record(c, model):
    """Owner decision 2: the procurement office records are read by the
    procurement roles (and Finance for proformas and advances); the requester
    keeps the requisition, the PO and the service entry (self-service)."""
    with pytest.raises(AccessError):
        c.env[model].with_user(c.clerk).check_access("read")
    c.env[model].with_user(c.buyer).check_access("read")
    for model_kept in ("fix.requisition", "fix.purchase.service.entry"):
        c.env[model_kept].with_user(c.clerk).check_access("read")
    # ERP readiness ACL wave (SCM probe): purchase orders, their lines and
    # receipts carry vendor prices - read by the procurement and approving
    # roles, no longer by every employee. int5 (owner decision, decided): a
    # requester still reads the orders raised from their OWN requisitions -
    # row-limited by a rule (test_a06_m16_controls::test_int5_*), never the
    # register; receipts stay the procurement roles'.
    pos = c.env["fix.purchase.order"].search([], limit=50)
    seen = c.env["fix.purchase.order"].with_user(c.clerk).search([("id", "in", pos.ids)])
    assert all(
        c.clerk in (o.requisition_id | o.source_requisition_ids).mapped("requested_by.user_id")
        or c.clerk in (o.requisition_id | o.source_requisition_ids).mapped("create_uid")
        for o in seen.sudo()
    )
    with pytest.raises(AccessError):
        c.env["fix.purchase.receipt"].with_user(c.clerk).check_access("read")
