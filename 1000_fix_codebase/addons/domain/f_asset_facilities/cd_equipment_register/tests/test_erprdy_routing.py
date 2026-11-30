# ruff: noqa: F811 (the c fixture is imported, and named as test parameters)
# ERP readiness wave (30 Nov 2026), owner decision 4: HR's staff-recharge
# decision (D9) and the count-discrepancy review (M45-16) were decided by
# pressing Approve on the record. Both are now routed M63 requests decided from
# the approver's inbox, never by the reporter, the counter or the scheduler.
from odoo.addons.cd_equipment_register.tests.test_a07_erp_m45 import (  # noqa: F401
    ROLE_HR,
    ROLE_KEEPER,
    ROLE_QM,
    c,
    fit,
    refused,
)
from odoo.addons.cd_workflow_engine.tests.approval_helpers import (
    approve_via_inbox,
    assigned,
    inbox_task,
)


def _loss(c, amount=800.0):
    e = fit(c, acquisition_cost=2000.0)
    return (
        c.env["fix.equipment.loss"]
        .with_user(c.clerk)
        .create(
            {
                "equipment_id": e.id,
                "kind": "lost",
                "circumstances": "Left at a customer site",
                "recharge_employee_id": c.clerk2.employee_id.id,
                "recharge_amount": amount,
            }
        )
    )


def test_a_recharge_is_requested_and_hr_decides_it_from_the_inbox(c):
    loss = _loss(c)
    assert refused(c.env, lambda: loss.with_user(c.hr).action_hr_approve_recharge(), "inbox")
    loss.with_user(c.clerk).action_request_approval(justification="careless loss")
    assert loss.approval_state == "pending" and loss.approval_request_id.amount == 800.0
    routed = assigned(loss)
    assert c.hr in routed and c.clerk not in routed and c.clerk2 not in routed
    assert not routed.filtered(lambda u: not u.has_group(ROLE_HR))
    approve_via_inbox(loss, c.hr)
    assert loss.recharge_hr_decision == "approved" and loss.recharge_hr_decided_by_id == c.hr


def test_an_inbox_rejection_is_hrs_rejection_with_its_reason(c):
    loss = _loss(c)
    loss.with_user(c.clerk).action_request_approval(justification="careless loss")
    inbox_task(loss, c.hr).with_user(c.hr).action_reject(comment="the bag was stolen from a van")
    assert loss.recharge_hr_decision == "rejected"
    assert loss.recharge_hr_note == "the bag was stolen from a van"


def test_changing_the_recharge_voids_the_pending_request(c):
    loss = _loss(c)
    loss.with_user(c.clerk).action_request_approval(justification="careless loss")
    loss.with_user(c.clerk).write({"recharge_amount": 1200.0})
    assert loss.approval_state == "none" and loss.approval_request_id.state == "voided"


def _discrepancy(c):
    fit(c)
    fit(c)
    audit = (
        c.env["fix.equipment.audit"]
        .with_user(c.keeper)
        .create({"branch_id": c.br1.id, "counter_id": c.clerk.employee_id.id})
    )
    audit.with_user(c.keeper).action_start()
    audit.with_user(c.clerk).action_complete()
    assert audit.state == "review"
    return audit


def test_a_discrepancy_review_goes_to_store_keepers_and_quality_managers(c):
    audit = _discrepancy(c)
    audit.with_user(c.clerk).action_request_approval(justification="Searched every bench")
    routed = assigned(audit)
    assert c.keeper2 in routed and c.qm in routed
    # neither the scheduler nor the counter is asked
    assert c.keeper not in routed and c.clerk not in routed
    assert not routed.filtered(lambda u: not (u.has_group(ROLE_KEEPER) or u.has_group(ROLE_QM)))
    # a new reason after the request voids it: the reviewer saw the old one
    audit.with_user(c.clerk).write({"discrepancy_reason": "Something else"})
    assert audit.approval_state == "none"
    audit.with_user(c.clerk).action_request_approval()
    approve_via_inbox(audit, c.qm)
    assert audit.state == "done" and audit.reviewed_by_id == c.qm
