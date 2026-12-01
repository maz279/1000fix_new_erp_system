# ERP readiness wave (30 Nov 2026), fin stream: the AR sub-ledger and its
# postings, on a fresh company with its own chart (the c fixture of the M20
# control suite), so every GL figure below is this test's own.
#
#   D3  the AR proof and the ageing count unapplied receipts / advances and
#       the credit balance a credit note on a paid invoice leaves: AR control
#       = sub-ledger = ageing total.
#   D11 take-on with no legacy due date has its own bucket; with one, it ages.
#   D5  a bank-transfer receipt debits the receiving bank journal's account and
#       the statement credit matches it.
#   D9  a basic employee reads only the AR records they raised.
#   service audit D3: credit notes post on their own journal (CRN).
#   service audit D7: parts revenue on its own account; no 0.00 VAT line; no
#       Mushak 6.3 on a 0-VAT OEM warranty reimbursement.
# ruff: noqa: F811  (fixtures are imported and used as parameters)
import pytest
from odoo.addons.cd_billing_engine.tests.test_a08_m20_controls import (  # noqa: F401 (fixture)
    as_,
    c,
    c_raw,
    cn,
    inv,
    rcpt,
)
from odoo.exceptions import AccessError, UserError

pytestmark = [pytest.mark.financial]


def _gl(c, account):
    lines = c.env["account.move.line"].search(
        [
            ("company_id", "=", c.company.id),
            ("account_id", "=", account.id),
            ("parent_state", "=", "posted"),
        ]
    )
    return round(sum(lines.mapped("balance")), 2)


def _allocate(c, receipt, invoice, amount):
    as_(c, c.acct)["fix.ar.allocation"].create(
        {"receipt_id": receipt.id, "invoice_id": invoice.id, "amount": amount}
    )


def _ar_book(c):
    """An invoice part paid, an advance with no invoice, and a paid invoice
    then credited (the customer's credit balance)."""
    i1 = inv(c, taxable=10000.0)  # 11,500 with VAT
    r1 = rcpt(c, c.acct, 5000.0)
    _allocate(c, r1, i1, 5000.0)
    rcpt(c, c.acct, 2000.0)  # advance, unapplied
    i2 = inv(c, taxable=2000.0)  # 2,300
    r2 = rcpt(c, c.acct, 2300.0)
    _allocate(c, r2, i2, 2300.0)
    note = cn(c, c.acct, i2, 1150.0)
    note.action_submit()
    note.with_user(c.acct2).action_approve()
    note.action_issue()
    assert note.state == "issued" and i2.amount_residual == 0.0
    return i1, i2, note


def test_d3_subledger_and_ageing_equal_the_ar_control(c):
    from odoo.addons.cd_billing_engine.models.fix_ar_engine import ar_open_items

    _ar_book(c)
    control = _gl(c, c.acc["ar"])
    # 11,500 - 5,000 - 2,000 (advance) + (2,300 - 2,300 - 1,150) = 3,350
    assert control == 3350.0
    parts = c.env["fix.ar.invoice"]._fix_ar_subledger(c.company)
    assert parts["unapplied_receipts"] == -2000.0
    assert parts["credit_balances"] == -1150.0
    assert round(sum(parts.values()), 2) == control
    assert round(sum(i["amount"] for i in ar_open_items(c.env, c.company)), 2) == control
    snap = as_(c, c.acct)["fix.ar.aging.snapshot"].create({"company_id": c.company.id})
    snap.action_capture()
    assert round(snap.total_open, 2) == control


def test_d3_workspace_ageing_total_is_the_control(c):
    import odoo.addons.cd_p03_portal.controllers.a08.m20 as m20

    _ar_book(c)
    pack = m20.ar_aging(as_(c, c.mgr))
    assert pack["totals"]["total"] == _gl(c, c.acc["ar"])
    assert "takeon" in pack["cols"]


def test_d11_takeon_without_legacy_due_date_has_its_own_bucket(c):
    from odoo.addons.cd_billing_engine.models.fix_ar_engine import (
        TAKEON_BUCKET,
        ar_ageing_by_customer,
    )

    journal = c.env["account.journal"].create(
        {"name": "Take-on", "code": "MIG", "type": "general", "company_id": c.company.id}
    )
    equity = (
        c.env["account.account"]
        .with_company(c.company)
        .create(
            {
                "name": "Opening equity",
                "code": "390000",
                "account_type": "equity",
                "company_ids": [(6, 0, c.company.ids)],
            }
        )
    )
    on = c.env["fix.ar.invoice"]._fields["invoice_date"].default(c.env["fix.ar.invoice"])
    move = c.env["account.move"].create(
        {
            "journal_id": journal.id,
            "date": on,
            "move_type": "entry",
            "line_ids": [
                (
                    0,
                    0,
                    {
                        "account_id": c.acc["ar"].id,
                        "partner_id": c.customer.id,
                        "debit": 700.0,
                        "date_maturity": on,
                    },
                ),
                (
                    0,
                    0,
                    {
                        "account_id": c.acc["ar"].id,
                        "partner_id": c.customer.id,
                        "debit": 300.0,
                        "date_maturity": on.replace(year=on.year - 1),
                    },
                ),
                (0, 0, {"account_id": equity.id, "credit": 1000.0}),
            ],
        }
    )
    move.action_post()
    ageing = ar_ageing_by_customer(c.env, c.company, on)[c.customer.id]
    assert ageing[TAKEON_BUCKET] == 700.0, "take-on with no legacy date aged as fresh"
    assert ageing["d90_plus"] == 300.0, "a legacy due date carried on the line is aged"
    assert ageing["d1_30"] == 0.0


def test_d5_bank_transfer_debits_the_receiving_bank_account(c):
    Account = c.env["account.account"].with_company(c.company)
    banks = []
    for code in ("102001", "102002"):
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
                    "code": "B%s" % code[-2:],
                    "type": "bank",
                    "company_id": c.company.id,
                    "default_account_id": acc.id,
                }
            )
        )
    with pytest.raises(UserError, match="name the bank account"):
        rcpt(c, c.acct, 900.0, method="bank_transfer")
    r = rcpt(
        c, c.acct, 900.0, method="bank_transfer", bank_journal_id=banks[1].id, reference="TRX-D5-1"
    )
    assert r.account_id == banks[1].default_account_id
    debit = r.posted_move_id.line_ids.filtered(lambda ln: ln.debit)
    assert debit.account_id == banks[1].default_account_id
    assert debit.account_id != c.acc["bank"]
    # ... on that bank's own journal, not the general one (round-2 journeys)
    assert r.posted_move_id.journal_id == banks[1]
    # the statement credit of that bank, naming the reference, confirms it
    Line = c.env["fix.bank.statement.line"]
    line = Line._guarded().create(
        {
            "company_id": c.company.id,
            "journal_id": banks[1].id,
            "date": r.receipt_date,
            "amount": 900.0,
            "reference": "TRX-D5-1",
            "narration": "customer transfer",
            "statement_file_hash": "d5-%s" % c.tag,
            "line_hash": "d5-line-%s" % c.tag,
        }
    )
    vals = line.with_company(c.company)._match_receipt(set())
    assert vals and vals["matched_receipt_id"] == r.id and vals["matched_kind"] == "receipt"


def test_d9_basic_employee_reads_only_their_own_ar_records(c):
    i = inv(c, taxable=1000.0)
    r = rcpt(c, c.acct, 500.0)
    Inv = as_(c, c.plain)["fix.ar.invoice"]
    Rcp = as_(c, c.plain)["fix.ar.receipt"]
    # owner decision 2: a basic employee holds no AR row at all - the register
    # is refused outright, not merely filtered to nothing
    with pytest.raises(AccessError):
        Inv.search([("id", "=", i.id)])
    with pytest.raises(AccessError):
        Rcp.search([("id", "=", r.id)])
    with pytest.raises(AccessError):
        Rcp.browse(r.id).read(["amount"])
    # the roles that work them still see them
    assert as_(c, c.billing)["fix.ar.invoice"].search([("id", "=", i.id)])
    assert as_(c, c.acct)["fix.ar.receipt"].search([("id", "=", r.id)])


def test_svc_d3_credit_note_posts_on_its_own_journal(c):
    i1 = inv(c, taxable=1000.0)
    note = cn(c, c.acct, i1, 115.0)
    note.action_submit()
    note.with_user(c.acct2).action_approve()
    note.action_issue()
    assert note.posted_move_id.journal_id.code == "CRN"
    assert note.posted_move_id.journal_id != i1.posted_move_id.journal_id
    i2 = inv(c, taxable=1000.0)
    # the invoice journal's numbers are the invoices' own: no gap for the note
    seq = sorted([i1.posted_move_id.name, i2.posted_move_id.name])
    assert abs(int(seq[1].split("/")[-1]) - int(seq[0].split("/")[-1])) == 1


def test_svc_d7_parts_revenue_on_its_own_account(c):
    parts_acc = (
        c.env["account.account"]
        .with_company(c.company)
        .create(
            {
                "name": "Parts Sales",
                "code": "400102",
                "account_type": "income",
                "company_ids": [(6, 0, c.company.ids)],
            }
        )
    )
    c.env["ir.config_parameter"].sudo().set_param(
        "cd_billing_engine.account_code.parts_revenue", "400102"
    )
    maker = as_(c, c.acct)["fix.ar.invoice"]
    i = maker.create_manual_invoice(
        {"customer_id": c.customer.id, "operating_unit_id": c.ou.id, "company_id": c.company.id},
        [
            {"description": "Labour", "taxable_amount": 2000.0, "line_type": "labour"},
            {"description": "Battery", "taxable_amount": 6000.0, "line_type": "part"},
        ],
        reason_code="D7",
    )
    i.with_user(c.acct2).action_issue()
    by = {ln.account_id: ln.credit for ln in i.posted_move_id.line_ids if ln.credit}
    assert by.get(parts_acc) == 6000.0
    assert by.get(c.acc["revenue"]) == 2000.0


def test_svc_d7_zero_vat_oem_reimbursement_no_vat_line_no_mushak(c):
    exempt = c.env["fix.vat.treatment"].create(
        {
            "code": "D7-OEM-EXEMPT",
            "name": "OEM warranty reimbursement",
            "treatment_type": "exempt",
            "rate": 0.0,
            "company_id": c.company.id,
        }
    )
    if exempt.state != "active":
        exempt.sudo()._guarded().write({"state": "active"})
    maker = as_(c, c.acct)["fix.ar.invoice"]
    i = maker.create_manual_invoice(
        {
            "customer_id": c.customer.id,
            "operating_unit_id": c.ou.id,
            "company_id": c.company.id,
        },
        [{"description": "OEM claim", "taxable_amount": 2600.0, "vat_treatment_id": exempt.id}],
        reason_code="D7 OEM",
    )
    # the OEM receivable the claim relay books (its source is the claim)
    i.sudo()._guarded().write({"source_model": "fix.warranty.claim", "source_id": 990001})
    assert i.vat_amount == 0.0
    i.with_user(c.acct2).action_issue()
    assert i.state == "issued"
    assert not i.mushak_id, "a 0-VAT OEM reimbursement burned a Mushak 6.3 number"
    zero = i.posted_move_id.line_ids.filtered(lambda ln: not ln.debit and not ln.credit)
    assert not zero, "a 0.00 line was posted"
    # a customer invoice with VAT keeps its 6.3
    j = inv(c, taxable=1000.0)
    assert j.mushak_id
