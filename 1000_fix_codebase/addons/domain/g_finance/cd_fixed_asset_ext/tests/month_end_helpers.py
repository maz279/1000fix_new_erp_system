# Round 4 "Month-end only" test helper, shared by the M49 and rental suites.
def running_month_closed(monkeypatch, env):
    """Round 4 "Month-end only": a test that posts the running month's
    depreciation as an accountant runs on the first day that month may post
    (the day after its last Dhaka business day). Only the month-end gate's
    clock moves; the period gate keeps the real date."""
    from odoo.addons.cd_fixed_asset_ext.models import fix_asset_depreciation as dep
    from odoo.addons.cd_fixed_asset_ext.models.fix_asset_common import (
        dhaka_today,
        first_posting_day,
        month_start,
    )

    day = first_posting_day(env, month_start(dhaka_today(env)))
    monkeypatch.setattr(dep, "dhaka_today", lambda _env: day)
    return day
