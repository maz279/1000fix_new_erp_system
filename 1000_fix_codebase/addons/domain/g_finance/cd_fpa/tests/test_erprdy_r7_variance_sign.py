# ruff: noqa: F811 - the shared fixture is imported by name
# ERP readiness round 7 (FIN5-3, P3): the whole budget's variance was planned -
# actual, revenue lines included, while the budget lines, the budget-vs-actual
# report and the M54 FYTD tile sign a variance favourable-positive (revenue
# actual - planned, cost planned - actual) - so the fin5 M54 tiles disagreed
# (budget_total_variance 65,000 vs fpa_budget_variance_fytd 75,000). One
# convention now: favourable positive everywhere.
from datetime import date

import pytest
from odoo import Command
from odoo.addons.cd_fpa.tests.test_a08_m54_controls import (  # noqa: F401
    FY_FROM,
    FY_TO,
    approve_as,
    c,
    je,
)

pytestmark = [pytest.mark.financial]


def test_revenue_and_cost_variances_are_favourable_positive_and_the_tiles_agree(c):
    from odoo.addons.cd_p03_portal.controllers.a08 import m54

    ver = (
        c.env["fix.budget.version"]
        .with_user(c.acct)
        .create(
            {
                "name": "R7 FY27 variance sign",
                "version_type": "budget",
                "fiscal_year": "FY2026-27-R7",
                "date_from": FY_FROM,
                "date_to": FY_TO,
            }
        )
    )
    sept = {"date_from": date(2026, 9, 1), "date_to": date(2026, 9, 30)}
    bud = (
        c.env["fix.budget"]
        .with_user(c.acct)
        .create(
            {
                "name": "R7 P&L",
                "version_id": ver.id,
                "line_ids": [
                    Command.create({"account_id": c.inc.id, "planned_amount": 25000.0, **sept}),
                    Command.create({"account_id": c.exp.id, "planned_amount": 120000.0, **sept}),
                ],
            }
        )
    )
    ver.with_user(c.acct).action_submit()
    approve_as(c, ver, c.mgr)
    # actuals: revenue 30,000 (5,000 above plan), cost 100,000 (20,000 under)
    je(c, date(2026, 9, 10), 30000.0, c.cash, c.inc)
    je(c, date(2026, 9, 12), 100000.0, c.exp, c.cash)
    c.env.invalidate_all()
    rev, cost = bud.line_ids.sorted(lambda ln: not ln.is_revenue)
    assert rev.is_revenue and (rev.actual_amount, rev.variance) == (30000.0, 5000.0)
    assert (cost.actual_amount, cost.variance) == (100000.0, 20000.0)
    # the whole budget: 5,000 + 20,000 favourable (planned - actual read 15,000)
    assert bud.variance == 25000.0 == sum(bud.line_ids.mapped("variance"))
    if c.env["fix.budget"].search_count([]) == 1:
        tiles = m54.kpis(c.env)
        assert tiles["budget_total_variance"] == tiles["fpa_budget_variance_fytd"] == 25000.0
