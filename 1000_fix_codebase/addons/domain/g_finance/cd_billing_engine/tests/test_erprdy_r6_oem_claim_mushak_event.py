# ERP readiness round 6 (SVC4 NEW-3): an OEM claim invoice published
# invoice.created with mushak_no=false, and the Mushak register consumer hit
# the NOT NULL column on every relay pass (a bad query per attempt, then a
# dead letter with a psycopg error), so the invoice never settled in the
# relay.
#
# Service audit D7 stands: a 0-VAT OEM reimbursement is not a supply on a
# Mushak 6.3 and burns no statutory number. The producer now says so on the
# event (`mushak_63`: false), and the consumer settles such an event with
# nothing to register; an event with no number otherwise is refused with its
# reason (a ValidationError the relay records), never an INSERT. An OEM claim
# invoice WITH VAT keeps its 6.3 and lands in the register.
# ruff: noqa: F811  (fixtures are imported and used as parameters)
import pytest
from odoo.addons.cd_billing_engine.tests.test_a08_m20_controls import (  # noqa: F401 (fixture)
    as_,
    c,
    c_raw,
)
from odoo.exceptions import ValidationError

pytestmark = [pytest.mark.financial]


def _treatment(c, code, kind, rate):
    row = c.env["fix.vat.treatment"].create(
        {
            "code": code,
            "name": code,
            "treatment_type": kind,
            "rate": rate,
            "company_id": c.company.id,
        }
    )
    if row.state != "active":
        row.sudo()._guarded().write({"state": "active"})
    return row


def _oem_claim_invoice(c, treatment=None):
    line = {"description": "OEM claim", "taxable_amount": 2600.0}
    if treatment:
        line["vat_treatment_id"] = treatment.id
    i = as_(c, c.acct)["fix.ar.invoice"].create_manual_invoice(
        {"customer_id": c.customer.id, "operating_unit_id": c.ou.id, "company_id": c.company.id},
        [line],
        reason_code="R6 OEM",
    )
    i.sudo()._guarded().write({"source_model": "fix.warranty.claim", "source_id": 990002})
    i.with_user(c.acct2).action_issue()
    assert i.state == "issued"
    return i


def _event(c, inv):
    Outbox = c.env["fix.event.outbox"].sudo()
    event = Outbox.search(
        [
            ("event_type", "=", "invoice.created"),
            ("aggregate", "=", "fix.ar.invoice"),
            ("aggregate_id", "=", inv.id),
        ],
        limit=1,
    )
    assert event
    sub = (
        c.env["fix.event.consumer"]
        .sudo()
        .search(
            [("model", "=", "fix.mushak.register"), ("method", "=", "consume_invoice_created")],
            limit=1,
        )
    )
    assert sub
    return Outbox, event, sub


def test_a_zero_vat_oem_claim_invoice_settles_in_the_relay_with_no_6_3(c):
    i = _oem_claim_invoice(c, _treatment(c, "R6-OEM-EXEMPT", "exempt", 0.0))
    assert not i.mushak_id  # D7: no statutory number burned
    Outbox, event, sub = _event(c, i)
    payload = event._relay_event_dict()["payload"]
    assert payload["mushak_no"] is False and payload["mushak_63"] is False
    assert Outbox._relay_deliver(sub, event) == ""  # no NOT NULL insert, no error
    # an event published before round 6 (no flag): the invoice decides
    old = event._relay_event_dict()
    old["payload"].pop("mushak_63")
    assert not c.env["fix.mushak.register"].sudo().consume_invoice_created(old)


def test_an_event_with_no_number_otherwise_is_refused_with_its_reason(c):
    j = _oem_claim_invoice(c)  # a claim invoice WITH VAT
    _Outbox, event, _sub = _event(c, j)
    bad = event._relay_event_dict()
    bad["event_id"] = "r6-forged-%s" % j.id
    bad["payload"].update({"mushak_no": False})
    bad["payload"].pop("mushak_63", None)
    with pytest.raises(ValidationError, match="carries no Mushak 6.3 number"):
        c.env["fix.mushak.register"].sudo().consume_invoice_created(bad)


def test_an_oem_claim_invoice_with_vat_lands_in_the_register(c):
    j = _oem_claim_invoice(c)
    assert j.vat_amount > 0 and j.mushak_id
    Outbox, event, sub = _event(c, j)
    assert Outbox._relay_deliver(sub, event) == ""
    row = (
        c.env["fix.mushak.register"]
        .sudo()
        .search([("mushak_no", "=", j.mushak_id.mushak_no), ("company_id", "=", c.company.id)])
    )
    assert row and row.invoice_ref == j.name and row.vat_amount == j.vat_amount
