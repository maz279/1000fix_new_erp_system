# ERP readiness wave (30 Nov 2026), fin stream D4 (P1) and D7.
#
# D4: paying a Mushak 9.1 by challan debits the output VAT account; the VAT
# proof compared the cumulative register with it, and the 9.1's own
# reconciliation counted the challan as the period's VAT, so filing and the
# close refused once VAT was paid. Input VAT was never set off against output.
# Now the input credit the return uses is set off on filing (Dr output / Cr
# input), and settlements (challan, offset) are left out of the period's VAT
# and subtracted in the cumulative proof.
#
# D7 (owner decision 3): one 50% non-filer uplift, never compounded.
from datetime import date

import pytest

pytestmark = [pytest.mark.financial]

PERIOD = "2026-09"


@pytest.fixture
def v(odoo_env):
    company = odoo_env["res.company"].create({"name": "D4 VAT Co", "vat": "1234567890123"})
    env = odoo_env(context=dict(odoo_env.context, allowed_company_ids=company.ids))
    Account = env["account.account"].with_company(company)

    def acc(code, kind):
        return Account.create(
            {
                "name": "D4 %s" % code,
                "code": code,
                "account_type": kind,
                "company_ids": [(6, 0, company.ids)],
            }
        )

    out = acc("219902", "liability_current")
    inp = acc("219901", "asset_current")
    bank = acc("219903", "asset_cash")
    rev = acc("419900", "income")
    icp = env["ir.config_parameter"].sudo()
    icp.set_param("cd_tax_engine_bd.vat_output_account_code", "219902")
    icp.set_param("cd_tax_engine_bd.vat_input_account_code", "219901")
    journal = env["account.journal"].create(
        {"name": "D4 Misc", "code": "D4M", "type": "general", "company_id": company.id}
    )
    return env, company, out, inp, bank, rev, journal


def _post(env, company, journal, day, lines):
    from odoo.addons.cd_gl_ext.models.fix_gl_ext import post_with_dimensions

    move, _d = post_with_dimensions(
        env,
        {
            "journal_id": journal.id,
            "company_id": company.id,
            "date": day,
            "move_type": "entry",
            "line_ids": [
                (0, 0, {"account_id": a.id, "debit": d, "credit": c}) for a, d, c in lines
            ],
        },
        {},
        source="api",
    )
    return move


def _return(env, company, output, input_vat, net):
    return (
        env["fix.vat.return"]
        .sudo()
        ._guarded()
        .create(
            {
                "company_id": company.id,
                "period": PERIOD,
                "output_vat": output,
                "input_vat": input_vat,
                "net_payable": net,
                "net_payable_after_vds": net,
                "state": "filed",
                "subledger_status": "reconciled",
            }
        )
    )


def test_d4_offset_on_filing_and_settlements_leave_the_period_vat(v):
    env, company, out, inp, bank, rev, journal = v
    # the period: output 1,500 on a sale, input 600 on a purchase
    _post(
        env,
        company,
        journal,
        date(2026, 9, 10),
        [(bank, 11500.0, 0.0), (rev, 0.0, 10000.0), (out, 0.0, 1500.0)],
    )
    _post(env, company, journal, date(2026, 9, 12), [(inp, 600.0, 0.0), (bank, 0.0, 600.0)])
    ret = _return(env, company, 1500.0, 600.0, 900.0)
    assert ret._vat_offset_due() == 600.0
    ret._post_vat_offset(ret._vat_offset_accounts())
    offset = ret.vat_offset_move_id
    assert offset.state == "posted" and ret.vat_offset_amount == 600.0
    by = {ln.account_id: (ln.debit, ln.credit) for ln in offset.line_ids}
    assert by[out] == (600.0, 0.0) and by[inp] == (0.0, 600.0)
    ret._post_vat_offset(ret._vat_offset_accounts())  # once only
    assert (
        env["account.move"].search_count(
            [("ref", "ilike", "set off against output"), ("company_id", "=", company.id)]
        )
        == 1
    )
    # the challan pays the 900 net (dated in the period on purpose)
    challan_move = _post(
        env, company, journal, date(2026, 9, 28), [(out, 900.0, 0.0), (bank, 0.0, 900.0)]
    )
    env["fix.tax.challan"].sudo()._guarded().create(
        {
            "company_id": company.id,
            "challan_no": "D4-CH-1",
            "challan_date": date(2026, 9, 28),
            "tax_kind": "vat",
            "period": PERIOD,
            "amount": 900.0,
            "vat_return_id": ret.id,
            "state": "deposited",
            "move_id": challan_move.id,
        }
    )
    # the period's VAT per the GL is still what the period booked
    gl_out, gl_in = ret._gl_vat_balances()
    assert (float(gl_out), float(gl_in)) == (1500.0, 600.0)
    settled = env["fix.vat.return"]._fix_vat_settled(company)
    assert settled == {"output_settled": 1500.0, "input_offset": 600.0}


def test_d4_cumulative_proof_is_settlement_aware(v):
    from odoo.addons.cd_gl_ext.models.fix_gl_recon import subledger_reconciliation_rows

    env, company, out, inp, bank, rev, journal = v

    def vat_rows():
        rows = subledger_reconciliation_rows(env, company)
        return {r["label"].split(" ")[1]: r for r in rows if r["label"].startswith("VAT")}

    sale = _post(
        env,
        company,
        journal,
        date(2026, 9, 10),
        [(bank, 11500.0, 0.0), (rev, 0.0, 10000.0), (out, 0.0, 1500.0)],
    )
    env["fix.mushak.register"].sudo().create(
        {
            "company_id": company.id,
            "operating_unit_id": env["operating.unit"]
            .sudo()
            .create(
                {
                    "name": "D4 OU",
                    "code": "D4OU",
                    "company_id": company.id,
                    "partner_id": company.partner_id.id,
                }
            )
            .id,
            "mushak_no": "D4-63-1",
            "invoice_ref": sale.name,
            "invoice_date": date(2026, 9, 10),
            "supplier_name": company.name,
            "supplier_bin": "1234567890123",
            "customer_name": "D4 buyer",
            "taxable_amount": 10000.0,
            "vat_amount": 1500.0,
            "total_payable": 11500.0,
        }
    )
    assert vat_rows()["output"]["status"] == "matched"
    ret = _return(env, company, 1500.0, 0.0, 1500.0)
    challan_move = _post(
        env, company, journal, date(2026, 10, 14), [(out, 1500.0, 0.0), (bank, 0.0, 1500.0)]
    )
    env["fix.tax.challan"].sudo()._guarded().create(
        {
            "company_id": company.id,
            "challan_no": "D4-CH-2",
            "challan_date": date(2026, 10, 14),
            "tax_kind": "vat",
            "period": PERIOD,
            "amount": 1500.0,
            "vat_return_id": ret.id,
            "state": "deposited",
            "move_id": challan_move.id,
        }
    )
    row = vat_rows()["output"]
    assert row["control"] == 0.0 and row["breakdown"]["settled"] == 1500.0
    assert row["status"] == "matched", "paying the VAT made the proof refuse the close"


def test_d7_single_uplift_not_compounded(odoo_env):
    from odoo.addons.cd_tax_engine_bd.models.fix_tax_master import (
        statutory_uplift,
        statutory_uplift_floor,
    )

    env = odoo_env
    assert statutory_uplift(env, 0) == 1.0
    one = statutory_uplift(env, 1)
    assert one == 1.5
    assert statutory_uplift(env, 2) == one, "two defaults compounded the uplift"
    assert statutory_uplift(env, 3) == one, "three defaults compounded the uplift"
    assert statutory_uplift_floor(env, 3) == 1.5


def test_d7_signoff_queue_flags_the_single_uplift_reading(odoo_env):
    import odoo.addons.cd_p03_portal.controllers.a08.m51 as m51

    env = odoo_env
    param = env["fix.tax.parameter"].sudo().search([("key", "=", "non_filer_multiplier")], limit=1)
    if not param or param.signoff_state == "signed":
        pytest.skip("no unsigned non-filer multiplier row on this database")
    rows = m51.signoff_queue(env)["rows"]
    hit = [r for r in rows if "ONCE per deduction" in (r["next"] or "")]
    assert hit and "adviser-unconfirmed" in hit[0]["next"]
