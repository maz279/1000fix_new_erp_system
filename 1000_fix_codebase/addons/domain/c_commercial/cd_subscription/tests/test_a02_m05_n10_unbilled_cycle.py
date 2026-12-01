# ruff: noqa: F811  (the imported fixture is used as a parameter)
"""A02 independent audit M05-N10 (1 Dec 2026): a price change on a date no
charge record covers was prorated on nothing (amount 0). An uplift then cost
the customer nothing for the rest of a cycle billed before the system, and a
cycle billed late was billed whole at the new price.

The change is now prorated on the cycle the subscription's schedule puts
around the date, and a cycle billed after the change applied starts at the
price in force on its first day. ``odoo_env`` rolls back after each test.
"""

from datetime import timedelta

from dateutil.relativedelta import relativedelta
from odoo.addons.cd_subscription.tests.test_a04_erp_r2_subscription import (
    _approve,
    _change,
    _sub,
    s,  # noqa: F401
)


def _expected(sub, day, old, new):
    """The monthly cycle from the start date that holds ``day``."""
    start = sub.start_date
    while start + relativedelta(months=1) <= day:
        start += relativedelta(months=1)
    end = start + relativedelta(months=1) - timedelta(days=1)
    cycle = (end - start).days + 1
    left = (end - day).days + 1
    return round((new - old) * left / cycle, 2), start, end


def test_a_change_inside_a_cycle_billed_before_the_system_is_prorated(s):
    # cycle from 10 days ago, next bill in 20 days, no charge record
    sub = _sub(s)
    assert not sub.charge_ids
    pro = _change(s, sub, 4000.0)
    want, start, _end = _expected(sub, s.today, 3000.0, 4000.0)
    assert start == s.today - timedelta(days=10)
    assert want > 0 and pro.amount == want, "the uplift was prorated on nothing"
    assert pro.cycle_days and pro.days_remaining


def test_a_cycle_billed_late_starts_at_the_old_price(s):
    # the cycle began 5 days ago and the billing run has not reached it
    sub = _sub(
        s, start_date=s.today - timedelta(days=5), next_invoice_date=s.today - timedelta(days=5)
    )
    pro = _approve(s, _change(s, sub, 2000.0))  # a decrease applies at once
    assert pro.applied_to_subscription and sub.recurring_amount == 2000.0
    credit, start, end = _expected(sub, s.today, 3000.0, 2000.0)
    assert pro.amount == credit < 0
    sub.sudo()._guarded().action_generate_charge()
    charge = sub.charge_ids.filtered(lambda c: c.period_start == start)
    assert charge and charge.period_end == end
    # 3,000 for the cycle, less the credit for the days at 2,000: no day at both prices
    assert charge.amount == round(3000.0 + credit, 2)
    assert pro.billed_charge_id == charge
