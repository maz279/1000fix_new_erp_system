# ERP readiness round-2 finance journey (1 Dec 2026), N1 (P1): a customer
# bank-transfer receipt (D5) was never matched by its statement credit.
#
# The receipt matcher found the receipt, but matched_receipt_id was missing
# from _MATCH_DOCS: the "matched without the document" integrity check then
# refused the write, and because that write sat OUTSIDE the per-line
# savepoint the refusal aborted the whole company-wide auto-match run. The
# manual match refused with "Pick exactly one document".
#
# These tests run auto_match and the manual match end to end, as the
# accountant, and prove one refused line no longer stops the others.
# ruff: noqa: F811  (fixtures are imported and used as parameters)
import pytest
from odoo.addons.cd_billing_engine.tests.test_a08_m20_controls import (  # noqa: F401 (fixture)
    as_,
    c,
    c_raw,
    rcpt,
)
from odoo.exceptions import AccessError, UserError, ValidationError

pytestmark = [pytest.mark.financial]


@pytest.fixture
def bank(c):
    acc = (
        c.env["account.account"]
        .with_company(c.company)
        .create(
            {
                "name": "N1 Bank",
                "code": "102071",
                "account_type": "asset_cash",
                "company_ids": [(6, 0, c.company.ids)],
            }
        )
    )
    return c.env["account.journal"].create(
        {
            "name": "N1 Bank",
            "code": "N1B",
            "type": "bank",
            "company_id": c.company.id,
            "default_account_id": acc.id,
        }
    )


def _line(c, bank, amount, reference, n):
    """An imported line, browsed back WITHOUT the guard token of its import."""
    line = (
        c.env["fix.bank.statement.line"]
        ._guarded()
        .create(
            {
                "company_id": c.company.id,
                "journal_id": bank.id,
                "date": "2026-11-20",
                "amount": amount,
                "reference": reference,
                "narration": "customer transfer %s" % reference,
                "statement_file_hash": "n1-%s" % c.tag,
                "line_hash": "n1-line-%s-%s" % (c.tag, n),
            }
        )
    )
    return c.env["fix.bank.statement.line"].browse(line.id)


def _transfer(c, bank, amount, reference):
    return rcpt(
        c, c.acct, amount, method="bank_transfer", bank_journal_id=bank.id, reference=reference
    )


def test_n1_auto_match_confirms_customer_receipts_by_their_credit(c, bank):
    r1 = _transfer(c, bank, 10000.0, "BEFTN-N1-1")
    r2 = _transfer(c, bank, 30000.0, "BEFTN-N1-2")
    l1 = _line(c, bank, 10000.0, "BEFTN-N1-1", 1)
    l2 = _line(c, bank, 30000.0, "BEFTN-N1-2", 2)
    # D5: the receipts sit on the receiving bank's own journal and account
    for receipt in (r1, r2):
        assert receipt.posted_move_id.journal_id == bank
        assert receipt.account_id == bank.default_account_id
    Line = as_(c, c.acct)["fix.bank.statement.line"]
    assert Line.auto_match() == 2
    for line, receipt in ((l1, r1), (l2, r2)):
        line.invalidate_recordset()
        assert line.match_state == "auto"
        assert line.matched_kind == "receipt"
        assert line.matched_receipt_id == receipt
    # matched lines no longer block the period close
    blockers = c.env["fix.bank.statement.line"]._fix_reconciliation_blockers(c.company, l1.date)
    assert not (blockers & (l1 | l2))


def test_n1_one_refused_line_does_not_abort_the_run(c, bank, monkeypatch):
    """A matcher that yields a match the integrity check refuses rolls back
    that line alone; the other line is still matched and the check stays."""
    r1 = _transfer(c, bank, 10000.0, "BEFTN-N1-OK")
    good = _line(c, bank, 10000.0, "BEFTN-N1-OK", 1)
    bad = _line(c, bank, 777.0, "NO-DOC", 2)
    Line = as_(c, c.acct)["fix.bank.statement.line"]
    cls = type(Line)
    original = cls._match_gateway

    def broken(self):
        if self.reference == "NO-DOC":
            # "matched" to nothing: the integrity check refuses this write
            return {"matched_kind": "gateway", "matched_invoice_ref": "ghost"}
        return original(self)

    monkeypatch.setattr(cls, "_match_gateway", broken)
    assert Line.auto_match() == 1
    good.invalidate_recordset()
    bad.invalidate_recordset()
    assert good.match_state == "auto" and good.matched_receipt_id == r1
    assert bad.match_state == "unmatched" and not bad.matched_kind
    # the integrity check itself is kept
    with pytest.raises(ValidationError, match="without the document"):
        bad._guarded().write({"match_state": "auto", "matched_kind": "gateway"})


def test_n1_manual_match_confirms_a_customer_receipt(c, bank):
    r = _transfer(c, bank, 12500.0, "BEFTN-N1-M")
    # the credit names nothing the matcher can use: a human pairs it
    line = _line(c, bank, 12500.0, "UNNAMED", 1)
    Line = as_(c, c.acct)["fix.bank.statement.line"]
    assert Line.auto_match() == 0
    mine = line.with_user(c.acct)
    mine.write({"matched_receipt_id": r.id})
    assert mine.action_confirm_manual_match() is True
    line.invalidate_recordset()
    assert line.match_state == "manual"
    assert line.matched_kind == "receipt"
    assert line.matched_receipt_id == r
    assert line.matched_by_id == c.acct
    # matched: the document is pinned
    with pytest.raises(UserError, match="is matched"):
        mine.write({"matched_receipt_id": False})


def test_n1_manual_receipt_match_keeps_the_rules(c, bank):
    r = _transfer(c, bank, 5000.0, "BEFTN-N1-R")
    wrong_amount = _line(c, bank, 4999.0, "W1", 1)
    debit = _line(c, bank, -5000.0, "W2", 2)
    first = _line(c, bank, 5000.0, "W3", 3)
    second = _line(c, bank, 5000.0, "W4", 4)
    for line, why in ((wrong_amount, "Amounts differ"), (debit, "Amounts differ|CREDIT")):
        mine = line.with_user(c.acct)
        mine.write({"matched_receipt_id": r.id})
        with pytest.raises(UserError, match=why):
            mine.action_confirm_manual_match()
    first.with_user(c.acct).write({"matched_receipt_id": r.id})
    first.with_user(c.acct).action_confirm_manual_match()
    mine = second.with_user(c.acct)
    mine.write({"matched_receipt_id": r.id})
    with pytest.raises(UserError, match="already confirmed"):
        mine.action_confirm_manual_match()
    # a plain employee cannot match at all
    with pytest.raises((AccessError, UserError)):
        second.with_user(c.plain).action_confirm_manual_match()
