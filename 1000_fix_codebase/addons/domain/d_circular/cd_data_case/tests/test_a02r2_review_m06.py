# ruff: noqa: F811 (the m6 fixture is imported, and named as test parameters)
"""A02 pass 2 independent review (21 Nov 2026) - M06 Data Services.

B3  the two-person custody rule cannot be skipped, nor a witness named, by a
    context key a client sends;
B4  a case-purge certificate cannot pass as a device certificate by context;
B5  the case read log cannot be switched off by context;
P1  the M06 P03 surfaces read as the caller and log the reads; the waiver and
    the credit approval go through M20's own actions as the caller; every
    certificate consumer is bound; a blank media kind is judged by the D16
    matrix as the strictest kind;
P2  an unconfirmed hand-off can be withdrawn; the D17 KPI leaves out cases
    on a retention hold.

Every control runs as non-admin users (the ``m6`` fixture). ``odoo_env``
rolls back.
"""

from datetime import timedelta
from unittest import mock

import pytest
from odoo import fields
from odoo.addons.cd_data_case.tests.test_a02_p1p2_cd_data_case import (  # noqa: F401
    CASE,
    _FakeRequest,
    m6,
)
from odoo.addons.cd_workflow_engine.tests.approval_helpers import approve_via_inbox, assigned
from odoo.exceptions import AccessError, UserError

from .test_a02_erp_b1_m06 import _cert, _request

CERT = "fix.data.wipe.certificate"
FORGED = "m06_custody_confirming"


def _forged(m6):
    return {FORGED: True, "m06_custody_witness": m6.tech2.id}


def _user(m6, key, *groups):
    ref = m6.env.ref
    return (
        m6.env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "A02 RV M06 %s %d" % (key, m6.n),
                "login": "a02.rv.m06.%s.%d@a02.test" % (key, m6.n),
                "group_ids": [(6, 0, [ref("base.group_user").id] + [ref(g).id for g in groups])],
            }
        )
    )


def _sealed(m6, case):
    m6.env["fix.data.media.unit"].with_user(m6.tech).create(
        {"case_id": case.id, "seal_number": "RV-SEAL-%d" % case.id}
    )
    return case


# ===================================================== B3 custody by context
def test_review_b3_a_client_context_does_not_confirm_custody(m6):
    case = _sealed(m6, m6.new_case())
    forged = _forged(m6)
    case.with_user(m6.custodian).with_context(**forged).action_take_custody(m6.tech.login)
    # still a request the named receiver confirms, not custody taken alone
    assert case.state == "new" and case.custody_request_to_id == m6.tech
    assert not case.sudo().custody_event_ids.filtered("witness_id")
    case.with_user(m6.tech).action_confirm_custody()
    assert case.state == "custody"
    taken = case.sudo().custody_event_ids.filtered(lambda e: e.action == "custody_taken")
    assert taken.witness_id == m6.custodian  # the real requester, never the forged one
    # a custody transfer with the same context is still a request
    case.with_user(m6.tech).with_context(**forged).action_log_custody_transfer(m6.custodian.login)
    assert case.custody_request_to_id == m6.custodian
    assert not case.sudo().custody_event_ids.filtered(lambda e: e.action == "custody_transfer")


def test_review_b3_a_client_context_does_not_move_or_return_media(m6):
    case = m6.custody(m6.new_case())
    unit = case.media_unit_ids.with_user(m6.tech)
    unit.with_context(**_forged(m6)).action_transfer("vault", handler=m6.custodian.login)
    assert unit.location == "reception" and unit.pending_location == "vault"
    unit.with_user(m6.custodian).action_confirm_move()
    moved = case.sudo().custody_event_ids.filtered(lambda e: e.action == "media_moved")
    assert (moved.actor_id, moved.witness_id) == (m6.custodian, m6.tech)


def test_review_b3_a_witness_is_never_read_from_the_context(m6):
    case = m6.custody(m6.new_case())
    other = m6.env["res.partner"].create({"name": "RV Right Owner %d" % case.id})
    case.with_user(m6.manager2).with_context(
        m06_custody_witness=m6.tech2.id
    ).action_correct_customer(other.id, "the desk typed the wrong customer")
    event = case.sudo().custody_event_ids.filtered(lambda e: e.action == "customer_corrected")
    assert event and not event.witness_id


# ===================================================== B4 purge cert by context
def test_review_b4_a_purge_certificate_never_passes_as_a_device_certificate(m6):
    case = m6.handed_over(m6.new_case())
    cert = m6.purge_cert(case)
    denial = cert.with_context(m06_case_purge=True)._fix_certify_denial(cert.serial_number)
    assert "data-case purge" in denial
    # the lab's own purge path still accepts it
    case.action_purge(cert)
    assert case.state == "purged"


# ===================================================== B5 read log by context
def test_review_b5_the_read_log_cannot_be_switched_off(m6):
    case = m6.new_case()
    case.with_user(m6.tech).with_context(m06_no_read_log=True).read(["name"])
    logs = m6.env["fix.data.case.read.log"].sudo().search([("case_id", "=", case.id)])
    assert logs.mapped("user_id") == m6.tech


# ===================================================== P1 P03 scoping
def _p03(m6, who, method, **kwargs):
    from odoo.addons.cd_p03_portal.controllers import p03_generic_api as api

    with mock.patch.object(api, "request", _FakeRequest(m6.env(user=who.id))):
        return getattr(api.P03GenericApiController(), method)(**kwargs)


def test_review_p1_m06_screens_read_as_the_caller_and_log_it(m6):
    staffed = m6.new_case()
    Log = m6.env["fix.data.case.read.log"].sudo()
    # an operator not named on the case does not list it, nor open it by id
    res = _p03(
        m6,
        m6.tech2,
        "model_records",
        model=CASE,
        cols=["name", "customer_id"],
        domain=[("id", "=", staffed.id)],
    )
    assert "error" in res or not res["rows"], res
    res = _p03(
        m6, m6.tech2, "model_form", model=CASE, fields=[{"name": "name"}], record_id=staffed.id
    )
    assert "error" in res, res
    assert not Log.search([("case_id", "=", staffed.id), ("user_id", "=", m6.tech2.id)])
    # its technician lists it and opens it: both reads land in the log
    res = _p03(
        m6,
        m6.tech,
        "model_records",
        model=CASE,
        cols=["name", "customer_id"],
        domain=[("id", "=", staffed.id)],
    )
    assert [r["id"] for r in res["rows"]] == [staffed.id]
    assert Log.search([("case_id", "=", staffed.id), ("user_id", "=", m6.tech.id)])
    m6.env.cr.execute("DELETE FROM fix_data_case_read_log WHERE case_id = %s", (staffed.id,))
    res = _p03(
        m6, m6.tech, "model_form", model=CASE, fields=[{"name": "name"}], record_id=staffed.id
    )
    assert res["record"]["name"] == staffed.name
    assert Log.search([("case_id", "=", staffed.id), ("user_id", "=", m6.tech.id)])


def test_review_p1_the_sensitive_m06_surfaces_are_caller_scoped():
    from odoo.addons.cd_p03_portal.controllers.a02 import m06 as ctrl

    for model in (
        CASE,
        "fix.data.media.unit",
        "fix.data.recovery.attempt",
        "fix.data.quote",
        "fix.data.custody.event",
        "fix.data.case.read.log",
    ):
        conf = ctrl.SURFACES[model]
        assert conf.get("caller_scoped") or conf.get("rules"), model


# ===================================================== P1 finance through M20
def _billed(m6, issue=False):
    if "fix.data.case.billing" not in m6.env:
        pytest.skip("M20 billing (cd_settlement_ext) is not installed")
    case = m6.recovered(m6.new_case())
    m6.env["fix.data.case.billing"].sudo()._bill_case(
        {"aggregate_id": case.id, "payload": {"case": case.name}}, "recovered"
    )
    invoice = case._data_invoice()
    assert invoice and invoice.state == "draft"
    if issue:
        invoice.action_issue()
        assert invoice.state == "issued"
    return case, invoice


def test_review_p1_a_waiver_leaves_an_issued_invoice_to_an_accounting_administrator(m6):
    admin = _user(m6, "acctadmin", "account.group_account_manager")
    case, invoice = _billed(m6, issue=True)
    case.with_user(m6.manager2).action_waive_charge(note="lab error, goodwill waiver")
    assert case.settlement_exception == "charge_waived"
    # the lab manager is no Accounting Administrator: M20's cancel rule stands
    assert invoice.state == "issued"
    assert admin in invoice.activity_ids.mapped("user_id")


def test_review_p1_a_lab_manager_who_is_an_accounting_administrator_cancels_it(m6):
    case, invoice = _billed(m6, issue=True)
    m6.manager2.sudo().write({"group_ids": [(4, m6.env.ref("account.group_account_manager").id)]})
    case.with_user(m6.manager2).action_waive_charge(note="lab error, goodwill waiver")
    assert invoice.state == "cancelled" and invoice.cancelled_by_id == m6.manager2


def test_review_p1_a_credit_approval_issues_as_the_decider_with_the_issue_checks(m6):
    finance = _user(m6, "credit", "account.group_account_manager")
    case, invoice = _billed(m6)
    Invoice = type(m6.env["fix.ar.invoice"])
    problems = mock.patch.object(Invoice, "_fix_issue_problems", lambda self: ["the buyer's BIN"])
    # owner decision 4 (30 Nov): requested on the case, decided from the inbox
    case.with_user(m6.manager2).action_request_approval(
        justification="on-account corporate customer"
    )
    with problems, pytest.raises(UserError, match="cannot be issued"), m6.env.cr.savepoint():
        approve_via_inbox(case, finance)
    m6.env.invalidate_all()
    assert invoice.state == "draft" and not case.settlement_exception
    approve_via_inbox(case, finance)
    assert invoice.state == "issued" and invoice.issued_by_id == finance
    # a non-finance user is never routed the decision, and cannot take it
    other, _inv = _billed(m6)
    other.with_user(m6.manager2).action_request_approval(
        justification="on-account corporate customer"
    )
    assert finance in assigned(other) and m6.manager2 not in assigned(other)
    assert not assigned(other).filtered(lambda u: not u.has_group("account.group_account_manager"))
    with pytest.raises(UserError, match="approver's inbox"):
        other.with_user(m6.manager2).action_approve_credit(note="on-account corporate customer")


# ===================================================== P1 consumer binding
def test_review_p1_a_destruction_certificate_is_bound_to_its_case(m6):
    case = m6.handed_over(m6.new_case())
    unit = case.sudo().media_unit_ids.with_user(m6.tech)
    other = m6.new_case(serial="WD-RV-OTH-%d" % m6.n)
    serial = case.media_serial_number
    req = _request(m6, serial)
    req.sudo().write({"source_ref": other.name})
    foreign = _cert(m6, serial, method="physical_destruction", request=req)
    with pytest.raises(UserError, match="no wipe request raised for"):
        unit.action_destroy(foreign)
    assert unit.location != "destroyed"
    own = _request(m6, serial)
    own.sudo().write({"source_ref": case.name})
    unit.action_destroy(_cert(m6, serial, method="physical_destruction", request=own))
    assert unit.location == "destroyed"


# ===================================================== P1 D16 blank media kind
def test_review_p1_a_blank_media_kind_is_judged_as_the_strictest(m6):
    consumer = m6.new_case(serial="WD-RV-MX-%d" % m6.n)
    serial = "SN-RV-MX-%d" % m6.n
    req = _request(m6, serial)
    req.sudo().write(
        {"source_ref": consumer.name, "confidentiality_level": "moderate", "disposition": "resale"}
    )
    clear = _cert(m6, serial, method="nist_800_88", request=req)  # no media kind recorded
    since = clear.verified_at - timedelta(days=1)
    denial = clear._fix_certify_denial(serial, consumer=consumer, since=since)
    assert "sanitisation matrix" in denial and "strictest" in denial
    purge = _cert(m6, "%s-P" % serial, method="nist_800_88_purge")
    assert purge._fix_certify_denial("%s-P" % serial, consumer=consumer, since=since) == ""


# ===================================================== P2 withdraw a hand-off
def test_review_p2_the_requester_withdraws_an_unconfirmed_hand_off(m6):
    case = _sealed(m6, m6.new_case())
    case.with_user(m6.custodian).action_take_custody(m6.tech.login)
    with pytest.raises(AccessError, match="withdraws it"):
        case.with_user(m6.tech).action_withdraw_handoff()
    case.with_user(m6.custodian).action_withdraw_handoff(reason="wrong colleague named")
    assert not case.custody_request_kind and case.state == "new"
    assert not case.sudo().activity_ids.filtered(lambda a: a.user_id == m6.tech)
    with pytest.raises(UserError, match="no custody hand-off"):
        case.with_user(m6.tech).action_confirm_custody()
    assert case.sudo().custody_event_ids.filtered(lambda e: e.action == "custody_withdrawn")
    # a media move likewise
    m6.custody(case, giver=m6.custodian, receiver=m6.tech)
    unit = case.media_unit_ids.with_user(m6.tech)
    unit.action_transfer("vault", handler=m6.custodian.login)
    unit.action_withdraw_move()
    assert not unit.pending_kind and unit.location == "reception"
    with pytest.raises(UserError, match="no move to confirm"):
        unit.with_user(m6.custodian).action_confirm_move()


# ===================================================== P2 D17 KPI
def _hold(m6, case):
    hold = (
        m6.env["fix.data.retention.hold"]
        .with_user(m6.manager)
        .create(
            {
                "case_id": case.id,
                "reason_type": "legal_hold",
                "reason": "Court order in the customer's dispute",
                "hold_until": case.retention_until + timedelta(days=30),
            }
        )
    )
    # owner decision 4 (30 Nov): raising the hold requests it; the other lab
    # manager decides it from the inbox
    approve_via_inbox(hold, m6.manager2)
    return hold


def test_review_p2_the_purge_overdue_kpi_leaves_out_held_cases(m6):
    from odoo.addons.cd_p03_portal.controllers.a02 import m06 as ctrl

    case = m6.handed_over(m6.new_case())
    held = m6.handed_over(m6.new_case(serial="WD-RV-HELD-%d" % m6.n), target="T-RV-H")
    _hold(m6, held)
    past = case.handover_at.date() - timedelta(days=2)
    (case | held)._guarded().write({"retention_until": past})
    base = ctrl.kpis(m6.env)["purge_overdue"]

    # N8: one query for the holds, never a lookup per case
    def _per_case(self):
        raise AssertionError("the KPI looked the hold up case by case")

    with mock.patch.object(type(case), "_retention_held", _per_case):
        assert ctrl.kpis(m6.env)["purge_overdue"] == base
    assert held.id in m6.env[CASE]._m06_held_case_ids(case | held)
    assert case.id not in m6.env[CASE]._m06_held_case_ids(case | held)


# ===================================================== round 3 (A03 re-check)
def test_review_n1_whoever_records_the_evidence_neither_witnesses_nor_verifies(m6):
    serial = "SN-RV-N1-%d" % m6.n
    cert = (
        m6.env[CERT]
        .with_user(m6.tech)
        .create({"method": "physical_destruction", "serial_number": serial})
    )
    # a second lab person attaches the photo: he recorded evidence
    photo = (
        m6.env["ir.attachment"]
        .with_user(m6.tech2)
        .create({"name": "shredded.jpg", "raw": b"the shredded platters"})
    )
    cert.with_user(m6.tech2).write({"destruction_photo_attachment_id": photo.id})
    assert cert.evidence_by_ids == m6.tech2
    with pytest.raises(UserError, match="recorded its evidence"):
        cert.with_user(m6.tech2).action_witness_destruction()
    both = m6.env["res.users"].browse(m6.tech2.id)
    both.sudo().write({"group_ids": [(4, m6.env.ref("cd_data_case.group_wipe_verifier").id)]})
    log = m6.env["ir.attachment"].with_user(m6.tech).create({"name": "s.log", "raw": b"PASS"})
    cert.with_user(m6.tech).write({"wipe_log_attachment_id": log.id})
    witness = _user(m6, "n1witness", "cd_data_case.group_data_recovery_operator")
    cert.with_user(witness).action_witness_destruction()
    # the photo-taker (now also a verifier) does not verify it, nor the witness
    with pytest.raises(UserError, match="Segregation of duties"):
        cert.with_user(both).action_verify()
    witness.sudo().write({"group_ids": [(4, m6.env.ref("cd_data_case.group_wipe_verifier").id)]})
    with pytest.raises(UserError, match="Segregation of duties"):
        cert.with_user(witness).action_verify()
    cert.with_user(m6.verifier).action_verify()
    assert cert.sanitization_status == "verified"


def test_review_n1_a_certificate_opened_for_the_lab_is_certified_by_the_lab(m6):
    clerk = _user(m6, "n1clerk")
    serial = "SN-RV-OPEN-%d" % m6.n
    cert = (
        m6.env[CERT].with_user(clerk)._m06_open_destruction_certificate({"serial_number": serial})
    )
    cert = cert.sudo()
    assert cert.awaiting_lab_certifier and not cert.certified_by and not cert.technician_id
    # nobody witnesses it before the lab recorded the destruction
    with pytest.raises(UserError, match="records the log and the photo first"):
        cert.with_user(m6.tech2).action_witness_destruction()
    Att = m6.env["ir.attachment"].with_user(m6.tech)
    cert.with_user(m6.tech).write(
        {
            "wipe_log_attachment_id": Att.create({"name": "s.log", "raw": b"PASS"}).id,
            "destruction_photo_attachment_id": Att.create({"name": "p.jpg", "raw": b"p"}).id,
        }
    )
    assert (cert.certified_by, cert.technician_id) == (m6.tech.name, m6.tech)
    assert not cert.awaiting_lab_certifier
    with pytest.raises(UserError, match="recorded its evidence"):
        cert.with_user(m6.tech).action_witness_destruction()
    cert.with_user(m6.tech2).action_witness_destruction()
    cert.with_user(m6.verifier).action_verify()


def test_review_n2_a_strict_consumer_needs_its_own_wipe_request(m6):
    from odoo.addons.cd_data_case.models import fix_data_case_a02r2 as mod

    consumer = m6.new_case(serial="WD-RV-N2-%d" % m6.n)
    serial = "SN-RV-N2-%d" % m6.n
    loose = _cert(m6, serial, method="nist_800_88_purge")
    since = loose.verified_at - timedelta(days=1)
    strict = mock.patch.object(mod, "STRICT_CONSUMERS", frozenset({CASE}))
    with strict:
        assert "no wipe request raised for" in loose._fix_certify_denial(
            serial, consumer=consumer, since=since
        )
        own = m6.env["fix.data.wipe.request"]._m06_request_for(
            consumer, "customer", serial, "return_customer"
        )
        assert own.source_ref == consumer.name
        assert own == m6.env["fix.data.wipe.request"]._m06_request_for(
            consumer, "customer", serial, "return_customer"
        )  # idempotent
        bound = _cert(m6, serial, method="nist_800_88_purge", request=own)
        assert bound._fix_certify_denial(serial, consumer=consumer, since=since) == ""
    # without the strict rule the request is optional for a data case
    assert loose._fix_certify_denial(serial, consumer=consumer, since=since) == ""


def test_review_n3_the_receiver_keeps_sight_of_the_case_he_holds(m6):
    case = m6.custody(m6.new_case())
    case.with_user(m6.tech).action_log_custody_transfer(m6.tech2.login)
    case.with_user(m6.tech2).action_confirm_custody()
    assert case.current_custodian_id == m6.tech2
    # he reads the case and logs the next move himself
    case.with_user(m6.tech2).read(["name"])
    case.with_user(m6.tech2).action_log_custody_transfer(m6.tech.login)
    assert case.custody_request_to_id == m6.tech
    # a media move he confirms makes him the custodian too
    other = m6.custody(m6.new_case(serial="WD-RV-N3-%d" % m6.n))
    unit = other.media_unit_ids.with_user(m6.tech)
    unit.action_transfer("vault", handler=m6.tech2.login)
    unit.with_user(m6.tech2).action_confirm_move()
    assert other.current_custodian_id == m6.tech2
    other.with_user(m6.tech2).read(["name"])


def test_review_n4_n9_reports_and_registers_follow_the_case_scope(m6):
    from odoo.addons.cd_p03_portal.controllers.a02 import m06 as ctrl

    case = m6.handed_over(m6.new_case())
    m6.env["fix.data.case.read.log"].sudo().search([("case_id", "=", case.id)])
    m6.env.cr.execute("DELETE FROM fix_data_case_read_log WHERE case_id = %s", (case.id,))
    stranger = m6.env(user=m6.tech2.id)
    for report in (ctrl._recovered_inventory, ctrl._destruction_audit, ctrl._service_revenue):
        text = str(report(stranger)["rows"])
        assert case.name not in text, report.__name__
    assert case.name in str(ctrl._service_revenue(m6.env(user=m6.tech.id))["rows"])
    logs = m6.env["fix.data.case.read.log"].sudo().search([("case_id", "=", case.id)])
    assert logs.filtered(lambda r: r.user_id == m6.tech and r.channel == "report")
    # N9: the case's other registers are hidden from an operator not on it
    for model in ("fix.data.evaluation", "fix.data.custody.event", "fix.data.quote"):
        assert not m6.env[model].with_user(m6.tech2).search([("case_id", "=", case.id)]), model
    hold = _hold(m6, case)
    assert not m6.env["fix.data.retention.hold"].with_user(m6.tech2).search([("id", "=", hold.id)])
    cert = m6.purge_cert(case)
    assert not m6.env[CERT].with_user(m6.tech2).search([("id", "=", cert.id)])
    assert m6.env[CERT].with_user(m6.verifier).search([("id", "=", cert.id)])
    for model in (
        "fix.data.evaluation",
        "fix.data.recovered.inventory",
        "fix.z4.access.audit",
        "fix.data.retention.hold",
        "fix.data.wipe.request",
        CERT,
    ):
        assert ctrl.SURFACES[model].get("caller_scoped"), model


def test_review_n5_the_case_picker_is_the_callers_scope(m6):
    from odoo.addons.cd_p03_portal.controllers import p03_generic_api as api

    staffed = m6.new_case()
    source = api._picker_source(m6.env(user=m6.tech2.id), CASE)
    assert not source.env.su
    assert not source.search([("id", "=", staffed.id)])


def test_review_n6_the_administrator_and_lab_managers_see_every_case(m6):
    staffed = m6.new_case()
    admin = m6.env.ref("base.user_admin")
    assert m6.env[CASE].with_user(admin).search([("id", "=", staffed.id)]) == staffed
    assert m6.env[CASE].with_user(m6.manager).search([("id", "=", staffed.id)]) == staffed


def test_review_n7_internal_access_checks_are_not_logged_as_reads(m6):
    staffed = m6.new_case()
    m6.env.cr.execute("DELETE FROM fix_data_case_read_log WHERE case_id = %s", (staffed.id,))
    staffed.with_user(m6.tech).check_access("read")
    staffed.with_user(m6.tech).check_access("write")
    Log = m6.env["fix.data.case.read.log"].sudo()
    assert not Log.search([("case_id", "=", staffed.id)])
    res = _p03(
        m6, m6.tech, "model_form", model=CASE, fields=[{"name": "name"}], record_id=staffed.id
    )
    assert res["record"]["name"] == staffed.name
    assert Log.search([("case_id", "=", staffed.id)]).mapped("channel") == ["form"]


# ===================================================== owner: verified contacts only
def _sent_codes(m6, case):
    """Request the hand-over code and return where it went (None if refused)."""
    sent = {}

    def _send(self, recipient, phone, code):
        sent.update(recipient=recipient, phone=phone, code=code)
        return {"destination": "017*****"}

    with mock.patch.object(type(case), "_handover_send_code", _send):
        case.action_request_handover_otp()
    return sent


def _awaiting_handover(m6):
    """A recovered case whose hand-over recipient is the fixture's courier."""
    case = m6.recovered(m6.new_case())
    case.write({"handover_recipient_id": m6.contact.id})
    return case


def _opened_yesterday(m6, case):
    """Test setup: the case was opened yesterday and the fixture's courier
    (and its verified mobile) existed before it."""
    cr = m6.env.cr
    cr.execute(
        "UPDATE fix_data_recovery_case SET create_date = now() - interval '1 day' WHERE id = %s",
        (case.id,),
    )
    cr.execute(
        "UPDATE res_partner SET create_date = now() - interval '2 days' WHERE id = %s",
        (m6.contact.id,),
    )
    cr.execute(
        "UPDATE fix_contact_point SET create_date = now() - interval '2 days', "
        "verified_at = now() - interval '2 days' WHERE partner_id IN %s",
        ((m6.contact.id, m6.customer.id),),
    )
    m6.env.invalidate_all()


def _verified_mobile(m6, partner, phone):
    point = m6.env["fix.contact.point"].create(
        {"partner_id": partner.id, "contact_type": "mobile", "value": phone}
    )
    # stands for the verified OTP the operator could complete on his own phone
    point._guarded().write({"state": "verified", "verification_method": "otp"})
    return point


def test_owner_an_operator_cannot_route_the_code_to_his_own_new_contact(m6):
    case = _awaiting_handover(m6)
    _opened_yesterday(m6, case)
    # an operator who may create contacts (Contact/Creation)
    m6.tech.sudo().write({"group_ids": [(4, m6.env.ref("base.group_partner_manager").id)]})
    own = (
        m6.env["res.partner"]
        .with_user(m6.tech)
        .create({"name": "Operator's phone", "parent_id": m6.customer.id, "phone": "01999000111"})
    )
    # not verified at all: refused
    with pytest.raises(UserError, match="not verified in the party master"):
        case.write({"handover_recipient_id": own.id})
    # even with the mobile verified (he holds the phone and answers the OTP):
    # a contact added after the case was opened needs a data steward
    _verified_mobile(m6, own, "01999000111")
    with pytest.raises(UserError, match="after the case was opened"):
        case.write({"handover_recipient_id": own.id})
    assert case.handover_recipient_id == m6.contact
    # a forged choice gets no code either
    case.sudo()._guarded().write({"handover_recipient_id": own.id})
    with pytest.raises(UserError, match="after the case was opened"):
        _sent_codes(m6, case)
    assert not case.handover_code_hash


def test_owner_a_steward_verified_representative_can_be_chosen(m6):
    case = _awaiting_handover(m6)
    _opened_yesterday(m6, case)
    courier = m6.env["res.partner"].create(
        {"name": "Hired courier", "parent_id": m6.customer.id, "phone": "01888000222"}
    )
    _verified_mobile(m6, courier, "01888000222")
    # setup: the party desk records the relationship (a party-master role
    # since the ERP readiness ACL wave, not the lab technician's)
    rel = (
        m6.env["fix.party.relationship"]
        .sudo()
        .create(
            {
                "party_a_id": courier.id,
                "relation_type": "authorised_rep",
                "party_b_id": m6.customer.id,
                "evidence": "Signed authority letter from the customer",
            }
        )
    )
    with pytest.raises(UserError, match="after the case was opened"):
        case.write({"handover_recipient_id": courier.id})
    steward = _user(m6, "steward", "cd_party_master.group_party_data_steward")
    rel.with_user(steward).action_verify()
    case.write({"handover_recipient_id": courier.id})
    sent = _sent_codes(m6, case)
    assert sent["recipient"] == courier and sent["phone"] == "01888000222"


def test_owner_the_customer_and_a_verified_older_contact_always_can(m6):
    case = _awaiting_handover(m6)
    _opened_yesterday(m6, case)
    # an older contact whose mobile was never verified is not chosen
    plain = m6.env["res.partner"].create(
        {"name": "Unverified relative", "parent_id": m6.customer.id, "phone": "01777000333"}
    )
    m6.env.cr.execute(
        "UPDATE res_partner SET create_date = now() - interval '2 days' WHERE id = %s",
        (plain.id,),
    )
    m6.env.invalidate_all()
    with pytest.raises(UserError, match="not verified in the party master"):
        case.write({"handover_recipient_id": plain.id})
    # the courier existed before the case, with his mobile verified
    assert case.handover_recipient_id == m6.contact
    assert _sent_codes(m6, case)["recipient"] == m6.contact
    # the customer itself, verified or not
    case.write({"handover_recipient_id": m6.customer.id})
    assert not case.handover_code_hash  # changing the recipient voided the code
    assert _sent_codes(m6, case)["recipient"] == m6.customer


def test_owner_media_goes_back_only_to_a_verified_recipient(m6):
    case = m6.recovering(m6.new_case())
    case.quote_ids.filtered(lambda q: q.state == "accepted")._guarded().write(
        {"no_data_no_fee_applies": False}
    )
    case._guarded().write({"state": "unrecoverable"})
    case.with_user(m6.manager2).action_waive_charge(note="no data, goodwill waiver of the fee")
    _opened_yesterday(m6, case)
    m6.tech.sudo().write({"group_ids": [(4, m6.env.ref("base.group_partner_manager").id)]})
    own = (
        m6.env["res.partner"]
        .with_user(m6.tech)
        .create({"name": "Operator's phone", "parent_id": m6.customer.id, "phone": "01999000444"})
    )
    _verified_mobile(m6, own, "01999000444")
    unit = case.media_unit_ids.with_user(m6.tech)
    # the operator passes his own new contact as the return recipient
    with pytest.raises(UserError, match="after the case was opened"):
        unit.action_return(handler=m6.custodian.login, recipient=own.id)
    assert not unit.pending_kind and unit.location != "returned_to_customer"
    # the customer itself takes it back
    unit.action_return(handler=m6.custodian.login, recipient=m6.customer.id)
    unit.with_user(m6.custodian).action_confirm_move()
    assert unit.location == "returned_to_customer" and unit.returned_to_id == m6.customer


# ===================================================== round 5 (A03 re-check)
def _reverified(point, phone):
    """The point re-pointed to ``phone`` and verified again now (stands for
    the OTP its new holder completes)."""
    point.write({"value": phone})
    assert point.state == "unverified"  # M33: a changed number is verified again
    point._guarded().write(
        {"state": "verified", "verification_method": "otp", "verified_at": fields.Datetime.now()}
    )


def test_r5_an_old_contact_repointed_to_an_operators_mobile_is_late(m6):
    case = _awaiting_handover(m6)
    _opened_yesterday(m6, case)
    point = m6.env["fix.contact.point"].search([("partner_id", "=", m6.contact.id)])
    # the courier existed (and was verified) before the case: the code may go
    assert not case._m06_recipient_denial(m6.contact)
    # an operator re-points the courier's verified mobile and phone to his own
    _reverified(point, "01999000666")
    m6.contact.sudo().write({"phone": "01999000666"})
    with pytest.raises(UserError, match="after the case was opened"):
        case.write({"handover_recipient_id": m6.contact.id})
    with pytest.raises(UserError, match="after the case was opened"):
        _sent_codes(m6, case)
    assert not case.handover_code_hash
    # a steward-verified authorised representative may still receive it
    rel = m6.env["fix.party.relationship"].create(
        {
            "party_a_id": m6.contact.id,
            "relation_type": "authorised_rep",
            "party_b_id": m6.customer.id,
            "evidence": "Signed authority letter",
        }
    )
    rel.with_user(
        _user(m6, "r5steward", "cd_party_master.group_party_data_steward")
    ).action_verify()
    assert _sent_codes(m6, case)["phone"] == "01999000666"


def test_r5_the_customers_code_goes_only_to_its_verified_mobile(m6):
    case = _awaiting_handover(m6)
    case.write({"handover_recipient_id": m6.customer.id})
    _opened_yesterday(m6, case)
    # the customer's mobile was verified before the case: the code goes there
    assert _sent_codes(m6, case)["phone"] == "01711000666"
    # an operator changes the customer's phone to his own: no code goes there
    m6.customer.sudo().write({"phone": "01999000777"})
    with pytest.raises(UserError, match="not verified in the party master"):
        _sent_codes(m6, case)
    # nor once he adds and verifies that number on the customer himself
    point = m6.env["fix.contact.point"].create(
        {"partner_id": m6.customer.id, "contact_type": "mobile", "value": "01999000777"}
    )
    point._guarded().write(
        {"state": "verified", "verification_method": "otp", "verified_at": fields.Datetime.now()}
    )
    with pytest.raises(UserError, match="verified or changed after the case was opened"):
        _sent_codes(m6, case)
    # a data steward vouches for it (never one who added it): then it may
    steward = _user(m6, "r5vouch", "cd_party_master.group_party_data_steward")
    point.with_user(steward).action_steward_vouch()
    assert _sent_codes(m6, case)["phone"] == "01999000777"
    # changing the number again loses the vouch with the verification
    point.write({"value": "01999000888"})
    assert not point.steward_vouched_at
