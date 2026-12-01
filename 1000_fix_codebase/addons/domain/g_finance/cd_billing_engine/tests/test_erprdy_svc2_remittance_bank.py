# ruff: noqa: F811 (the remit fixture is imported, and named as test parameters)
"""ERP readiness round 2 (1 Dec 2026), N2: an OEM warranty remittance is booked
from the claim on a company that keeps several bank accounts.

The round-2 journey recorded the brand's money on an approved claim and the
booking was refused: the remittance receipt is a bank transfer, a bank
transfer posts to the ONE bank journal it landed in (D5), and the claim never
asked which. The Claim Decision Officer now names the receiving bank journal
(required when the company keeps more than one), on the claim's Record Bank
Receipt action, on the M09 screen and on a brand-remittance batch; it is kept
on the claim, so a remittance recorded before the OEM invoice is issued is
booked into that bank when finance issues it. ``odoo_env`` rolls back.
"""

import types

import pytest
from odoo.addons.cd_billing_engine.tests.test_a02_warranty_remittance_ar import (  # noqa: F401
    remit,
)
from odoo.exceptions import AccessError, UserError


def _bank(env, company, code):
    account = env["account.account"].create(
        {
            "code": "SVB%s" % code,
            "name": "SVC2 Bank %s" % code,
            "account_type": "asset_cash",
            "company_ids": [(6, 0, company.ids)],
        }
    )
    return env["account.journal"].create(
        {
            "name": "SVC2 Bank %s" % code,
            "code": code,
            "type": "bank",
            "company_id": company.id,
            "default_account_id": account.id,
        }
    )


@pytest.fixture
def banks(remit):
    w = remit
    env = w.env
    company = w.claim.company_id
    # the company keeps several bank accounts, as fix_real does
    w.bank_a = _bank(env, company, "SVBA")
    w.bank_b = _bank(env, company, "SVBB")
    return w


@pytest.fixture
def p03(banks):
    import odoo.addons.cd_p03_portal.controllers.p03_generic_api as g

    ctl = g.P03GenericApiController()
    f = g.P03GenericApiController.model_action
    endpoint = getattr(f, "original_endpoint", f)
    old = getattr(g, "request", None)

    def action(user, **kw):
        g.request = types.SimpleNamespace(env=banks.env(user=user.id))
        return endpoint(ctl, **kw)

    try:
        yield action
    finally:
        g.request = old


def _debit_account(receipt):
    move = receipt.posted_move_id
    return move.line_ids.filtered(lambda line: line.debit > 0).account_id if move else None


def test_without_the_bank_the_remittance_is_refused_and_nothing_is_recorded(banks):
    w = banks
    w.invoice.sudo().action_issue()
    claim = w.claim.with_user(w.officer)
    with pytest.raises(UserError, match="name the bank account it landed in") as err:
        claim.action_record_remittance(w.claim.approved_amount, "BANK-NONE")
    # the refusal lists each bank account with the id to type
    assert "%s = %s" % (w.bank_a.id, w.bank_a.name) in str(err.value)
    assert "%s = %s" % (w.bank_b.id, w.bank_b.name) in str(err.value)
    w.claim.invalidate_recordset()
    assert not w.claim.remittance_amount and w.claim.state != "remitted"
    assert not w.claim.remittance_receipt_ids


def test_the_named_bank_receives_the_remittance(banks):
    w = banks
    w.invoice.sudo().action_issue()
    w.claim.with_user(w.officer).action_record_remittance(
        w.claim.approved_amount, "BANK-B", bank_journal_id=w.bank_b.id
    )
    (receipt,) = w.claim.remittance_receipt_ids
    assert receipt.state == "confirmed" and receipt.bank_journal_id == w.bank_b
    assert w.claim.remittance_bank_journal_id == w.bank_b
    debit = _debit_account(receipt)
    if debit is not None:
        assert debit == w.bank_b.default_account_id
    w.invoice.invalidate_recordset()
    assert w.invoice.state == "paid"
    assert w.claim.state == "remitted"


def test_a_bank_that_is_not_the_companys_is_refused(banks):
    w = banks
    other = w.env["res.company"].create({"name": "SVC2 Other Co"})
    foreign = _bank(w.env, other, "SVBX")
    with pytest.raises(UserError, match="is not a bank account of"):
        w.claim.with_user(w.officer).action_record_remittance(
            w.claim.approved_amount, "BANK-X", bank_journal_id=foreign.id
        )


def test_only_a_claim_decision_officer_records_or_books_it(banks):
    w = banks
    with pytest.raises(AccessError):
        w.claim.with_user(w.clerk).action_record_remittance(
            w.claim.approved_amount, "BANK-CLERK", bank_journal_id=w.bank_a.id
        )
    with pytest.raises(AccessError):
        w.claim.with_user(w.clerk).action_book_remittance(bank_journal_id=w.bank_a.id)


def test_recorded_before_the_invoice_is_issued_it_is_booked_into_its_bank(banks):
    w = banks
    assert w.invoice.state == "draft"
    w.claim.with_user(w.officer).action_record_remittance(
        w.claim.approved_amount, "BANK-EARLY-A", bank_journal_id=w.bank_a.id
    )
    assert not w.claim.remittance_receipt_ids  # nothing to collect against yet
    w.invoice.sudo().action_issue()
    w.invoice.invalidate_recordset()
    (receipt,) = w.claim.remittance_receipt_ids
    assert receipt.bank_journal_id == w.bank_a and receipt.reference == "BANK-EARLY-A"
    assert w.invoice.state == "paid"


def test_a_remittance_waiting_without_its_bank_never_blocks_the_invoice(banks):
    """A remittance recorded before the bank was asked for (no bank kept on
    the claim): the invoice is still issued, the claim says the money is not
    on AR, and Book Remittance names the bank and books it."""
    w = banks
    w.claim.with_user(w.officer).action_record_remittance(
        w.claim.approved_amount, "BANK-LEGACY", bank_journal_id=w.bank_a.id
    )
    w.claim._guarded().write({"remittance_bank_journal_id": False})
    w.invoice.sudo().action_issue()
    w.invoice.invalidate_recordset()
    assert w.invoice.state == "issued"
    assert not w.claim.remittance_receipt_ids
    assert "not on AR" in (w.claim.message_ids[:1].body or "")
    w.claim.with_user(w.officer).action_book_remittance(bank_journal_id=w.bank_b.id)
    (receipt,) = w.claim.remittance_receipt_ids
    assert receipt.bank_journal_id == w.bank_b
    w.invoice.invalidate_recordset()
    assert w.invoice.state == "paid"


def test_the_m09_record_bank_receipt_action_takes_the_bank(banks, p03):
    w = banks
    w.invoice.sudo().action_issue()
    common = {"model": "fix.warranty.claim", "ids": [w.claim.id]}
    # blank (the screen sends 0): refused with the accounts to choose from
    res = p03(
        w.officer,
        method="action_record_remittance",
        kwargs={"amount": w.claim.approved_amount, "bank_ref": "BANK-SCR", "bank_journal_id": 0},
        **common,
    )
    assert not res["success"] and "name the bank account it landed in" in res["error"]
    assert w.bank_a.name in res["error"] and w.bank_b.name in res["error"]
    res = p03(
        w.officer,
        method="action_record_remittance",
        kwargs={
            "amount": w.claim.approved_amount,
            "bank_ref": "BANK-SCR",
            "bank_journal_id": w.bank_b.id,
        },
        **common,
    )
    assert res["success"], res
    w.claim.invalidate_recordset()
    (receipt,) = w.claim.remittance_receipt_ids
    assert receipt.bank_journal_id == w.bank_b
    # Book Remittance is on the screen too (nothing left to book here)
    res = p03(
        w.officer,
        method="action_book_remittance",
        kwargs={"bank_journal_id": w.bank_b.id},
        **common,
    )
    assert not res["success"] and "no remittance waiting" in res["error"]


def test_a_brand_remittance_batch_books_into_its_bank(banks):
    w = banks
    w.invoice.sudo().action_issue()
    batch = (
        w.env["fix.brand.remittance"]
        .with_user(w.clerk)
        .create(
            {
                "brand_id": w.claim.brand_id.id,
                "bank_ref": "BRM-BANK-A",
                "total_amount": w.claim.approved_amount,
                "bank_journal_id": w.bank_a.id,
                "line_ids": [(0, 0, {"claim_id": w.claim.id, "amount": w.claim.approved_amount})],
            }
        )
    )
    batch.with_user(w.officer).action_match()
    (receipt,) = w.claim.remittance_receipt_ids
    assert receipt.bank_journal_id == w.bank_a
    w.invoice.invalidate_recordset()
    assert w.invoice.state == "paid"
