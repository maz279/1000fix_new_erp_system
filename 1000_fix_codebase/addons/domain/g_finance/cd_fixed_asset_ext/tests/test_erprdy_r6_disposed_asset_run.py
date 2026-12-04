"""ERP readiness round 6 (FIN4 NEW-FIN4-1, money): a depreciation run
COMPUTED before an asset was disposed of, posted after the disposal, charged
the disposed asset.

Real figures of the final finance journey (fix_real FA-001129, the car):
cost Tk 2,417,400 sold for its carrying amount plus Tk 50,000. The December
run had been computed with the car's line (Tk 30,139.38); the car was
disposed of on 30 Nov; posting December on 1 Jan charged the car again, and
the register-vs-GL check showed a Tk 30,139.38 variance on accumulated
depreciation of "Vans & Motorbikes".

Now the disposal removes the asset's lines from every computed (unposted)
run, and posting re-checks every line: an asset no longer in service or
fully depreciated is dropped with a note (a run left with nothing refuses).
After dispose-then-post the register equals the GL (0 variance). Real role
holders act: an accountant computes and posts, a DOFA-tier approver decides
the disposal from the M63 inbox.
"""

# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
from datetime import date

import pytest
from odoo.addons.cd_fixed_asset_ext.tests.test_a08_m49_controls import (  # noqa: F401
    _approve,
    _disposal,
    balance,
    c,
    dep_run,
    seam_asset,
)
from odoo.exceptions import UserError

CAR_COST = 2417400.0
NOV = date(2026, 11, 1)


def _car_and_van(c, *extra):
    car = seam_asset(c, gross=CAR_COST, purchase=date(2026, 1, 15), life=80, name="R6 Car")
    van = seam_asset(c, gross=120000.0, purchase=date(2026, 1, 15), life=12, name="R6 Van")
    for month in range(1, 11):  # January - October posted
        dep_run(c, car | van | c.env["fix.fixed.asset"].concat(*extra), month)
    run = c.as_(c.acc1)["fix.asset.depreciation.run"].create(
        {"period_start": NOV, "asset_ids": [(6, 0, (car | van).ids)], "book": "book"}
    )
    run.action_compute()
    assert set(run.line_ids.mapped("asset_id").ids) == {car.id, van.id}
    return car, van, run


def _dispose(c, car):
    nbv = round(car.gross - car.accumulated_depreciation, 2)
    d = _disposal(c, car, proceeds=round(nbv + 50000.0, 2), date=c.today)
    d.with_user(c.acc1).action_submit()
    tier = int(d.dofa_tier_required.split("_")[1])
    _approve(d, getattr(c, "t%d" % max(tier, 2)))
    d.with_user(c.acc2).action_post()
    assert car.state == "disposed" and d.gain_loss == 50000.0
    return d


def _no_variance(c):
    rows = c.env["fix.fixed.asset"].sudo()._fix_register_gl_reconciliation(c.co)
    return [r for r in rows if abs(r["variance"]) > 0.005]


def test_disposal_takes_the_asset_out_of_a_computed_run_and_the_register_equals_the_gl(c):
    car, van, run = _car_and_van(c)
    car_line = run.line_ids.filtered(lambda ln: ln.asset_id == car)
    assert car_line.amount > 0
    _dispose(c, car)
    # the computed run no longer carries the derecognised car
    run.invalidate_recordset()
    assert run.state == "computed"
    assert run.line_ids.mapped("asset_id") == van
    assert "R6 Car" in (run.note or "")
    # posted after the disposal: only the van is charged
    run.with_user(c.acc1).action_post()
    assert run.state == "posted"
    assert run.total_amount == 10000.0
    assert balance(c, c.a["expense"]) == round(
        sum(car.depreciation_line_ids.filtered(lambda ln: ln.state == "posted").mapped("amount"))
        + 11 * 10000.0,
        2,
    )
    assert not car.depreciation_line_ids.filtered(
        lambda ln: ln.state == "posted" and ln.period_start == NOV
    )
    assert _no_variance(c) == []
    assert balance(c, c.a["gain"]) == -50000.0


def test_posting_drops_a_line_whose_asset_left_service_since_it_was_computed(c):
    """The post-time re-check on its own: the asset leaves service by a path
    that did not touch the run (a lease end, a data fix); posting drops its
    line, and refuses a run left with nothing."""
    bike = seam_asset(c, gross=60000.0, purchase=date(2026, 1, 15), life=12, name="R6 Bike")
    car, van, run = _car_and_van(c, bike)
    bike_run = c.as_(c.acc1)["fix.asset.depreciation.run"].create(
        {"period_start": NOV, "asset_ids": [(6, 0, bike.ids)], "book": "book"}
    )
    bike_run.action_compute()
    assert bike_run.line_ids
    car.sudo()._guarded().write({"state": "disposed"})
    bike.sudo()._guarded().write({"state": "disposed"})
    run.with_user(c.acc1).action_post()
    assert run.state == "posted" and run.line_ids.mapped("asset_id") == van
    assert "R6 Car" in run.note
    with pytest.raises(UserError, match="nothing left to post"):
        bike_run.with_user(c.acc1).action_post()
    assert bike_run.state == "computed"
