# ERP readiness wave (30 Nov 2026), fin stream D12 / D13 (P3).
#
# D12: the cash flow statement showed take-on (legacy MIG journal) entries as
#      the period's flows; they are the opening position.
# D13: the close-evidence list named models that do not exist.
from datetime import date

import pytest

pytestmark = [pytest.mark.financial]


@pytest.fixture
def k(odoo_env):
    company = odoo_env["res.company"].create({"name": "D12 Cash Co"})
    env = odoo_env(context=dict(odoo_env.context, allowed_company_ids=company.ids))
    Account = env["account.account"].with_company(company)

    def acc(code, kind):
        return Account.create(
            {
                "name": "D12 %s" % code,
                "code": code,
                "account_type": kind,
                "company_ids": [(6, 0, company.ids)],
            }
        )

    cash, equity, income = (
        acc("101990", "asset_cash"),
        acc("301990", "equity"),
        acc("401990", "income"),
    )
    Journal = env["account.journal"]
    mig = Journal.create(
        {"name": "Take-on", "code": "MIG", "type": "general", "company_id": company.id}
    )
    misc = Journal.create(
        {"name": "Misc", "code": "D12M", "type": "general", "company_id": company.id}
    )
    return env, company, cash, equity, income, mig, misc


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


def test_d12_takeon_is_opening_not_a_flow(k):
    from odoo.addons.cd_gl_ext.models.fix_fiscal_year_ext import compute_cash_flow

    env, company, cash, equity, income, mig, misc = k
    _post(env, mig, date(2026, 11, 8), [(cash, 5000.0, 0.0), (equity, 0.0, 5000.0)])
    _post(env, misc, date(2026, 11, 20), [(cash, 200.0, 0.0), (income, 0.0, 200.0)])
    data = compute_cash_flow(env, company, date(2026, 11, 1), date(2026, 11, 30))
    flows = {c["category"]: c["amount"] for c in data["categories"]}
    assert flows == {"Operating Activities": 200.0}, flows
    assert data["takeon_in_window"] == 5000.0
    assert data["opening_cash"] == 5000.0 and data["closing_cash"] == 5200.0


def test_d13_close_evidence_models_all_exist(odoo_env):
    from odoo.addons.cd_gl_ext.models.fix_gl_ext import EVIDENCE_MODELS

    missing = [m for m in EVIDENCE_MODELS if m not in odoo_env]
    assert not missing, "evidence list names models that do not exist: %s" % missing
    assert "fix.asset.depreciation.run" in EVIDENCE_MODELS


def test_partner_ledger_grouped_totals_match_the_lines(k):
    """Platform finding (slow M19 partner ledger): the per-partner figures,
    now one grouped read each, equal the line-by-line sums."""
    import odoo.addons.cd_p03_portal.controllers.a08.m19 as m19

    env, company, cash, equity, income, mig, misc = k
    recv = (
        env["account.account"]
        .with_company(company)
        .create(
            {
                "name": "D12 Receivable",
                "code": "121990",
                "account_type": "asset_receivable",
                "reconcile": True,
                "company_ids": [(6, 0, company.ids)],
            }
        )
    )
    a = env["res.partner"].create({"name": "PL Partner A"})
    b = env["res.partner"].create({"name": "PL Partner B"})
    for day, partner, amount in (
        (date(2026, 10, 5), a, 1000.0),
        (date(2026, 11, 3), a, 250.0),
        (date(2026, 11, 9), b, 400.0),
        (date(2026, 11, 20), a, -300.0),
    ):
        debit, credit = (amount, 0.0) if amount > 0 else (0.0, -amount)
        move = env["account.move"].create(
            {
                "journal_id": misc.id,
                "date": day,
                "move_type": "entry",
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "account_id": recv.id,
                            "partner_id": partner.id,
                            "debit": debit,
                            "credit": credit,
                        },
                    ),
                    (0, 0, {"account_id": income.id, "debit": credit, "credit": debit}),
                ],
            }
        )
        move.action_post()
    pack = m19.partner_ledger(env, date_from="2026-11-01", date_to="2026-11-30")
    rows = {
        r["partner"]: r for r in pack["rows"] if r["partner"] in ("PL Partner A", "PL Partner B")
    }
    assert rows["PL Partner A"]["opening"] == 1000.0
    assert (rows["PL Partner A"]["debit"], rows["PL Partner A"]["credit"]) == (250.0, 300.0)
    assert rows["PL Partner A"]["closing"] == 950.0
    assert (rows["PL Partner B"]["opening"], rows["PL Partner B"]["closing"]) == (0.0, 400.0)
    lines = env["account.move.line"].search(
        [("account_id", "=", recv.id), ("parent_state", "=", "posted")]
    )
    for partner in (a, b):
        mine = lines.filtered(lambda ln, p=partner: ln.partner_id == p)
        assert rows[partner.name]["closing"] == round(sum(mine.mapped("balance")), 2)
