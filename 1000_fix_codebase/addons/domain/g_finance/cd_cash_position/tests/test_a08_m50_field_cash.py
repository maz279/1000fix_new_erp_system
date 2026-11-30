"""A08 B13 rework — M50-F5 / FR-TRE-017 on M02's existing field-cash register.

M02's ``fix.field.cash.recon`` (FR-FSM-056 / BRU-FSM-07) is the one
per-technician per-day register. This suite exercises the treasury controls
added to it from cd_cash_position.

A02 independent audit M02-N2 (30 Nov 2026): the tie-out compared the cash
still held with the receipts already in the drawer (inverted). It is now
counted cash + the day's field receipts - the cash the day accounts for
(collected and still held, or accepted into a drawer during the day):

  (a) a tie-out difference above tolerance needs a reason;
  (b) within tolerance -> submit / confirm proceed and the state is clear;
  (c) above the escalation threshold finance is alerted and the extension
      posts nothing of its own (M02 books a shortage once, on the jobs);
  (d) a prior-day open variance blocks the next submit (BRU-TRE-04);
  (e) self-confirm is refused (the M02 BRU-FSM-07 rule);
  (f) receipts_amount counts quoted M20 receipts and paper amounts, and the
      field link never reaches another technician's receipts.

The M02 job figures are patched (``_fix_measure`` gives the counted amount as
still held, so M02 books no shortage) and the cash the day accounts for is
set per test (``_fix_cash_due``); the real field-order flow, receipts found
through the field order and the money, are in test_a02_indep_s2_treasury.py.
"""

# ruff: noqa: F811  (the fixtures are imported and used as parameters)
from datetime import timedelta

import pytest
from odoo.exceptions import AccessError, UserError

from .test_a02r2_service_order_cod import so  # noqa: F401 - fixture
from .test_a08_m50_controls import _user, bal, c  # noqa: F401 - fixture

pytestmark = [pytest.mark.financial]

RECON = "fix.field.cash.recon"
TOLERANCE = "cd_cash_position.field_cash_tolerance"
ESCALATE = "cd_cash_position.field_cash_escalate_above"
DISPATCHER = "cd_field_service.group_fix_field_service_manager"


@pytest.fixture
def jobs(c, monkeypatch):
    """M02's job figures: the counted amount is what is still held (no M02
    shortage); ``c.cash_due`` is the cash the day accounts for."""
    Model = type(c.env[RECON])
    c.cash_due = 0.0

    def _measure(self):
        return {
            "order_count": 0,
            "cash_collected": 0.0,
            "cash_handed_over": 0.0,
            "cash_outstanding": self.counted_amount or 0.0,
            "order_refs": False,
        }

    monkeypatch.setattr(Model, "_fix_measure", _measure)
    monkeypatch.setattr(Model, "_fix_cash_due", lambda self: c.cash_due)
    return c


def _params(c, tolerance=10.0, escalation=1000.0):
    params = c.env["ir.config_parameter"].sudo()
    params.set_param(TOLERANCE, str(tolerance))
    params.set_param(ESCALATE, str(escalation))


def _dispatcher(c):
    if not hasattr(c, "b13_dispatcher"):
        c.b13_dispatcher = _user(c.env, "b13_disp%s" % c.n, [DISPATCHER])
    return c.b13_dispatcher


def _technician(c, user=None):
    partner = c.env["res.partner"].create({"name": "B13 Technician Contact %s" % c.n})
    vals = {
        "name": "B13 Technician %s" % c.n,
        "company_id": c.company.id,
        "work_contact_id": partner.id,
    }
    if "operating_unit_id" in c.env["hr.employee"]._fields:
        vals["operating_unit_id"] = c.ou.id
    if user:
        vals["user_id"] = user.id
    return c.env["hr.employee"].create(vals)


def _receipt(c, amount, day=None):
    """A confirmed cash M20 receipt with no field link: the technician quotes it."""
    return (
        c.env["fix.ar.receipt"]
        .sudo()
        .create(
            {
                "company_id": c.company.id,
                "operating_unit_id": c.ou.id,
                "branch_id": c.branch.id,
                "customer_id": c.customer.id,
                "amount": amount,
                "method": "cash",
                "receipt_date": day or c.today,
                "reference": "B13/%s/%s" % (c.n, amount),
                "state": "confirmed",
            }
        )
    )


def _recon(c, tech, counted, day=None, user=None, reason=None, quoted=None, quoted_amount=0.0):
    vals = {
        "employee_id": tech.id,
        "recon_date": day or c.today,
        "counted_amount": counted,
    }
    if reason:
        vals["variance_reason"] = reason
    if quoted:
        vals["quoted_receipt_ids"] = [(6, 0, [receipt.id for receipt in quoted])]
    if quoted_amount:
        vals["quoted_receipt_amount"] = quoted_amount
        vals["quoted_receipt_refs"] = "PAPER/%s" % c.n
    return c.env[RECON].with_user(user or _dispatcher(c)).create(vals)


def _submit(c, rec, user=None, reason=None):
    user = user or _dispatcher(c)
    if reason and not rec.variance_reason:
        rec.with_user(user).write({"variance_reason": reason})
    rec.with_user(user).action_submit()


def _confirm(c, rec, user=None):
    rec.with_user(user or c.mgr).action_confirm()


# ---------------------------------------------------------------- (a) reason
def test_a_a_tie_out_difference_needs_a_reason(so, jobs):
    c = jobs
    _params(c, tolerance=10.0, escalation=1000.0)
    tech = _technician(c)
    c.cash_due = 1000.0
    # 1,000 collected; 1,000 accepted (quoted receipt); 200 still counted
    rec = _recon(c, tech, 200.0, quoted=[_receipt(c, 1000.0)])
    assert rec.receipts_amount == 1000.0
    assert rec.receipts_variance == 200.0  # counted + accepted - collected
    with pytest.raises(UserError, match="FR-TRE-017"):
        _submit(c, rec)
    assert rec.state == "draft"
    _submit(c, rec, reason="Customer paid BDT 200 for a part not on the receipt")
    assert rec.state == "submitted" and rec.variance_state == "open"


# ---------------------------------------------------------------- (b) tolerance
def test_b_an_honest_day_ties_out_and_confirms(so, jobs):
    """M02-N2: everything handed in, nothing held: counted 0 + receipts 1,000
    = collected 1,000. The inverted formula made this a 1,000 shortfall."""
    c = jobs
    _params(c, tolerance=10.0, escalation=1000.0)
    tech = _technician(c)
    c.cash_due = 1000.0
    rec = _recon(c, tech, 0.0, quoted=[_receipt(c, 1000.0)])
    assert rec.receipts_variance == 0.0
    _submit(c, rec)
    assert rec.variance_state == "clear"
    _confirm(c, rec)
    assert rec.state == "confirmed" and rec.variance_state == "clear"
    assert not rec.shortfall_move_id and not rec.shortage_booked
    assert bal(c, c.acc["rider_shortage"]) == 0.0 and bal(c, c.acc["branch_cash"]) == 0.0


# ---------------------------------------------------------------- (c) escalation
def test_c_above_escalation_alerts_finance_and_posts_nothing_itself(so, jobs):
    c = jobs
    _params(c, tolerance=10.0, escalation=100.0)
    tech = _technician(c)
    c.cash_due = 1000.0
    rec = _recon(c, tech, 400.0, reason="Cash bag lost between customer and branch")
    _submit(c, rec)
    assert rec.receipts_variance == -600.0 and rec.variance_state == "open"
    _confirm(c, rec)
    assert rec.state == "confirmed"
    assert rec.activity_ids.filtered(lambda a: "escalated" in (a.summary or ""))
    # no Dr staff receivable / Cr drawer of its own (the drawer never held it)
    assert not rec.shortfall_move_id
    assert bal(c, c.acc["rider_shortage"]) == 0.0 and bal(c, c.acc["branch_cash"]) == 0.0


# ---------------------------------------------------------------- (d) block
def test_d_prior_open_variance_blocks_the_next_submit(so, jobs):
    c = jobs
    _params(c, tolerance=10.0, escalation=10000.0)
    tech = _technician(c)
    yesterday = c.today - timedelta(days=1)
    c.cash_due = 1000.0
    prior = _recon(c, tech, 500.0, day=yesterday, reason="Under investigation")
    _submit(c, prior)
    assert prior.state == "submitted" and prior.variance_state == "open"

    c.cash_due = 500.0
    today = _recon(c, tech, 500.0)
    with pytest.raises(UserError, match="FR-TRE-017") as err:
        _submit(c, today)
    message = str(err.value)
    assert "BRU-TRE-04" in message and prior.name in message
    assert today.state == "draft"

    Recon = c.env[RECON]
    assert Recon._fix_technician_has_open_variance(tech, before_day=c.today)
    assert not Recon._fix_technician_has_open_variance(tech, before_day=yesterday)


# ---------------------------------------------------------------- (e) self-confirm
def test_e_self_confirm_is_refused(so, jobs):
    c = jobs
    _params(c, tolerance=10.0, escalation=1000.0)
    tech_user = _user(c.env, "b13_tech%s" % c.n, [DISPATCHER])
    tech = _technician(c, user=tech_user)
    c.cash_due = 1000.0
    rec = _recon(c, tech, 1000.0, user=tech_user)
    _submit(c, rec, user=tech_user)
    with pytest.raises(AccessError, match="BRU-FSM-07"):
        _confirm(c, rec, user=tech_user)
    assert rec.state == "submitted"
    _confirm(c, rec, user=c.mgr)
    assert rec.state == "confirmed" and rec.confirmed_by_id == c.mgr


# ---------------------------------------------------------------- (f) tie-out
def test_f_receipts_count_quoted_receipts_and_paper_only(so, jobs):
    c = jobs
    _params(c, tolerance=10.0, escalation=1000.0)
    tech = _technician(c)
    quoted = _receipt(c, 250.0)
    _receipt(c, 999.0)  # nobody quotes it and no field order links it
    c.cash_due = 850.0
    rec = _recon(c, tech, 500.0, quoted=[quoted], quoted_amount=100.0)
    assert rec.receipts_amount == 350.0
    assert rec.receipts_variance == 0.0
    assert not rec._fix_field_receipts()
