"""ERP readiness round 4 (3 Dec 2026): depreciation posts at month end only.

Owner decision "Month-end only": the monthly depreciation run (and the
register's Accrue Month, which posts the running month) may post a month
only after that month's last Dhaka business day has passed. A finance
manager may post earlier with a written reason, kept on the run (reason,
who, when, chatter). Everyone else is refused with the first allowed day.
The monthly job prepares the latest month that may post, never the running
one early. Real role holders act: an accountant and a finance manager.
"""

# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
from datetime import date, timedelta

import pytest
from odoo import fields
from odoo.addons.cd_fixed_asset_ext.models import fix_asset_depreciation as dep_mod
from odoo.addons.cd_fixed_asset_ext.models.fix_asset_common import (
    first_posting_day,
    last_business_day,
    month_start,
)
from odoo.addons.cd_fixed_asset_ext.tests.test_a08_m49_controls import (  # noqa: F401
    balance,
    c,
    seam_asset,
)
from odoo.exceptions import UserError

NOV = date(2026, 11, 1)  # 30 Nov 2026 is a Monday: November may post from 1 Dec


def _today(monkeypatch, day):
    monkeypatch.setattr(dep_mod, "dhaka_today", lambda env: day)


def _computed_run(c, asset, user, period=NOV):
    run = c.as_(user)["fix.asset.depreciation.run"].create(
        {"period_start": period, "asset_ids": [(6, 0, asset.ids)], "book": "book"}
    )
    run.action_compute()
    assert run.line_ids, run.note
    return run


def test_the_last_business_day_skips_the_weekend_and_company_holidays(c):
    # 31 Oct 2026 is a Saturday and 30 Oct a Friday (Bangladesh weekend)
    oct_ = date(2026, 10, 1)
    base = last_business_day(c.env, oct_)
    assert base.weekday() not in (4, 5) and base <= date(2026, 10, 29)
    calendar = c.env["fix.working.calendar"].sudo().create({"name": "R4 company calendar"})
    c.env["fix.working.calendar.holiday"].sudo().create(
        {"calendar_id": calendar.id, "name": "R4 closure", "date_from": base, "date_to": base}
    )
    assert last_business_day(c.env, oct_) < base
    assert first_posting_day(c.env, oct_) == last_business_day(c.env, oct_) + timedelta(days=1)
    # a branch's own calendar closes only that branch, not the company's month
    branch_cal = c.env["fix.working.calendar"].sudo().search([("branch_id", "!=", False)], limit=1)
    if branch_cal:
        nov_last = last_business_day(c.env, NOV)
        c.env["fix.working.calendar.holiday"].sudo().create(
            {
                "calendar_id": branch_cal.id,
                "name": "R4 branch closure",
                "date_from": nov_last,
                "date_to": nov_last,
            }
        )
        assert last_business_day(c.env, NOV) == nov_last


def test_an_accountant_cannot_post_a_month_before_its_last_business_day(c, monkeypatch):
    asset = seam_asset(c, purchase=date(2026, 1, 15))
    run = _computed_run(c, asset, c.acc1)
    _today(monkeypatch, date(2026, 11, 26))
    with pytest.raises(UserError, match=r"month end only.*2026-11 may post from 01 Dec 2026"):
        run.with_user(c.acc1).action_post()
    # a reason typed by an accountant does not open it either
    run.with_user(c.acc1).write({"early_post_reason": "Auditor visit needs the November charge"})
    with pytest.raises(UserError, match="may post from 01 Dec 2026"):
        run.with_user(c.acc1).action_post()
    assert run.state == "computed" and not run.move_ids
    assert balance(c, c.a["expense"]) == 0.0
    # once the last business day has passed, the accountant posts it
    _today(monkeypatch, date(2026, 12, 1))
    run.with_user(c.acc1).action_post()
    assert run.state == "posted" and run.move_ids
    assert balance(c, c.a["expense"]) == 10000.0  # 120,000 over 12 months
    assert not run.early_post_by_id and not run.early_post_at


def test_a_finance_manager_posts_early_only_with_a_written_reason_kept_on_the_run(c, monkeypatch):
    asset = seam_asset(c, purchase=date(2026, 1, 15))
    run = _computed_run(c, asset, c.mgr)
    _today(monkeypatch, date(2026, 11, 26))
    with pytest.raises(UserError, match="write the reason"):
        run.with_user(c.mgr).action_post()
    reason = "Bank covenant pack needs November depreciation on 27 Nov"
    run.with_user(c.mgr).write({"early_post_reason": reason})
    run.with_user(c.mgr).action_post()
    assert run.state == "posted" and run.move_ids
    assert balance(c, c.a["expense"]) == 10000.0
    assert run.early_post_by_id == c.mgr and run.early_post_at
    assert run.early_post_reason == reason
    logged = run.message_ids.filtered(lambda m: reason in (m.body or ""))
    assert logged and "Posted before month end" in logged[0].body
    # the logged reason is frozen with the posted run
    with pytest.raises(UserError):
        run.with_user(c.mgr).write({"early_post_reason": "changed afterwards"})


def test_accrue_month_of_the_running_month_is_refused_with_the_first_allowed_day(c, monkeypatch):
    asset = seam_asset(c, purchase=date(2026, 1, 15))
    running = month_start(fields.Date.context_today(asset))
    _today(monkeypatch, running)
    allowed = first_posting_day(c.env, running).strftime("%d %b %Y")
    with pytest.raises(UserError, match="may post from %s" % allowed):
        asset.with_user(c.acc1).action_accrue_month()
    assert not asset.depreciation_line_ids.filtered(lambda ln: ln.state == "posted")
    # the finance manager's written reason travels with the call
    asset.with_user(c.mgr).with_context(
        fix_depreciation_early_reason="Asset sold next week; charge this month now"
    ).action_accrue_month()
    run = asset.depreciation_line_ids.filtered(lambda ln: ln.state == "posted").run_id
    assert run.early_post_by_id == c.mgr and "sold next week" in run.early_post_reason


def test_the_monthly_job_prepares_the_closed_month_never_the_running_one(c, monkeypatch):
    assert dep_mod.latest_postable_month(c.env, date(2026, 11, 26)) == date(2026, 10, 1)
    assert dep_mod.latest_postable_month(c.env, date(2026, 12, 1)) == NOV
    seam_asset(c, purchase=date(2026, 1, 15))
    _today(monkeypatch, date(2026, 12, 1))
    Run = c.env["fix.asset.depreciation.run"].sudo()
    Run._cron_prepare_monthly_runs()
    runs = Run.search([("company_id", "=", c.co.id)])
    assert runs and set(runs.mapped("period_start")) == {NOV}
    assert "posted" not in runs.mapped("state")
    # a new run defaults to the latest month that may post
    assert c.as_(c.acc1)["fix.asset.depreciation.run"].new({}).period_start == NOV
