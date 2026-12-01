# ruff: noqa: F401, F811 (the m6 fixture is imported, and named as test parameters)
"""A02 independent audit (30 Nov 2026), stream S4, M06.

  M06-N1  D18 partial recovery under no-data-no-fee: the fee waits for the
          customer's target-data confirmation (the quoted fee) or the lab
          manager's reduced fee, decided in the M63 inbox; the figure is the
          deciding manager's. The hand-over is refused until it is decided.
  M06-N2  the case's operating unit comes from its intake branch.
  M06-N3  the wipe log of a verified certificate is frozen (bytes too).
  M06-N5  backup plans, runs and restore tests are the M06 operators' records.

Real non-superuser users (the m6 fixture); ``odoo_env`` rolls back.
"""

import pytest
from odoo.addons.cd_data_case.tests.test_a02_p1p2_cd_data_case import CASE, QUOTE, m6
from odoo.addons.cd_workflow_engine.tests.approval_helpers import assigned, inbox_task
from odoo.exceptions import AccessError, UserError

REDUCTION = "fix.data.fee.reduction"


def _partial(m6, serial=None):
    """A case recovered by a PARTIAL attempt only, under no-data-no-fee."""
    case = m6.new_case(serial=serial or "WD-D18-%d" % m6.n)
    m6.custody(case)
    case.action_route_to_z4()
    m6.evaluate(case)
    q = m6.quote(case, amount=15000, donor_fee_bdt=2000)
    q.action_send()
    q.action_accept(acceptance_reference="OTP-%06d" % m6.n)
    case.action_start_recovery()
    m6.env["fix.data.recovery.attempt"].with_user(m6.tech).create(
        {"case_id": case.id, "method": "software_scan"}
    ).action_finish(outcome="partial")
    m6.image(case)
    case.action_recovered()
    return case.with_user(m6.tech)


def _fee_lines(case):
    _quote, lines, _outcome = case.sudo()._data_billable()
    return sorted(round(amount, 2) for _desc, amount in lines)


# ------------------------------------------------------------------ M06-N1


def test_n1_partial_recovery_bills_no_fee_until_decided_and_holds_the_handover(m6):
    case = _partial(m6)
    assert case.sudo().recovery_partial and case.sudo().d18_pending
    # only the non-refundable donor fee is billable before the decision
    assert _fee_lines(case) == [2000.0]
    denial = case.sudo()._handover_settlement_denial()
    assert "partial recovery" in denial and "D18" in denial
    # a full recovery is not a D18 case: its quoted fee stands
    full = m6.recovered(m6.new_case(serial="WD-D18-FULL-%d" % m6.n))
    assert not full.sudo()._data_d18_applies()


def test_n1_the_customers_target_data_confirmation_makes_the_quoted_fee_due(m6):
    case = _partial(m6)
    with pytest.raises(UserError, match="hand-over recipient"):
        case.action_confirm_target_data("Customer opened the thesis folder and the photos")
    case.write({"handover_recipient_id": m6.contact.id})
    with pytest.raises(UserError, match="at least"):
        case.action_confirm_target_data("ok")
    # only the case's named staff record it
    with pytest.raises(AccessError):
        case.with_user(m6.tech2).action_confirm_target_data(
            "Customer opened the thesis folder and the photos"
        )
    case.action_confirm_target_data("Customer opened the thesis folder and the photos")
    assert case.sudo().target_data_confirmed_by_id == m6.tech
    assert not case.sudo().d18_pending
    assert _fee_lines(case) == [2000.0, 15000.0]
    event = (
        m6.env["fix.event.outbox"]
        .sudo()
        .search([("event_type", "=", "data_case.fee_decided"), ("aggregate_id", "=", case.id)])
    )
    assert event and "confirmed" in (event.payload or "")
    # the decision is the guard's: it cannot be typed
    with pytest.raises(UserError, match="workflow"):
        case.write({"target_data_confirmed_at": False})


def test_n1_a_reduced_fee_is_entered_and_approved_by_the_deciding_lab_manager(m6):
    case = _partial(m6)
    Reduction = m6.env[REDUCTION]
    with pytest.raises(AccessError):
        Reduction.with_user(m6.verifier).create({"case_id": case.id, "reason": "half the disk"})
    red = Reduction.with_user(m6.tech).create(
        {"case_id": case.id, "reason": "Only the photos folder came back; documents lost"}
    )
    assert red.quoted_fee == 15000.0 and red.state == "draft"
    # the approve method runs only from the inbox
    with pytest.raises(UserError, match="inbox"):
        red.with_user(m6.manager).action_approve_reduction()
    red.with_user(m6.tech).action_request_approval()
    routed = assigned(red.sudo())
    assert routed and m6.tech not in routed and m6.custodian not in routed
    assert m6.manager in routed
    # the figure is the deciding manager's: no figure, no approval
    task = inbox_task(red.sudo(), m6.manager)
    with pytest.raises(UserError, match="enters the reduced fee"):
        task.with_user(m6.manager).action_approve()
    # the case staff cannot set it; a fee at or above the quote is no reduction
    with pytest.raises(AccessError):
        red.with_user(m6.tech).action_set_reduced_fee(5000)
    with pytest.raises(UserError, match="below the quoted"):
        red.with_user(m6.manager).action_set_reduced_fee(15000)
    with pytest.raises(UserError, match="waiver"):
        red.with_user(m6.manager).action_set_reduced_fee(0)
    red.with_user(m6.manager2).action_set_reduced_fee(6000)
    # another manager may not approve a figure he did not enter
    with pytest.raises(UserError, match="enters the reduced fee"):
        task.with_user(m6.manager).action_approve()
    red.with_user(m6.manager).action_set_reduced_fee(6500)
    task.with_user(m6.manager).action_approve()
    red.invalidate_recordset()
    assert red.state == "approved" and red.decided_by_id == m6.manager
    assert red.reduced_fee == 6500.0
    assert _fee_lines(case) == [2000.0, 6500.0]
    assert not case.sudo().d18_pending
    # decided: the confirmation path is closed, the record is frozen
    case.write({"handover_recipient_id": m6.contact.id})
    with pytest.raises(UserError, match="reduced-fee decision"):
        case.action_confirm_target_data("Customer now says the documents are fine")
    with pytest.raises(UserError):
        red.with_user(m6.manager).write({"reason": "changed after the decision"})


def test_n1_one_decision_per_case_and_none_for_a_full_recovery(m6):
    case = _partial(m6)
    Reduction = m6.env[REDUCTION].with_user(m6.tech)
    Reduction.create({"case_id": case.id, "reason": "photos only, documents lost"})
    with pytest.raises(UserError, match="already has a reduced-fee decision"):
        Reduction.create({"case_id": case.id, "reason": "a second ask for the same case"})
    full = m6.recovered(m6.new_case(serial="WD-D18-F2-%d" % m6.n))
    with pytest.raises(UserError, match="D18"):
        Reduction.create({"case_id": full.id, "reason": "not a partial recovery at all"})


# ------------------------------------------------------------------ M06-N2


def test_n2_the_case_unit_follows_its_intake_branch(m6):
    env = m6.env
    ou = env["operating.unit"].search([], limit=1)
    entity = env["fix.entity"].search([("company_id", "=", env.company.id)], limit=1) or env[
        "fix.entity"
    ].create(
        {"code": "S4M6E%d" % m6.n, "legal_name": "S4 M06 %d" % m6.n, "company_id": env.company.id}
    )
    branch = env["fix.branch"].create(
        {
            "name": "S4 M06 Branch %d" % m6.n,
            "code": "S4M6%d" % m6.n,
            "entity_id": entity.id,
            "operating_unit_id": ou.id,
        }
    )
    case = (
        env[CASE]
        .with_user(m6.tech)
        .create(
            {
                "customer_id": m6.customer.id,
                "media_type": "hdd",
                "media_serial_number": "WD-OU-%d" % m6.n,
                "branch_id": branch.id,
            }
        )
    )
    assert case.sudo().operating_unit_id == ou
    other = env["operating.unit"].search([("id", "!=", ou.id)], limit=1)
    if other:
        with pytest.raises(UserError, match="belongs to operating unit"):
            case.sudo().write({"operating_unit_id": other.id})


# ------------------------------------------------------------------ M06-N3


def test_n3_a_verified_certificates_wipe_log_bytes_are_frozen(m6):
    log = m6.env["ir.attachment"].with_user(m6.tech).create({"name": "wipe.log", "raw": b"PASS"})
    cert = (
        m6.env["fix.data.wipe.certificate"]
        .with_user(m6.tech)
        .create(
            {
                "method": "nist_800_88",
                "sector_count": 1000,
                "serial_number": "WD-N3-%d" % m6.n,
                "wipe_log_attachment_id": log.id,
            }
        )
    )
    cert.with_user(m6.verifier).action_verify()
    with pytest.raises(UserError, match="frozen"):
        log.with_user(m6.tech).write({"raw": b"forged"})
    with pytest.raises(UserError, match="frozen"):
        log.with_user(m6.tech).write({"name": "other.log"})
    with pytest.raises(UserError, match="not deleted"):
        log.with_user(m6.tech).unlink()
    assert log.sudo().raw == b"PASS"
    # an attachment bound to no verified certificate stays editable
    other = m6.env["ir.attachment"].with_user(m6.tech).create({"name": "note.txt", "raw": b"x"})
    other.write({"raw": b"y"})


# ------------------------------------------------------------------ M06-N5


def test_n5_backup_records_are_the_operators(m6):
    plain = m6.user("plain")
    with pytest.raises(AccessError):
        m6.env["fix.data.backup.plan"].with_user(plain).create(
            {"name": "Plain's plan", "customer_id": m6.customer.id}
        )
    plan = (
        m6.env["fix.data.backup.plan"]
        .with_user(m6.tech)
        .create({"name": "Operator plan", "customer_id": m6.customer.id})
    )
    with pytest.raises(AccessError):
        plan.with_user(plain).write({"name": "renamed by a plain user"})
    for model in ("fix.data.backup.run", "fix.data.backup.test"):
        assert not m6.env[model].with_user(plain).has_access("create")
        assert m6.env[model].with_user(m6.tech).has_access("create")


def test_n1_deployment_the_fee_decided_event_has_its_billing_consumer(m6):
    consumer = (
        m6.env["fix.event.consumer"].sudo().search([("event_type", "=", "data_case.fee_decided")])
    )
    if "fix.data.case.billing" not in m6.env:
        pytest.skip("cd_settlement_ext not installed")
    assert consumer.filtered("active").method == "consume_data_case_fee_decided"
