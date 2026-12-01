# ERP readiness wave (30 Nov 2026), fin stream: AP.
#
#   D7 (owner decision 3): a vendor bill's TDS takes ONE 50% non-filer uplift
#      whatever the number of defaults (it compounded to x3.375).
#   D8: a service / expense bill line never falls back to a cost-of-goods
#      account (rent posted to COGS 600001): it names its expense account.
#   D9 (owner decision 2): a basic employee reads only the bills, payment
#      instructions and claims they raised (claims: also their own).
# ruff: noqa: F811  (fixtures are imported and used as parameters)
import pytest
from odoo.addons.cd_ap_ext.tests.test_a08_m52_controls import (  # noqa: F401 (fixture)
    approve,
    bill,
    c,
)
from odoo.exceptions import AccessError, UserError

pytestmark = [pytest.mark.financial]


def test_d7_non_filer_uplift_is_applied_once(c):
    vendor = c.env["res.partner"].create({"name": "D7 Cash Vendor (no PSR, no TIN)"})
    c.env["fix.vendor.tax.profile"].create({"partner_id": vendor.id, "taxpayer_type": "company"})
    b = bill(c, 10000.0, vendor=vendor, payment_channel="non_bank")
    line = b.line_ids
    line._compute_tds()
    assert line.tds_rate > 0
    assert line.tds_multiplier == 1.5, "three defaults compounded to %s" % line.tds_multiplier
    assert round(line.tds_amount, 2) == round(10000.0 * line.tds_rate * 1.5 / 100.0, 2)


def _cogs_service(c):
    cogs = c.env["account.account"].create(
        {
            "code": "996001",
            "name": "D8 Cost of goods sold",
            "account_type": "expense_direct_cost",
            "company_ids": [(6, 0, c.company.ids)],
        }
    )
    categ = c.env["product.category"].create(
        {"name": "D8 All", "property_account_expense_categ_id": cogs.id}
    )
    product = c.env["product.product"].create(
        {"name": "D8 Office rent", "type": "service", "categ_id": categ.id}
    )
    rent = c.env["account.account"].create(
        {
            "code": "995101",
            "name": "D8 Office rent expense",
            "account_type": "expense",
            "company_ids": [(6, 0, c.company.ids)],
        }
    )
    return cogs, product, rent


def test_d8_service_bill_refused_on_cogs_and_posts_to_its_account(c):
    cogs, product, rent = _cogs_service(c)
    b = bill(c, 50000.0)
    b.line_ids.write({"product_id": product.id, "description": "November rent"})
    with pytest.raises(UserError, match="cost-of-goods"):
        b.with_user(c.acc1).action_submit_approval()
    b.line_ids.write({"account_id": rent.id})
    approve(c, b)
    assert b.move_id.state == "posted"
    debit_accounts = b.move_id.line_ids.filtered(lambda ln: ln.debit).mapped("account_id")
    assert rent in debit_accounts and cogs not in debit_accounts


def test_d8_stock_goods_keep_their_product_account(c):
    cogs, _product, _rent = _cogs_service(c)
    goods = c.env["product.product"].create(
        {
            "name": "D8 Battery",
            "type": "consu",
            "is_storable": True,
            "categ_id": _product.categ_id.id,
        }
    )
    b = bill(c, 1000.0)
    b.line_ids.write({"product_id": goods.id})
    assert b._expense_account(b.line_ids) == cogs


def test_d9_basic_employee_reads_only_their_own_ap_records(c):
    b = bill(c, 1000.0)
    Bills = c.env["fix.vendor.invoice"].with_user(c.plain)
    # owner decision 2: a basic employee holds no AP row - refused outright
    with pytest.raises(AccessError):
        Bills.search([("id", "=", b.id)])
    with pytest.raises(AccessError):
        Bills.browse(b.id).read(["invoice_ref"])
    assert c.env["fix.vendor.invoice"].with_user(c.acc2).search([("id", "=", b.id)])
    # payment instructions (payee bank / routing) are treasury's
    with pytest.raises(AccessError):
        c.env["fix.payment.execution"].with_user(c.plain).search([], limit=1)
    # self-service: the employee's own claim, not a colleague's
    own = (
        c.env["fix.expense.claim"]
        .with_user(c.plain)
        .create(
            {
                "operating_unit_id": c.ou.id,
                "employee_id": c.emp_plain.id,
                "description": "D9 own",
                "expense_date": "2026-10-15",
            }
        )
    )
    other = (
        c.env["fix.expense.claim"]
        .with_user(c.p2)
        .create(
            {
                "operating_unit_id": c.ou.id,
                "employee_id": c.emp_p2.id,
                "description": "D9 colleague",
                "expense_date": "2026-10-15",
            }
        )
    )
    seen = c.env["fix.expense.claim"].with_user(c.plain).search([("id", "in", (own | other).ids)])
    assert seen == own
    assert (
        c.env["fix.expense.claim"].with_user(c.acc1).search_count([("id", "in", (own | other).ids)])
        == 2
    )
