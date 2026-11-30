# ERP readiness wave (30 Nov 2026), fin stream D10 (P2): the register's
# "Monthly Depreciation" column showed gross / life whatever the asset had
# been through. It is the charge the next run makes, by the method the run
# uses (remaining straight line of the carrying amount, IAS 16.50).
# ruff: noqa: F811  (fixtures are imported and used as parameters)
import pytest
from odoo.addons.cd_fixed_asset_ext.tests.test_a08_m49_controls import (  # noqa: F401 (fixture)
    _approve,
    _reval,
    c,
    dep_run,
    seam_asset,
)

pytestmark = [pytest.mark.financial]


def test_d10_monthly_column_is_the_next_runs_charge(c):
    a = seam_asset(c)  # 120,000 over 12 months
    assert a.monthly_depreciation == 10000.0
    dep_run(c, a, 1)
    rv = _reval(c, a)
    rv.with_user(c.acc1).action_submit()
    _approve(rv, c.t4)
    rv.with_user(c.acc2).action_post()
    a.invalidate_recordset()
    assert a.book_nbv == 150000.0
    # 150,000 carried over the 11 months left, not 120,000 / 12
    expected = a._book_amount(a._next_book_period())
    assert round(expected, 2) == round(150000.0 / 11, 2)
    assert a.monthly_depreciation == expected
    run = dep_run(c, a, 2)
    charged = run.line_ids.filtered(lambda ln: ln.asset_id == a and ln.book == "book")
    if charged:
        assert round(sum(charged.mapped("amount")), 2) == round(expected, 2)
