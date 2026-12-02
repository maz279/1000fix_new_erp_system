# ruff: noqa: F811 - pytest fixtures imported from the suites that define them
# ERP readiness integration (30 Nov 2026), item 5: the M20 workspace API.
#
# fin D5: a bank-transfer receipt posts to the bank journal it landed in, and is
#   refused at confirm when the company keeps several and none is named. The
#   workspace capture (/p03/ar/receipt/create) dropped the bank journal, so a
#   receipt captured on the screen could never be confirmed in a multi-bank
#   company. It now passes bank_journal_id.
# fin D3/D11: the live ageing grid (/p03/ar/aging, aging_live_rows) is the AR
#   sub-ledger (ar_open_items): unapplied receipts / advances and credit
#   balances appear (negative), so it totals to the AR control, and a take-on
#   without a legacy due date stands in the "takeon" bucket.
import types

import pytest
from odoo.addons.cd_billing_engine.tests.test_a08_m20_controls import (  # noqa: F401
    as_,
    c,
    c_raw,
)
from odoo.addons.cd_billing_engine.tests.test_erprdy_fin_ar import _ar_book, _gl
from odoo.addons.cd_p03_portal.controllers import p03_ar_api
from odoo.exceptions import AccessError

pytestmark = [pytest.mark.financial]

BUCKETS = ("current", "d1_30", "d31_60", "d61_90", "d90_plus", "takeon")


def _endpoint(name):
    f = getattr(p03_ar_api.P03ArApiController, name)
    return getattr(f, "original_endpoint", f)


@pytest.fixture
def ar(c):
    old = getattr(p03_ar_api, "request", None)
    holder = types.SimpleNamespace(env=None)
    p03_ar_api.request = holder
    ctl = p03_ar_api.P03ArApiController()

    def call(user, name, **kw):
        holder.env = as_(c, user)
        return _endpoint(name)(ctl, **kw)

    try:
        yield call
    finally:
        p03_ar_api.request = old


def _two_banks(c):
    Account = c.env["account.account"].with_company(c.company)
    banks = []
    for code in ("102011", "102012"):
        acc = Account.create(
            {
                "name": "Bank %s" % code,
                "code": code,
                "account_type": "asset_cash",
                "company_ids": [(6, 0, c.company.ids)],
            }
        )
        banks.append(
            c.env["account.journal"].create(
                {
                    "name": "Bank %s" % code,
                    "code": "K%s" % code[-2:],
                    "type": "bank",
                    "company_id": c.company.id,
                    "default_account_id": acc.id,
                }
            )
        )
    return banks


def test_a_captured_bank_transfer_posts_to_the_named_bank(c, ar):
    banks = _two_banks(c)
    res = ar(
        c.acct,
        "ar_receipt_create",
        customer_id=c.customer.id,
        amount=900,
        method="bank_transfer",
        reference="TRX-INT-5",
        bank_journal_id=banks[1].id,
    )
    assert res["success"], res
    receipt = c.env["fix.ar.receipt"].browse(res["receipt_id"])
    assert receipt.bank_journal_id == banks[1]
    receipt.with_user(c.acct).action_confirm()
    debit = receipt.posted_move_id.line_ids.filtered(lambda ln: ln.debit)
    assert debit.account_id == banks[1].default_account_id


def test_a_captured_bank_transfer_without_the_bank_is_refused_at_confirm(c, ar):
    _two_banks(c)
    res = ar(
        c.acct,
        "ar_receipt_create",
        customer_id=c.customer.id,
        amount=900,
        method="bank_transfer",
        reference="TRX-INT-5B",
    )
    assert res["success"], res
    receipt = c.env["fix.ar.receipt"].browse(res["receipt_id"])
    confirm = ar(c.acct, "ar_receipt_confirm", receipt_id=receipt.id)
    assert confirm["success"] is False and "name the bank account" in confirm["error"]
    assert receipt.state == "draft"


def test_the_live_ageing_grid_is_the_ar_control(c, ar):
    _ar_book(c)
    control = _gl(c, c.acc["ar"])
    out = ar(c.acct, "ar_aging")
    rows = [r for r in out["live"] if r["customer"] == c.customer.name]
    assert len(rows) == 1
    row = rows[0]
    assert set(BUCKETS) <= set(row)
    # 11,500 - 5,000 still due (6,500 on the invoices alone, all the old grid
    # showed); the 2,000 advance and the 1,150 credit balance count against
    # it, exactly as the AR control does
    assert round(sum(row[b] for b in BUCKETS), 2) == control == 3350.0


def test_the_live_ageing_grid_hides_gl_items_from_non_finance_and_others(c, ar):
    _ar_book(c)
    # the billing clerk reads invoices but not GL lines: no unapplied receipts
    if not as_(c, c.billing)["account.move.line"].has_access("read"):
        rows = ar(c.billing, "ar_aging")["live"]
        row = next(r for r in rows if r["customer"] == c.customer.name)
        assert round(sum(row[b] for b in BUCKETS), 2) == 6500.0 - 1150.0
    # a plain employee reads no other customer's receivables (fin D9); since
    # the ACL wave he holds no AR row at all and the ageing is refused outright
    with pytest.raises(AccessError):
        ar(c.plain, "ar_aging")
