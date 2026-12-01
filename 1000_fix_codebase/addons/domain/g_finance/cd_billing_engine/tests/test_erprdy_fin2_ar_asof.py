# ERP readiness round-2 finance journey (1 Dec 2026), N2 (P1): the AR proof
# and the ageing "as of" a past day used TODAY's residuals.
#
# ar_open_items filtered documents by their date but read the current
# invoice residual and receipt unapplied amount, so a receipt applied, a
# credit note issued or a take-on line settled AFTER the day changed that
# day's sub-ledger, while the GL as of the day did not move. The November
# close then refused on a variance the December documents created.
#
# The tests book a day-before position, settle it today, and prove the
# day-before AR proof still holds: AR control = sub-ledger = ageing =
# snapshot, through the same functions the close readiness calls.
# ruff: noqa: F811  (fixtures are imported and used as parameters)
from datetime import timedelta

import pytest
from odoo.addons.cd_billing_engine.tests.test_a08_m20_controls import (  # noqa: F401 (fixture)
    as_,
    c,
    c_raw,
    cn,
    inv,
    rcpt,
)

pytestmark = [pytest.mark.financial]


def _gl(c, account, as_of=None):
    domain = [
        ("company_id", "=", c.company.id),
        ("account_id", "=", account.id),
        ("parent_state", "=", "posted"),
    ]
    if as_of:
        domain.append(("date", "<=", as_of))
    return round(sum(c.env["account.move.line"].search(domain).mapped("balance")), 2)


def _subledger(c, as_of):
    return c.env["fix.ar.invoice"]._fix_ar_subledger(c.company, as_of=as_of)


def _ageing_total(c, as_of):
    from odoo.addons.cd_billing_engine.models.fix_ar_engine import ar_ageing_by_customer

    return round(
        sum(
            v
            for buckets in ar_ageing_by_customer(c.env, c.company, as_of).values()
            for v in buckets.values()
        ),
        2,
    )


def _ar_proof_row(c, as_of):
    from odoo.addons.cd_gl_ext.models.fix_gl_recon import subledger_reconciliation_rows

    # the close resolves the AR control by its parameter: name this company's
    # (the default role code; the setting rolls back with the test)
    c.env["ir.config_parameter"].sudo().set_param(
        "cd_billing_engine.account_code.ar", c.acc["ar"].code
    )
    rows = subledger_reconciliation_rows(c.env, c.company, as_of)
    return next(r for r in rows if r["label"].startswith("AR"))


def _post(c, journal, day, lines):
    move = c.env["account.move"].create(
        {
            "journal_id": journal.id,
            "date": day,
            "move_type": "entry",
            "line_ids": [(0, 0, vals) for vals in lines],
        }
    )
    move.action_post()
    return move


@pytest.fixture
def book(c):
    """Yesterday: an invoice of 11,500, a 3,000 advance and a 500 take-on.
    Today: the advance and a new 4,000 receipt are applied to the invoice, a
    1,150 credit note is issued on it, and 200 settles part of the take-on."""
    from odoo.addons.cd_billing_engine.models.fix_ar_engine import _dhaka_today
    from odoo.addons.cd_gl_ext.models.fix_ledger_takeon import TAKEON_JOURNAL_CODE

    today = _dhaka_today()
    d0 = today - timedelta(days=1)
    ar = c.acc["ar"]
    i1 = inv(c, taxable=10000.0, when=d0)
    r1 = rcpt(c, c.acct, 3000.0, receipt_date=d0)
    mig = c.env["account.journal"].create(
        {
            "name": "Take-on",
            "code": TAKEON_JOURNAL_CODE,
            "type": "general",
            "company_id": c.company.id,
            # not the first general journal: AR postings must not land on it
            "sequence": 99,
        }
    )
    equity = (
        c.env["account.account"]
        .with_company(c.company)
        .create(
            {
                "name": "Opening equity",
                "code": "390001",
                "account_type": "equity",
                "company_ids": [(6, 0, c.company.ids)],
            }
        )
    )
    opening = _post(
        c,
        mig,
        d0,
        [
            {"account_id": ar.id, "partner_id": c.customer.id, "debit": 500.0, "date_maturity": d0},
            {"account_id": equity.id, "credit": 500.0},
        ],
    )
    before = {
        "control": _gl(c, ar, d0),
        "parts": _subledger(c, d0),
        "ageing": _ageing_total(c, d0),
    }
    # ---- today: everything below settles yesterday's items
    as_(c, c.acct)["fix.ar.allocation"].create(
        {"receipt_id": r1.id, "invoice_id": i1.id, "amount": 3000.0}
    )
    r2 = rcpt(c, c.acct, 4000.0)
    as_(c, c.acct)["fix.ar.allocation"].create(
        {"receipt_id": r2.id, "invoice_id": i1.id, "amount": 4000.0}
    )
    note = cn(c, c.acct, i1, 1150.0)
    note.action_submit()
    note.with_user(c.acct2).action_approve()
    note.action_issue()
    settle = _post(
        c,
        c.journal,
        today,
        [
            {"account_id": c.acc["bank"].id, "debit": 200.0},
            {"account_id": ar.id, "partner_id": c.customer.id, "credit": 200.0},
        ],
    )
    takeon_line = opening.line_ids.filtered(lambda ln: ln.account_id == ar)
    (takeon_line | settle.line_ids.filtered(lambda ln: ln.account_id == ar)).reconcile()
    assert takeon_line.amount_residual == 300.0
    assert i1.amount_residual == 3350.0 and r1.unapplied_amount == 0.0
    return d0, today, before, i1


def test_n2_past_ar_proof_ignores_later_settlements(book, c):
    d0, today, before, i1 = book
    # yesterday's position, as booked yesterday
    assert before["control"] == 9000.0  # 11,500 - 3,000 + 500
    assert round(sum(before["parts"].values()), 2) == before["control"]
    # ... is still yesterday's position after today's settlements
    parts = _subledger(c, d0)
    assert parts == before["parts"]
    assert parts["open_invoices"] == 11500.0
    assert parts["unapplied_receipts"] == -3000.0
    assert parts["takeon_open"] == 500.0
    assert _gl(c, c.acc["ar"], d0) == 9000.0
    assert round(sum(parts.values()), 2) == 9000.0
    assert _ageing_total(c, d0) == 9000.0 == before["ageing"]
    snap = as_(c, c.acct)["fix.ar.aging.snapshot"].create(
        {"company_id": c.company.id, "as_of_date": d0}
    )
    snap.action_capture()
    assert round(snap.total_open, 2) == 9000.0
    # the proof the close readiness runs: no variance yesterday
    row = _ar_proof_row(c, d0)
    assert row["control"] == row["subledger"] == 9000.0 and row["variance"] == 0.0


def test_n2_todays_ar_proof_counts_todays_settlements(book, c):
    d0, today, before, i1 = book
    control = _gl(c, c.acc["ar"], today)
    # 11,500 - 3,000 - 4,000 - 1,150 + 500 - 200
    assert control == 3650.0
    for as_of in (today, None):
        parts = _subledger(c, as_of)
        assert parts["open_invoices"] == 3350.0
        assert parts["unapplied_receipts"] == 0.0
        assert parts["takeon_open"] == 300.0
        assert round(sum(parts.values()), 2) == control
    assert _ageing_total(c, today) == control
    row = _ar_proof_row(c, today)
    assert row["variance"] == 0.0
    # the invoice's own residual helpers agree
    assert round(i1._raw_residual_as_of(d0), 2) == 11500.0
    assert round(i1._raw_residual_as_of(today), 2) == round(i1._raw_residual(), 2) == 3350.0
