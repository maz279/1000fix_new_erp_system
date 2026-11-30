# ERP readiness wave (30 Nov 2026), owner decision 4: a donation (FR-ESG-023)
# was approved by pressing Approve on the record. It is now a routed M63
# request decided by a compliance officer who did not raise it, from the inbox.
import pytest
from odoo.addons.cd_ewaste.tests.m18_fixtures import M18
from odoo.addons.cd_workflow_engine.tests.approval_helpers import approve_via_inbox, assigned
from odoo.exceptions import UserError

DON = "fix.ewaste.donation"
COMPLIANCE = "cd_ewaste.group_ewaste_compliance_officer"


@pytest.fixture
def m(odoo_env):
    x = M18(odoo_env)
    try:
        yield x
    finally:
        x.close()


def _donation(m, reg_no="NGOAB-77"):
    col = m.collection(device_id=m.device().id, weight_kg=0.3)
    m.triage(col, "donate", data_bearing=True)
    recipient = m.env["res.partner"].create({"name": "M18 Routing School"})
    return (
        m.env[DON]
        .with_user(m.compliance)
        .create({"collection_id": col.id, "recipient_id": recipient.id, "recipient_reg_no": reg_no})
    )


def test_a_donation_is_routed_to_another_compliance_officer_and_decided_in_the_inbox(m):
    don = _donation(m)
    with pytest.raises(UserError, match="approver's inbox"), m.env.cr.savepoint():
        don.with_user(m.compliance2).action_approve()
    don.with_user(m.compliance).action_request_approval()
    routed = assigned(don)
    assert m.compliance2 in routed and m.compliance not in routed
    assert not routed.filtered(lambda u: not u.has_group(COMPLIANCE))
    approve_via_inbox(don, m.compliance2)
    assert don.state == "approved" and don.approved_by_id == m.compliance2
    assert don.approval_state == "approved"


def test_a_donation_without_the_recipients_registration_is_not_requested(m):
    don = _donation(m, reg_no=False)
    with pytest.raises(UserError, match="registration"), m.env.cr.savepoint():
        don.with_user(m.compliance).action_request_approval()
    assert don.approval_state == "none"


def test_changing_the_recipient_voids_a_pending_request(m):
    don = _donation(m)
    don.with_user(m.compliance).action_request_approval()
    other = m.env["res.partner"].create({"name": "M18 Other Recipient"})
    don.with_user(m.compliance).write({"recipient_id": other.id})
    assert don.approval_state == "none" and don.approval_request_id.state == "voided"


def test_cancelling_a_donation_withdraws_its_request(m):
    don = _donation(m)
    don.with_user(m.compliance).action_request_approval()
    request = don.approval_request_id
    don.with_user(m.compliance).action_cancel()
    assert don.state == "cancelled" and request.state == "voided"
