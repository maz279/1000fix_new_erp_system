# ruff: noqa: F811 - the shared pytest fixtures are imported by name and taken as arguments
# ERP readiness round 7 (SETUP-2, P1 money, gratuity): the payroll engine paid
# gratuity only from 5 completed years, 30 days a year to 12 years and 45 days
# only for the years beyond a hard-coded 12. BLA 2006 s.2(10) as amended: not
# less than 30 days' wages for every completed year of service or any part in
# excess of six months, and 45 days' wages for every year where the service
# exceeds ten years. The statute is now the floor; the statutory pack's bands
# are the company policy, which may pay more, never less.
#
# Reading taken (the brief's "45 days' wages per year where service exceeds
# 10 years"): once the service exceeds ten years, every year counts 45 days.
# Hand figures at basic 30,000 (a day's wage 1,000):
#    4 years ->  4 x 30 =  120 days = 120,000   (old engine: 0, under the cliff)
#    9 years ->  9 x 30 =  270 days = 270,000   (old: 270,000)
#   11 years -> 11 x 45 =  495 days = 495,000   (old: 330,000)
#   15 years -> 15 x 45 =  675 days = 675,000   (old: 12 x 30 + 3 x 45 = 495,000)
from datetime import date
from decimal import Decimal

import pytest
from odoo.addons.cd_payroll_bd.models.fix_payroll_statutory import separation_figures
from odoo.addons.cd_payroll_bd.tests.test_a09_m56_r2 import _account, w  # noqa: F401

from libs.py.payroll_engine import gratuity, gratuity_service_years, statutory_gratuity

pytestmark = [pytest.mark.financial]

END = date(2026, 1, 1)


@pytest.mark.parametrize(
    ("joining", "expected"),
    [
        (date(2022, 1, 1), "120000.00"),  # 4 years
        (date(2017, 1, 1), "270000.00"),  # 9 years
        (date(2015, 1, 1), "495000.00"),  # 11 years
        (date(2011, 1, 1), "675000.00"),  # 15 years
        (date(2016, 1, 1), "300000.00"),  # exactly 10 years: not "exceeds ten"
        (date(2025, 6, 1), "30000.00"),  # 7 months: a part year above six months
        (date(2025, 7, 1), "0.00"),  # exactly 6 months: not "in excess of"
        (date(2021, 7, 15), "120000.00"),  # 4 y 5 m 17 d: the part year is under six months
    ],
)
def test_the_statutory_floor_against_hand_figures(joining, expected):
    assert statutory_gratuity(Decimal("30000"), joining, END) == Decimal(expected)
    # with the default policy bands the floor is what is paid
    assert gratuity(Decimal("30000"), joining, END) == Decimal(expected)


def test_a_part_year_above_six_months_counts_as_a_year():
    assert gratuity_service_years(date(2020, 1, 1), date(2026, 11, 29)) == 7
    assert gratuity_service_years(date(2020, 1, 1), date(2026, 7, 1)) == 6
    assert gratuity_service_years(date(2020, 1, 1), date(2026, 7, 2)) == 7


def test_a_policy_may_pay_more_never_less():
    # a policy of 60 days a year pays more than the floor: the policy is paid
    rich = gratuity(Decimal("30000"), date(2017, 1, 1), END, days_upto_12=60)
    assert rich == Decimal("540000.00")  # 9 x 60 x 1,000
    # a 7-year cliff never takes the floor away (6 years -> 180,000)
    assert gratuity(Decimal("30000"), date(2020, 1, 1), END, min_years=7) == Decimal("180000.00")
    # the split year is configuration: a split at 5 with 45 days above pays
    # 5 x 30 + 4 x 45 = 330 days for 9 years, above the 270-day floor
    assert gratuity(
        Decimal("30000"), date(2017, 1, 1), END, split_years=5, days_above_12=45
    ) == Decimal("330000.00")


def test_separation_lines_and_the_exit_settlement_use_the_floor(w):
    """The ppl5 HEX case: joined 1 Jan 2020, resigned with last working day
    29 Nov 2026, basic 18,000 (a day's wage 600). Six completed years and ten
    months: 7 years under s.2(10) -> 7 x 30 x 600 = 126,000 gratuity (the old
    engine paid 108,000); resignation compensation 15 x 6 x 600 = 54,000; the
    higher (the gratuity) is paid."""
    joined, last = date(2020, 1, 1), date(2026, 11, 29)
    _years, lines = separation_figures(18000.0, joined, last, "resignation")
    amounts = {key: amount for key, _label, amount in lines}
    assert amounts["gratuity"] == Decimal("126000.00")
    kayum = w.emp("R7 Kayum", 18000.0, joining=joined, operating_unit_id=w.ou.id)
    ex = (
        w.env["fix.hr.exit"]
        .sudo()
        .create(
            {
                "employee_id": kayum.id,
                "company_id": w.co.id,
                "exit_type": "resignation",
                "last_working_day": last,
            }
        )
    )
    breakdown = ex._fix_settlement_breakdown()
    gratuity_lines = [a for label, a in breakdown["lines"] if label.startswith("Gratuity")]
    assert gratuity_lines == [126000.0]
    # the monthly provision (as at 30 Nov 2026, also 7 years) accrues the floor
    w.co.write(
        {
            "payroll_gratuity_expense_account_id": _account(
                w.env, w.co, "6150", "Gratuity Expense", "expense"
            ).id,
            "payroll_gratuity_provision_account_id": _account(
                w.env, w.co, "2150", "Gratuity Provision", "liability_non_current"
            ).id,
        }
    )
    Accrual = w.env["fix.payroll.gratuity.accrual"].sudo()
    Accrual.cron_accrue_gratuity(as_of=date(2026, 11, 30))
    row = Accrual.search([("employee_id", "=", kayum.id)], limit=1)
    assert row.liability == 126000.0
