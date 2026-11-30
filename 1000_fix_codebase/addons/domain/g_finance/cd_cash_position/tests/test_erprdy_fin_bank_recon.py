# ERP readiness wave (30 Nov 2026), fin stream D6 (P2) and D5 (cash position).
#
# D6: the bank reconciliation listed the take-on opening balance (legacy MIG
#     journal) as an outstanding book item: the whole opening looked
#     unreconciled.
# D5: the cash position counted journal accounts only and missed the receipt
#     clearing accounts (bank / cash in hand / MFS) money sits on.
from datetime import date

import pytest

pytestmark = [pytest.mark.financial]


@pytest.fixture
def k(odoo_env):
    company = odoo_env["res.company"].create({"name": "D6 Bank Co"})
    env = odoo_env(context=dict(odoo_env.context, allowed_company_ids=company.ids))
    Account = env["account.account"].with_company(company)

    def acc(code, kind):
        return Account.create(
            {
                "name": "D6 %s" % code,
                "code": code,
                "account_type": kind,
                "company_ids": [(6, 0, company.ids)],
            }
        )

    bank_acc, equity, income = (
        acc("102990", "asset_cash"),
        acc("302990", "equity"),
        acc("402990", "income"),
    )
    Journal = env["account.journal"]
    bank = Journal.create(
        {
            "name": "D6 Bank",
            "code": "D6B",
            "type": "bank",
            "company_id": company.id,
            "default_account_id": bank_acc.id,
        }
    )
    mig = Journal.create(
        {"name": "Take-on", "code": "MIG", "type": "general", "company_id": company.id}
    )
    misc = Journal.create(
        {"name": "Misc", "code": "D6M", "type": "general", "company_id": company.id}
    )
    return env, company, bank, bank_acc, equity, income, mig, misc


def _post(env, journal, day, lines):
    move = env["account.move"].create(
        {
            "journal_id": journal.id,
            "date": day,
            "move_type": "entry",
            "line_ids": [
                (0, 0, {"account_id": a.id, "debit": d, "credit": c}) for a, d, c in lines
            ],
        }
    )
    move.action_post()
    return move


def test_d6_takeon_opening_is_not_an_outstanding_item(k):
    env, company, bank, bank_acc, equity, income, mig, misc = k
    _post(env, mig, date(2026, 11, 8), [(bank_acc, 50000.0, 0.0), (equity, 0.0, 50000.0)])
    live = _post(env, misc, date(2026, 11, 20), [(bank_acc, 300.0, 0.0), (income, 0.0, 300.0)])
    rec = (
        env["fix.bank.reconciliation"]
        .sudo()
        .create({"company_id": company.id, "journal_id": bank.id, "period": "2026-11"})
    )
    items = rec._fix_items()
    book = [i for i in items if i["kind"] == "book_item"]
    assert [i["amount"] for i in book] == [300.0], book
    assert all(live.name in i["reference"] or i["amount"] == 300.0 for i in book)


def test_d5_cash_position_counts_the_receipt_clearing_accounts(k):
    from odoo.addons.cd_cash_position.models.treasury_reports import liquid_position

    env, company, bank, bank_acc, equity, income, mig, misc = k
    Account = env["account.account"].with_company(company)
    clearing = Account.create(
        {
            "name": "D5 MFS clearing",
            "code": "102991",
            "account_type": "asset_current",
            "company_ids": [(6, 0, company.ids)],
        }
    )
    env["ir.config_parameter"].sudo().set_param(
        "cd_billing_engine.account_code.channel_mfs", "102991"
    )
    _post(env, misc, date(2026, 11, 20), [(bank_acc, 300.0, 0.0), (income, 0.0, 300.0)])
    _post(env, misc, date(2026, 11, 21), [(clearing, 450.0, 0.0), (income, 0.0, 450.0)])
    bank_gl, *_rest = liquid_position(env, company, date(2026, 11, 30))
    assert bank_gl == 750.0, "the MFS clearing balance was left out of the cash position"
