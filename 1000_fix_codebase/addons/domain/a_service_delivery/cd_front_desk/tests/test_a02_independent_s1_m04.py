"""A02 independent audit (30 Nov 2026), stream S1: the M04 drawer.

M04-N4   the drawer never pays out cash it does not hold; a count is never
         negative
M04-N9   the blind count is blind: the expected closing, the variance and the
         totals that add up to them are hidden from the drawer's cashiers
         until the count is confirmed
M04-N13  AUT-FRD-10: a branch open with no cash shift alerts its manager
M01-N4   a cashier (Service Order Cashier) reads the branch and opens a shift

Front-desk users (not the superuser) act throughout. ``odoo_env`` rolls back.
"""

# ruff: noqa: F811  (the m04 fixture is imported and used as a parameter)
from datetime import datetime, timedelta

import pytest
import pytz
from odoo import fields
from odoo.addons.cd_front_desk.tests.test_a02_p0_m04 import m04  # noqa: F401
from odoo.exceptions import UserError, ValidationError

BLIND = "Hidden until the count is confirmed"
SHOWN = (
    "expected_closing_shown",
    "variance_shown",
    "cash_payments_shown",
    "cash_refunds_shown",
    "cash_advances_shown",
    "field_cash_shown",
)


def _figures(shift, user):
    shift.invalidate_recordset()
    return shift.with_user(user).read(["count_is_blind", *SHOWN])[0]


# ------------------------------------------------------------------ M04-N4
def test_n4_no_cash_out_above_the_drawer_and_no_negative_count(m04):
    m = m04
    shift = m.shift(opening=100.0)
    Move = m.env["fix.cash.movement"].with_user(m.cashier)
    petty = Move.create(
        {"shift_id": shift.id, "movement_type": "petty_expense", "amount": 450.0, "reason": "taxi"}
    )
    with pytest.raises(UserError, match="holds BDT 100.00"):
        petty.action_post()
    shift.invalidate_recordset()
    assert shift.expected_closing == 100.0 and shift.cash_advances == 0.0
    assert petty.state == "draft"
    small = Move.create(
        {"shift_id": shift.id, "movement_type": "petty_expense", "amount": 80.0, "reason": "tea"}
    )
    small.action_post()
    shift.invalidate_recordset()
    assert shift.expected_closing == 20.0
    # the count is of physical notes and coins: never negative
    with pytest.raises(ValidationError, match="never negative"):
        shift.with_user(m.cashier).write({"coins_amount": -350.0})
    with pytest.raises(ValidationError, match="never negative"):
        shift.with_user(m.cashier).write({"denom_500_count": -1})


# ------------------------------------------------------------------ M04-N9
def test_n9_the_count_is_blind_until_it_is_confirmed(m04):
    m = m04
    shift = m.shift(opening=5000.0)
    sale = m.sale(shift, price=1000.0)
    sale.action_confirm()
    # the drawer's own cashier sees none of the figures while it is open
    seen = _figures(shift, m.cashier)
    assert seen["count_is_blind"] and all(seen[f] == BLIND for f in SHOWN)
    # a Branch Manager who did not handle the cash sees them (the approver)
    seen = _figures(shift, m.manager)
    assert not seen["count_is_blind"]
    assert seen["expected_closing_shown"] == "6,000.00"
    assert seen["cash_payments_shown"] == "1,000.00"
    # counted short: the variance is still hidden from the counter
    m.count(shift.with_user(m.cashier), _1000=5, _500=1)
    seen = _figures(shift, m.cashier)
    assert shift.state == "counting" and seen["variance_shown"] == BLIND
    seen = _figures(shift, m.manager)
    assert seen["variance_shown"] == "-500.00"
    # a recount to the true cash; once the count is confirmed, the figures show
    m.count(shift.with_user(m.cashier), _1000=6, _500=0)
    shift.with_user(m.cashier).action_confirm_closed()
    seen = _figures(shift, m.cashier)
    assert shift.state == "closed" and not seen["count_is_blind"]
    assert seen["expected_closing_shown"] == "6,000.00" and seen["variance_shown"] == "0.00"


# ------------------------------------------------------------------ M04-N13
def _dhaka_utc(day, hour, minute=0):
    tz = pytz.timezone("Asia/Dhaka")
    return (
        tz.localize(
            datetime.combine(day, datetime.min.time()) + timedelta(hours=hour, minutes=minute)
        )
        .astimezone(pytz.utc)
        .replace(tzinfo=None)
    )


def test_n13_a_branch_open_with_no_cash_shift_alerts_its_manager(m04):
    m = m04
    env = m.env
    day = fields.Date.context_today(env.user.with_context(tz="Asia/Dhaka"))
    weekday = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[day.weekday()]
    calendar = env["fix.working.calendar"].create(
        {
            "name": "S1 N13 calendar",
            "line_ids": [(0, 0, {"weekday": weekday, "hour_from": 9.0, "hour_to": 20.0})],
        }
    )
    branch = m.branch
    branch.write({"calendar_id": calendar.id, "manager_id": m.manager.id})
    if "state" in branch._fields:
        branch._guarded().write({"state": "live"})
    Shift = env["fix.cash.shift"]
    # 09:10 Dhaka: inside the 15-minute grace, no alert
    assert branch not in Shift._cron_alert_no_open_shift(now=_dhaka_utc(day, 9, 10))
    # 10:00 Dhaka: open for an hour, no shift: the manager is told, once
    alerted = Shift._cron_alert_no_open_shift(now=_dhaka_utc(day, 10))
    assert branch in alerted
    acts = env["mail.activity"].search(
        [("res_model", "=", "fix.branch"), ("res_id", "=", branch.id)]
    )
    assert len(acts) == 1 and acts.user_id == m.manager and "No cash shift" in acts.summary
    assert branch not in Shift._cron_alert_no_open_shift(now=_dhaka_utc(day, 11))
    # a branch whose drawer is open is not alerted; nor on a holiday
    m.branch2.write({"calendar_id": calendar.id})
    if "state" in m.branch2._fields:
        m.branch2._guarded().write({"state": "live"})
    m.shift(branch=m.branch2)
    assert m.branch2 not in Shift._cron_alert_no_open_shift(now=_dhaka_utc(day, 10))
    holiday_cal = env["fix.working.calendar"].create(
        {
            "name": "S1 N13 holiday",
            "line_ids": [(0, 0, {"weekday": weekday, "hour_from": 9.0, "hour_to": 20.0})],
            "holiday_ids": [(0, 0, {"name": "S1 holiday", "date_from": day, "date_to": day})],
        }
    )
    third = env["fix.branch"].create(
        {
            "name": "S1 N13 closed today",
            "code": "S1N13H%d" % branch.id,
            "entity_id": branch.entity_id.id,
            "operating_unit_id": m.ou.id,
            "calendar_id": holiday_cal.id,
        }
    )
    if "state" in third._fields:
        third._guarded().write({"state": "live"})
    assert third not in Shift._cron_alert_no_open_shift(now=_dhaka_utc(day, 10))


def test_n13_the_alert_runs_on_a_cron(m04):
    cron = m04.env.ref("cd_front_desk.ir_cron_no_open_shift_alert")
    assert cron.active and cron.model_id.model == "fix.cash.shift"
    assert "_cron_alert_no_open_shift" in cron.code
    assert hasattr(type(m04.env["fix.cash.shift"]), "_cron_alert_no_open_shift")


# ------------------------------------------------------------------ M01-N4
def test_m01_n4_a_service_order_cashier_runs_a_drawer(m04):
    """A Service Order Cashier (the role that takes counter cash on an order)
    reads the branch and opens, counts and closes the drawer her cash enters,
    without also holding the front-desk role."""
    m = m04
    env = m.env
    user = (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "S1 SO cashier",
                "login": "s1.so.cashier.%d@p0.test" % m.branch.id,
                "group_ids": [
                    (
                        6,
                        0,
                        [
                            env.ref("base.group_user").id,
                            env.ref("cd_service_order.group_so_cashier").id,
                        ],
                    )
                ],
                "operating_unit_ids": [(6, 0, m.ou.ids)],
            }
        )
    )
    emp = env["hr.employee"].create({"name": "S1 SO cashier", "user_id": user.id})
    assert not user.has_group("cd_front_desk.group_fd_cashier")
    assert m.branch.with_user(user).read(["name"])[0]["name"] == m.branch.name
    shift = (
        env["fix.cash.shift"]
        .with_user(user)
        .create(
            {
                "branch_id": m.branch.id,
                "operating_unit_id": m.ou.id,
                "operator_id": emp.id,
                "opening_float": 0.0,
            }
        )
    )
    assert shift.state == "open"
    shift.with_user(user).action_close_shift()
    m.count(shift.with_user(user))
    shift.with_user(user).action_confirm_closed()
    assert shift.state == "closed" and shift.counted_by == user
