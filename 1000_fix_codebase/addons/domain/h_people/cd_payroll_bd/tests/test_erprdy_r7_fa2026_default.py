# ruff: noqa: F811 - the shared pytest fixtures are imported by name and taken as arguments
# ERP readiness round 7 (SETUP-1, P1 money, payroll tax): payroll withheld by
# the superseded pre-enactment table (pack v1: Tk 375,000 threshold, the
# location minimum tax, rebate 15% / 1,000,000, exemption ceiling 450,000) for
# every FY 2025-26 / 2026-27 period, because the enacted pack was a draft and
# the as-coded baseline covered every day to 2027-06-30.
#
# Finance Act 2026 (passed 29 Jun 2026) is the law of both years: thresholds
# 400k / 450k / 525k / 550k (+50k guardian), bands 10-30%, minimum tax 5,000,
# rebate = lowest of 3% of income / 10% of the investment / 750,000, salary
# exemption = lower of one-third / 500,000. It is now the sourced baseline from
# 2025-07-01; v1 keeps the days before (history) and the legacy table stays
# selectable. The slips below are worked by hand.
from datetime import date

import pytest
from odoo.addons.cd_payroll_bd.tests.test_a09_m56_r2 import (  # noqa: F401
    calculated,
    slip_of,
    w,
)

from libs.py.payroll_engine import ENACTED_TAX_TABLES, income_tax

pytestmark = [pytest.mark.financial]

OS, OE = date(2026, 10, 1), date(2026, 10, 31)  # FY 2026-27
MS, ME = date(2026, 3, 1), date(2026, 3, 31)  # FY 2025-26


def _lock(w, start, end, name):
    rec = w.env["fix.attendance.lock"].create(
        {"name": name, "period_start": start, "period_end": end}
    )
    rec.action_lock()
    return rec


def test_the_finance_act_2026_table_is_the_baseline_of_both_fiscal_years(w):
    Pack = w.env["fix.statutory.pack"]
    fa = w.env.ref("cd_payroll_bd.statutory_pack_fa2026_baseline")
    v1 = w.env.ref("cd_payroll_bd.statutory_pack_v1_as_coded")
    for day in (date(2025, 7, 1), MS, OS, date(2027, 6, 30)):
        assert Pack._pack_for(w.co, day) == fa
    # history: a day before Finance Act 2026's first income year keeps v1
    assert Pack._pack_for(w.co, date(2025, 6, 30)) == v1
    assert (fa.state, fa.basis, fa.tax_table_rule) == ("baseline", "sourced", "fa2025_26_2026_27")
    assert fa.tax_free_thresholds == {
        "general": 400000.0,
        "female_senior": 450000.0,
        "disabled_third_gender": 525000.0,
        "freedom_fighter": 550000.0,
    }
    assert (fa.guardian_extra_threshold, fa.minimum_tax) == (50000.0, 5000.0)
    assert (fa.rebate_rate_percent, fa.rebate_cap, fa.exemption_ceiling) == (
        10.0,
        750000.0,
        500000.0,
    )
    # a new pack, and a new company, default to the Finance Act 2026 table
    new = w.as_(w.manager)["fix.statutory.pack"].create(
        {"effective_from": date(2026, 7, 1), "ot_divisor_hours": 208.0}
    )
    assert new.tax_table_rule == "fa2025_26_2026_27"
    assert new.tax_free_thresholds["general"] == 400000.0 and new.minimum_tax == 5000.0
    assert (new.rebate_rate_percent, new.rebate_cap, new.exemption_ceiling) == (
        10.0,
        750000.0,
        500000.0,
    )
    assert w.co.payroll_tax_table_rule == "fa2025_26_2026_27"
    # the legacy table stays selectable for history
    legacy = w.as_(w.manager)["fix.statutory.pack"].create(
        {
            "effective_from": date(2024, 7, 1),
            "ot_divisor_hours": 208.0,
            "exemption_ceiling": 450000.0,
            "tax_table_rule": "engine_fy2026_27",
        }
    )
    assert legacy.tax_free_thresholds["general"] == 375000.0


def test_slips_withhold_by_finance_act_2026_at_both_thresholds(w):
    """Basic-only employees, no PF. Annual employment income E = 12 x basic;
    exemption = min(E / 3, 500,000); taxable = E - exemption.

      basic   48,750: E   585,000 -> taxable   390,000: under 400,000 -> 0
                      (the legacy table charged 1,500 -> location minimum 5,000)
      basic   51,250: E   615,000 -> taxable   410,000: 10,000 @ 10% = 1,000
                      -> minimum tax 5,000 -> 416.67 a month
      basic  125,000: E 1,500,000 -> exemption 500,000 -> taxable 1,000,000:
                      300,000 @ 10% + 300,000 @ 15% = 75,000 -> 6,250.00
                      (legacy: ceiling 450,000, taxable 1,050,000, threshold
                      375,000: 30,000 + 375,000 @ 15% = 86,250 -> 7,187.50)
    """
    below = w.emp("R7 Below", 48750.0, operating_unit_id=w.ou.id)
    edge = w.emp("R7 Edge", 51250.0, operating_unit_id=w.ou.id)
    high = w.emp("R7 High", 125000.0, operating_unit_id=w.ou.id)
    fa = w.env.ref("cd_payroll_bd.statutory_pack_fa2026_baseline")
    _lock(w, OS, OE, "Oct 2026")
    _lock(w, MS, ME, "Mar 2026")
    for name, start, end in (("2026-10", OS, OE), ("2026-03", MS, ME)):
        p = calculated(w, name, start, end)
        slips = {e: slip_of(p, e) for e in (below, edge, high)}
        assert all(s.statutory_pack_id == fa for s in slips.values())
        assert slips[below].tax_withheld == 0.0
        assert slips[edge].tax_withheld == pytest.approx(416.67, abs=0.005)
        assert slips[high].annual_exemption == pytest.approx(500000.0, abs=0.005)
        assert slips[high].tax_withheld == pytest.approx(6250.0, abs=0.005)
        assert slips[high].net == pytest.approx(125000.0 - 6250.0, abs=0.005)
        assert "tax=fa2025_26_2026_27" in slips[high].statutory_basis


def test_the_finance_act_2026_rebate_is_10_percent_capped_at_750000():
    """Taxable 1,000,000 with 200,000 invested: tax 75,000; rebate = lowest of
    3% x 1,000,000 = 30,000, 10% x 200,000 = 20,000, 750,000 -> 20,000;
    payable 55,000 (the superseded 15% read 30,000 -> 45,000)."""
    from decimal import Decimal

    table = ENACTED_TAX_TABLES["fa2025_26_2026_27"]
    tax = income_tax(Decimal("1000000"), allowable_investment=Decimal("200000"), tax_table=table)
    assert tax == Decimal("55000.00")
    # a huge investment hits the 3% limit (30,000), never the cap
    tax = income_tax(Decimal("1000000"), allowable_investment=Decimal("9000000"), tax_table=table)
    assert tax == Decimal("45000.00")
