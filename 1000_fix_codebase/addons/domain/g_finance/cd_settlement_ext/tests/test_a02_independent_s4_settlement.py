# ruff: noqa: F401, F811 (the imported fixtures are used as parameters)
"""A02 independent audit (30 Nov 2026), stream S4: the M05 / M06 hand-backs.

  M06-N1  a partial recovery under no-data-no-fee is NOT invoiced at
          "recovered"; data_case.fee_decided raises the invoice with the fee
          decided (the quoted fee after the customer's confirmation).
  M06-N2  the case invoice posts to the case's unit and intake branch; a case
          with no unit is refused (the relay retries), never sent to the
          company's first unit.
  M05-N8  the remote-hours overage invoice is dated on the Dhaka day it is
          raised, not the 1st of the service month (a closed VAT period).

``odoo_env`` rolls back after each test.
"""

import datetime
from unittest import mock

import pytest
from odoo import fields
from odoo.addons.cd_settlement_ext.tests.test_a02_p1p2_cd_settlement_ext import sla
from odoo.addons.cd_settlement_ext.tests.test_a02r2_msp_handback import _overage_report
from odoo.exceptions import UserError

pytest.importorskip("odoo.addons.cd_data_case")
from odoo.addons.cd_data_case.tests.test_a02_independent_s4_m06 import _partial
from odoo.addons.cd_data_case.tests.test_a02_p1p2_cd_data_case import CASE, m6

INVOICE = "fix.ar.invoice"


def _event(case, event_type):
    return {
        "event_type": event_type,
        "aggregate": CASE,
        "aggregate_id": case.id,
        "event_id": "evt-s4-%s-%d" % (event_type, case.id),
        "payload": {"case": case.name},
    }


def _invoice(env, case):
    return env[INVOICE].sudo().search([("source_model", "=", CASE), ("source_id", "=", case.id)])


def _branch(env, n):
    ou = env["operating.unit"].search([("company_id", "=", env.company.id)], limit=1)
    entity = env["fix.entity"].search([("company_id", "=", env.company.id)], limit=1) or env[
        "fix.entity"
    ].create({"code": "S4HBE%d" % n, "legal_name": "S4 HB %d" % n, "company_id": env.company.id})
    branch = env["fix.branch"].create(
        {
            "name": "S4 HB Branch %d" % n,
            "code": "S4HB%d" % n,
            "entity_id": entity.id,
            "operating_unit_id": ou.id,
        }
    )
    return branch, ou


def test_m06_n1_a_partial_recovery_is_invoiced_once_its_fee_is_decided(m6):
    Billing = m6.env["fix.data.case.billing"].sudo()
    case = _partial(m6)
    branch, ou = _branch(m6.env, m6.n)
    out = Billing.consume_data_case_recovered(_event(case, "data_case.recovered"))
    assert out["reason"] == "awaiting D18" and not _invoice(m6.env, case)
    case.write({"handover_recipient_id": m6.contact.id})
    case.action_confirm_target_data("Customer opened the photos and the thesis folder")
    # the case needs its unit before it is billed (M06-N2): a case left with
    # none (the creating user's default unit may have filled it) is refused
    case.sudo().write({"operating_unit_id": False})
    with pytest.raises(UserError, match="no operating unit"):
        Billing.consume_data_case_fee_decided(_event(case, "data_case.fee_decided"))
    case.sudo().write({"branch_id": branch.id, "operating_unit_id": ou.id})
    out = Billing.consume_data_case_fee_decided(_event(case, "data_case.fee_decided"))
    invoice = _invoice(m6.env, case)
    assert out["created"] and out["billed"] == 17000.0 and len(invoice) == 1
    assert sorted(invoice.line_ids.mapped("taxable_amount")) == [2000.0, 15000.0]
    assert invoice.operating_unit_id == ou and invoice.branch_id == branch
    # issued, the GL lines carry the case's unit and branch (the dimensions the
    # issue posts with), never the company's first unit by default
    dims = invoice._ar_posting_dims(invoice.branch_id.id)
    assert dims["operating_unit_id"] == ou.id and dims["branch_id"] == branch.id
    invoice.sudo().action_issue()
    for line in invoice.posted_move_id.line_ids:
        print(
            "M06-N2 JL",
            line.account_id.code,
            line.debit,
            line.credit,
            getattr(line, "operating_unit_id", False) and line.operating_unit_id.name,
        )
    # the hand-over gate now reads the paid invoice, the D18 decision is made
    assert "D18" not in case.sudo()._handover_settlement_denial()
    again = Billing.consume_data_case_fee_decided(_event(case, "data_case.fee_decided"))
    assert not again["created"] and again["id"] == invoice.id


def test_m06_n1_the_fee_decided_consumer_is_wired(m6):
    consumer = (
        m6.env["fix.event.consumer"]
        .sudo()
        .search(
            [("event_type", "=", "data_case.fee_decided"), ("model", "=", "fix.data.case.billing")]
        )
    )
    assert consumer.active and consumer.method == "consume_data_case_fee_decided"
    assert hasattr(m6.env["fix.data.case.billing"], consumer.method)


def test_m05_n8_the_overage_invoice_is_dated_the_dhaka_day_it_is_raised(sla):
    report = _overage_report(sla)
    event = {
        "event_id": "evt-s4-ovg",
        "aggregate": "fix.msp.service.report",
        "aggregate_id": report.id,
        "payload": {"amount": 4000.0},
    }
    late = datetime.datetime(2026, 11, 29, 20, 30)  # 02:30 on the 30th in Dhaka
    with mock.patch.object(fields.Datetime, "now", return_value=late):
        out = sla.env["fix.finance.handback"].sudo().consume_msp_remote_hours_overage(event)
    invoice = sla.env[INVOICE].browse(out["id"])
    assert invoice.invoice_date == datetime.date(2026, 11, 30)
    assert invoice.invoice_date != datetime.date(2026, 4, 1)  # not the service month
    assert "2026-04" in invoice.line_ids[:1].description  # the month stays named
