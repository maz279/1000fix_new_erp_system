"""A04 ERP audit, round 3 (30 Nov 2026), stream R3-1: FR-SUB-025 / BRU-SUB-09.

Late usage - a reading that arrives after the billing that should have
carried it - is rated into the next open period with an explanatory line, and
is neither lost nor billed twice:
  * it is rated on top of what its closed period already rated (the included
    allowance is given once: 100 + 30 late on a 50 allowance bills 80, where
    rating it alone billed 50 and lost the 30);
  * it is billed once, on the next open period's charge, which explains it;
    the closed period's charge is untouched and a replay of the event adds
    nothing;
  * with no open period to rate it into it waits in the exception queue
    (FR-SUB-030) and is re-rated once one exists.
Real users, the live ORM, rolled back (``odoo_env``)."""

import types
import uuid

import pytest
from dateutil.relativedelta import relativedelta
from odoo import fields
from odoo.addons.cd_workflow_engine.tests.approval_helpers import approve_via_inbox
from odoo.exceptions import AccessError, UserError, ValidationError

REFUSED = (UserError, ValidationError, AccessError)
TAG = uuid.uuid4().hex[:6].upper()
SUB_OFFICER = "cd_subscription.group_subscription_officer"
BILLING = "account.group_account_user"
FINANCE_MANAGER = "account.group_account_manager"


def _user(env, login, *groups):
    ou = env["operating.unit"].search([("company_id", "=", env.company.id)], limit=1)
    ids = [env.ref("base.group_user").id] + [env.ref(g).id for g in groups]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": login,
                "login": "%s_%s" % (login, TAG),
                "group_ids": [(6, 0, ids)],
                "assigned_operating_unit_ids": [(6, 0, ou.ids)],
                "default_operating_unit_id": ou.id,
            }
        )
    )


@pytest.fixture
def c(odoo_env):
    env = odoo_env
    x = types.SimpleNamespace(env=env)
    x.ou = env["operating.unit"].search([("company_id", "=", env.company.id)], limit=1)
    x.today = fields.Date.context_today(env["fix.subscription"])
    # three monthly cycles: M0 (two months ago), M1 (last month), M2 (this month)
    x.m0 = (x.today - relativedelta(months=2)).replace(day=1)
    x.m1 = x.m0 + relativedelta(months=1)
    x.m2 = x.m0 + relativedelta(months=2)
    x.officer = _user(env, "r3lu_officer", SUB_OFFICER)
    x.billing = _user(env, "r3lu_billing", BILLING)
    x.fm = _user(env, "r3lu_fm", BILLING, FINANCE_MANAGER)
    x.customer = env["res.partner"].create({"name": "R3 LU %s" % TAG, "phone": "01711003955"})
    return x


def _sub(c, **kw):
    vals = {
        "name": "R3 LU sub %s %s" % (TAG, uuid.uuid4().hex[:4]),
        "customer_id": c.customer.id,
        "operating_unit_id": c.ou.id,
        "plan": "standard",
        "billing_cycle": "monthly",
        "recurring_amount": 3000.0,
        "start_date": c.m0,
        "next_invoice_date": c.m0,
        "state": "active",
    }
    vals.update(kw)
    sub = c.env["fix.subscription"].create(vals)
    tariff = (
        c.env["fix.subscription.line"]
        .with_user(c.officer)
        .create(
            {
                "subscription_id": sub.id,
                "name": "Remote hours",
                "charge_type": "usage",
                "metric": "remote_hours",
                "included_qty": 50,
                "overage_rate": 100.0,
                "quantity": 0,
                "unit_rate": 0,
                "start_date": c.m0,
            }
        )
    )
    # owner decision 4: a routed charge line is decided from the billing
    # approver's M63 inbox, never pressed approved directly
    with pytest.raises(UserError):
        tariff.with_user(c.billing).action_approve()
    tariff.with_user(c.officer).action_request_approval()
    approve_via_inbox(tariff, c.billing, requester=c.officer)
    return sub


def _bill(c, sub):
    """One cycle, with the reviewed run's authority (the commit's guard
    token), by a Finance Manager (the cycles here start in the past)."""
    before = sub.charge_ids
    sub.with_user(c.fm)._guarded().action_generate_charge()
    return sub.charge_ids - before


def _report(c, sub, key, qty, start, end):
    """M05 reports usage: the relay hands the event to the intake."""
    event = {
        "event_id": "evt-%s-%s" % (TAG, key),
        "payload": {
            "subscription_id": sub.id,
            "metric": "remote_hours",
            "quantity": qty,
            "period_start": str(start),
            "period_end": str(end),
            "source_key": "M05-%s-%s" % (TAG, key),
        },
    }
    out = c.env["fix.subscription.usage.intake"].consume_msp_usage_reported(event)
    return c.env["fix.subscription.usage"].browse(out["id"]), event


def _month_end(start):
    return start + relativedelta(months=1, days=-1)


def test_late_usage_is_rated_once_into_the_next_open_period(c):
    sub = _sub(c)
    on_time, _evt = _report(c, sub, "a", 100, c.m0, _month_end(c.m0))
    assert not on_time.late and on_time.overage_charge == 5000.0  # (100 - 50) x 100
    (closed,) = _bill(c, sub)  # cycle M0, billed today: its rating is closed
    assert closed.overage_amount == 5000.0 and closed.amount == 8000.0
    assert on_time.state == "billed" and on_time.charge_id == closed

    # 30 more hours of M0 arrive after M0 was billed
    late, event = _report(c, sub, "b", 30, c.m0, _month_end(c.m0))
    assert late.late and late.late_closed_charge_id == closed
    assert late.late_base_qty == 100.0
    # rated on top of the 100 already rated: the allowance is not given twice
    assert late.overage_quantity == 30.0 and late.overage_charge == 3000.0
    assert (late.rated_period_start, late.rated_period_end) == (c.m1, _month_end(c.m1))
    assert late.state == "open" and "Late usage" in late.late_note
    # the late fields are the intake's, never typed
    with pytest.raises(REFUSED), c.env.cr.savepoint():
        late.with_user(c.officer).write({"late": False})

    # a replay of the same report adds nothing
    again = c.env["fix.subscription.usage.intake"].consume_msp_usage_reported(event)
    assert again == {"duplicate": True, "id": late.id}

    (nxt,) = _bill(c, sub)  # cycle M1: the next open period carries it, explained
    assert (nxt.period_start, nxt.period_end) == (c.m1, _month_end(c.m1))
    assert nxt.overage_amount == 3000.0 and nxt.amount == 6000.0
    assert late.state == "billed" and late.charge_id == nxt
    assert "Late usage re-rated into this period (FR-SUB-025): +3000.00" in nxt.composition
    assert late.late_note in nxt.composition
    assert "Late usage" in (nxt.invoice_id.line_ids[:1].description or "")
    # the closed period's charge is untouched
    assert closed.amount == 8000.0 and closed.overage_amount == 5000.0
    assert "Late usage" not in (closed.composition or "")

    (after,) = _bill(c, sub)  # cycle M2: billed once, never again
    assert after.overage_amount == 0.0 and after.amount == 3000.0


def test_usage_of_the_open_period_is_not_late(c):
    sub = _sub(c)
    _bill(c, sub)  # M0 billed today
    # M1 usage, reported after M0's billing: M0's sweep never covered M1
    usage, _evt = _report(c, sub, "c", 80, c.m1, c.m1 + relativedelta(days=27))
    assert not usage.late and not usage.late_closed_charge_id
    assert usage.overage_charge == 3000.0  # (80 - 50) x 100, rated as usual
    (charge,) = _bill(c, sub)
    assert charge.overage_amount == 3000.0
    assert "Late usage" not in (charge.composition or "")


def test_late_usage_with_no_open_period_waits_in_the_exception_queue(c):
    # a one-cycle term: once M0 is billed nothing more is billed
    sub = _sub(c, contract_end_date=_month_end(c.m0))
    (closed,) = _bill(c, sub)
    late, _evt = _report(c, sub, "d", 70, c.m0, _month_end(c.m0))
    assert late.late and late.late_closed_charge_id == closed
    assert not late.rated_period_start
    assert late.state == "exception" and "no open billing period" in late.exception_cause
    assert late.overage_charge == 2000.0, "its value is shown in the queue"  # 70 - 50
    with pytest.raises(UserError, match="Still not rateable"), c.env.cr.savepoint():
        late.with_user(c.officer).action_rerate()
    # the term is renewed: the reading is re-rated into the new open period
    sub.write({"contract_end_date": _month_end(c.m2)})
    late.with_user(c.officer).action_rerate()
    assert late.state == "open"
    assert (late.rated_period_start, late.rated_period_end) == (c.m1, _month_end(c.m1))
    (nxt,) = _bill(c, sub)
    assert late.state == "billed" and nxt.overage_amount == 2000.0


def test_two_late_readings_share_one_allowance(c):
    sub = _sub(c)
    _report(c, sub, "e", 20, c.m0, _month_end(c.m0))  # under the allowance
    _bill(c, sub)
    first, _e1 = _report(c, sub, "f", 20, c.m0, _month_end(c.m0))
    second, _e2 = _report(c, sub, "g", 20, c.m0, _month_end(c.m0))
    # 20 rated, then 40 (still within 50), then 60: only the last 10 is over
    assert (first.late_base_qty, first.overage_charge) == (20.0, 0.0)
    assert (second.late_base_qty, second.overage_charge) == (40.0, 1000.0)
    (nxt,) = _bill(c, sub)
    assert nxt.overage_amount == 1000.0


def test_usage_of_a_closed_accounting_period_is_late(c):
    sub = _sub(c)
    try:
        with c.env.cr.savepoint():
            c.env.company.sudo().write({"fiscalyear_lock_date": _month_end(c.m0)})
    except (UserError, ValidationError) as exc:
        pytest.skip("the test database cannot lock M0: %s" % exc)
    usage, _evt = _report(c, sub, "h", 60, c.m0, _month_end(c.m0))
    assert usage.late and not usage.late_closed_charge_id
    assert usage.late_lock_date == _month_end(c.m0)
    assert "ledger locked to %s" % _month_end(c.m0) in usage.late_note
    assert usage.overage_charge == 1000.0  # nothing rated before it: (60 - 50) x 100
    (charge,) = _bill(c, sub)
    assert usage.state == "billed" and charge.overage_amount == 1000.0
    assert "Late usage" in charge.composition


class TestDeployment:
    def test_late_usage_fields_are_guarded(self, odoo_env):
        Usage = odoo_env["fix.subscription.usage"]
        for name in (
            "late",
            "late_closed_charge_id",
            "late_lock_date",
            "late_base_qty",
            "rated_period_start",
            "rated_period_end",
            "late_note",
        ):
            assert name in Usage._fields, name
            assert Usage._fields[name].readonly, name
            assert name in Usage._fix_guarded_fields(), name
        # the late reading arrives through the relay's usage consumers
        Consumer = odoo_env["fix.event.consumer"].sudo()
        assert Consumer.search_count(
            [
                ("event_type", "=", "msp.usage_reported"),
                ("method", "=", "consume_msp_usage_reported"),
            ]
        )
