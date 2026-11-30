"""ERP readiness fix wave (30 Nov 2026), stream scm, M36 quotations.

D5: the quotation credit gate counts the customer's exposure LIVE, exactly
as the invoice gate does (fix.ar.invoice._credit_exposure_now), never the
stored profile field that lags until its recompute runs.
D2: a contract converted from a quotation carries the coverage the
quotation names (devices -> covered assets, sites -> coverage rules).
Live ORM, rolled back; non-admin users.
"""

from __future__ import annotations

from datetime import timedelta

from odoo.addons.cd_quotation.tests import test_a04_m36_controls as base
from odoo.addons.cd_quotation.tests.test_a04_m36_controls import _quote

c = base.c


def _profile(c, **kw):
    vals = {"customer_id": c.customer.id, "company_id": c.env.company.id}
    vals.update(kw)
    return c.env["fix.credit.profile"].sudo().create(vals)


def _stale_exposure(c, profile, value):
    """What the stored field says until its recompute runs."""
    c.env.flush_all()
    c.env.cr.execute(
        "UPDATE fix_credit_profile SET exposure = %s WHERE id = %s", [value, profile.id]
    )
    profile.invalidate_recordset(["exposure"])


def test_d5_a_stale_stored_exposure_does_not_block_a_customer_within_credit(c):
    q = _quote(c)  # BDT 15,000 + VAT
    profile = _profile(c, credit_limit=q.amount_total + 1000.0)
    _stale_exposure(c, profile, 900000.0)
    live = c.env["fix.ar.invoice"]._credit_exposure_now(c.customer, c.env.company)
    assert live + q.amount_total <= profile.credit_limit
    q.invalidate_recordset(["credit_block_reason"])
    assert not q.credit_block_reason


def test_d5_live_debt_blocks_even_when_the_stored_exposure_says_nothing(c, monkeypatch):
    q = _quote(c)
    profile = _profile(c, credit_limit=q.amount_total + 1000.0)
    _stale_exposure(c, profile, 0.0)
    Invoice = type(c.env["fix.ar.invoice"])
    monkeypatch.setattr(Invoice, "_credit_exposure_now", lambda self, customer, company: 5000.0)
    q.invalidate_recordset(["credit_block_reason"])
    reason = q.credit_block_reason or ""
    assert "over the credit limit" in reason and "open BDT 5000.00" in reason


def test_d2_a_converted_contract_carries_the_quoted_devices_and_sites(c):
    brand = c.env["fix.brand"].search([], limit=1)
    model = c.env["fix.device.model"].create({"name": "ERP QM", "brand_id": brand.id})
    device = c.env["fix.device"].create(
        {"device_model_id": model.id, "owner_id": c.customer.id, "serial_number": "ERPQ-1"}
    )
    site = c.env["res.partner"].create(
        {"name": "ERP Branch Site", "parent_id": c.customer.id, "type": "other"}
    )
    q = _quote(
        c,
        line_ids=[
            (
                0,
                0,
                {
                    "description": "AMC printer",
                    "line_type": "recurring",
                    "unit_price": 9000.0,
                    "device_id": device.id,
                },
            ),
            (
                0,
                0,
                {
                    "description": "AMC site",
                    "line_type": "recurring",
                    "unit_price": 6000.0,
                    "site_id": site.id,
                },
            ),
        ],
    )
    contract = (
        c.env["fix.contract"]
        .sudo()
        .create(
            {
                "name": "ERP from quotation",
                "family": "amc",
                "customer_id": c.customer.id,
                "operating_unit_id": c.ou.id,
                "date_start": c.today,
                "date_end": c.today + timedelta(days=364),
                "annual_value": 15000.0,
            }
        )
    )
    q.sudo()._fulfil_contract_scope(contract)
    assert device in contract.covered_device_ids
    assert site in contract.coverage_rule_ids.mapped("site_partner_id")
    assert not contract._contract_covers_nothing()
