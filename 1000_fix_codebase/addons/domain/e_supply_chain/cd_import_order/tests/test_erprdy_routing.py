# ERP readiness wave (30 Nov 2026): the M44 approvals (LCA, proforma, advance,
# C&F agent) are routed M63 requests (owner decision 4), and the import
# records are read by the import desk, its approvers and Finance only (owner
# decision 2). Every step runs as a role user.
import pytest
from odoo.addons.cd_import_order.tests.test_a06_m44_controls import (
    _agent,
    lc,
    lca,
    proforma,
    stage_proforma,
)
from odoo.addons.cd_requisition.tests.scm_routing_helpers import inbox_decide, inbox_reject
from odoo.addons.cd_workflow_engine.tests.approval_helpers import assigned, inbox_task
from odoo.exceptions import AccessError, UserError


def _advance(c, user=None, **kw):
    vals = {
        "order_id": c.order.id,
        "amount": 100.0,
        "currency_id": c.usd.id,
        "bank": "Test AD Bank",
        "guarantee_ref": "APG-R-%s" % c.tag,
    }
    vals.update(kw)
    return c.env["fix.import.advance"].with_user(user or c.officer).create(vals)


def test_lca_is_approved_from_the_inbox_only(c):
    stage_proforma(c)
    authorisation = lca(c, lc(c))
    with pytest.raises(UserError, match="approver's inbox"):
        authorisation.with_user(c.approver).action_approve()
    authorisation.with_user(c.officer).action_request_approval()
    routed = assigned(authorisation)
    assert c.approver in routed and c.approver2 in routed
    assert c.officer not in routed and c.officer2 not in routed
    assert authorisation.approval_request_id.amount == pytest.approx(authorisation.amount)
    inbox_decide(authorisation, c.approver2)
    assert authorisation.state == "approved" and authorisation.decided_by_id == c.approver2
    assert authorisation.approval_state == "approved"


def test_an_inbox_rejection_rejects_the_proforma(c):
    pf = proforma(c)
    pf.with_user(c.officer).action_request_approval()
    with pytest.raises(UserError, match="inbox"):
        pf.with_user(c.approver).action_reject("wrong price")
    inbox_reject(pf, c.approver, "Price does not match the order")
    assert pf.state == "rejected" and pf.rejection_reason == "Price does not match the order"


def test_requesting_an_advance_routes_it_with_its_justification(c):
    adv = _advance(c)
    adv.with_user(c.officer).action_request(justification="Supplier asks 1% before shipment")
    assert adv.state == "requested" and adv.approval_state == "pending"
    assert c.officer not in assigned(adv)
    inbox_task(adv, c.approver).with_user(c.approver).action_approve()
    # above the default 0% cap: the request's justification is the stated reason
    assert adv.state == "approved" and adv.above_cap
    assert adv.decision_reason == "Supplier asks 1% before shipment"


def test_cancelling_an_advance_withdraws_its_request(c):
    adv = _advance(c, guarantee_ref="APG-X-%s" % c.tag)
    adv.with_user(c.officer).action_request(justification="x")
    request = adv.approval_request_id
    adv.with_user(c.officer).action_cancel()
    assert adv.state == "cancelled" and request.state == "voided"
    assert not inbox_task(adv, c.approver)


def test_cnf_agent_is_requested_and_decided_in_the_inbox(c):
    agent = _agent(c, suffix="R")
    with pytest.raises(UserError, match="approver's inbox"):
        agent.with_user(c.approver).action_approve()
    inbox_decide(agent, c.approver, requester=c.officer)
    assert agent.state == "approved" and agent.approved_by_id == c.approver


def test_a_plain_employee_reads_no_import_record_and_finance_does(c):
    finance = (
        c.env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "m44r_fin_%s" % c.tag,
                "login": "m44r_fin_%s" % c.tag,
                "group_ids": [
                    (
                        6,
                        0,
                        [
                            c.env.ref("base.group_user").id,
                            c.env.ref("account.group_account_user").id,
                        ],
                    )
                ],
            }
        )
    )
    for model in (
        "fix.import.order",
        "fix.import.lca",
        "fix.import.advance",
        "fix.import.cnf.agent",
    ):
        with pytest.raises(AccessError):
            c.env[model].with_user(c.clerk).check_access("read")
        c.env[model].with_user(finance).check_access("read")
    # the C&F agent picker reads the supplier register
    c.env["fix.supplier"].with_user(c.officer).check_access("read")
