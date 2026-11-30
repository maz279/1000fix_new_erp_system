# ruff: noqa: F811 (the m fixture is imported, and named as test parameters)
# ERP readiness wave (30 Nov 2026), owner decision 4: a recovery receivable
# (D9 employee recovery, FIN-11 insurer receivable) was booked by pressing
# Approve on it. Raising it now requests the decision through the M63 engine:
# an HR manager decides an employee recovery, an accountant an insurer one,
# from the inbox; nobody books it by pressing a button on the record.
from odoo.addons.cd_asset_finance_hse_bridge.tests.test_a07_s6_money import (  # noqa: F401
    _as,
    _entry,
    _refused,
    m,
)
from odoo.addons.cd_workflow_engine.tests.approval_helpers import (
    approve_via_inbox,
    assigned,
    inbox_task,
)

HR = "hr.group_hr_manager"


def _fine(m, amount=3000.0):
    entry = _entry(
        m,
        "vehicle_fine",
        amount,
        payment_method="petty_cash",
        vendor_id=False,
        recovery_employee_id=m.employee.id,
    )
    rec = m.env["fix.asset.recovery"].search([("cost_entry_id", "=", entry.id)])
    assert len(rec) == 1
    return rec


def test_an_employee_recovery_is_requested_when_raised_and_hr_books_it(m):
    rec = _fine(m)
    assert rec.state == "pending" and rec.approval_state == "pending"
    assert rec.approval_request_id.amount == 3000.0
    routed = assigned(rec)
    assert m.hr in routed and m.acct not in routed
    assert not routed.filtered(lambda u: not u.has_group(HR))
    _refused(_as(m, m.hr, "fix.asset.recovery").browse(rec.id).action_approve, match="inbox")
    approve_via_inbox(rec, m.hr)
    assert rec.state == "approved" and rec.move_id and rec.decided_by_id == m.hr


def test_an_inbox_rejection_rejects_the_recovery_with_its_reason(m):
    rec = _fine(m)
    _refused(
        _as(m, m.hr, "fix.asset.recovery").browse(rec.id).action_reject,
        "not his fault",
        match="inbox",
    )
    inbox_task(rec, m.hr).with_user(m.hr).action_reject(comment="the fine was the company's")
    assert rec.state == "rejected" and rec.decision_note == "the fine was the company's"
    assert not rec.move_id


def test_a_recovery_with_no_eligible_approver_stays_pending_and_says_so(m):
    from unittest import mock

    # a database where nobody may decide it yet (no HR manager appointed)
    Recovery = type(m.env["fix.asset.recovery"])
    with mock.patch.object(Recovery, "_approval_resolve", lambda self, rule, tier: []):
        rec = _fine(m, 1800.0)
    assert rec.state == "pending" and rec.approval_state == "none"
    assert "Approval not requested yet" in (rec.message_ids[:1].body or "")
    # once an approver exists, the request is made again when it is raised
    rec._recovery_route()
    assert rec.approval_state == "pending" and m.hr in assigned(rec)
