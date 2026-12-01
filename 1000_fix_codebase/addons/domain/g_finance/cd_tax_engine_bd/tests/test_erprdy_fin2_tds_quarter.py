# ERP readiness round-2 finance journey (1 Dec 2026), N3 (P2): the quarterly
# TDS return could be filed before its quarter ended (the journey filed
# 2026-Q2, Oct-Dec 2026, on 1 Dec). A quarterly return reports the whole
# quarter: it is filed only once the quarter's last Dhaka day has passed.
# ruff: noqa: F811  (fixtures are imported and used as parameters)
from datetime import date, timedelta

import pytest
from odoo.addons.cd_tax_engine_bd.models import fix_tax_returns
from odoo.addons.cd_tax_engine_bd.tests.test_a08_m51_controls import (
    _deposited,
    _quarter,
    _refused,
    c,  # noqa: F401 - the shared fixture
)

pytestmark = [pytest.mark.tax, pytest.mark.financial]


def _on(monkeypatch, day):
    monkeypatch.setattr(fix_tax_returns, "_dhaka_today", lambda: day)


@pytest.fixture
def prepared(c):
    _deposited(c)
    ret = c.as_(c.acct)["fix.tds.return"].create({"quarter": _quarter(c)})
    ret.with_user(c.acct).action_prepare()
    assert ret.state == "prepared"
    return ret


def test_n3_tds_return_refused_inside_its_quarter(c, prepared, monkeypatch):
    from odoo.addons.cd_tax_engine_bd.models.fix_tax_compliance import quarter_bounds

    first, last = quarter_bounds(prepared.quarter)
    for day in (first, c.today, last):
        _on(monkeypatch, day)
        _refused(
            prepared.with_user(c.filer).action_file,
            "NBR-TDS-EARLY",
            match="before its quarter ends",
        )
        assert prepared.state == "prepared" and not prepared.filed_by_id
    # the day after the last day: filed
    _on(monkeypatch, last + timedelta(days=1))
    prepared.with_user(c.filer).action_file("NBR-TDS-ON-TIME")
    assert (prepared.state, prepared.filed_by_id) == ("filed", c.filer)


def test_n3_the_journey_case_2026_q2_on_1_december(c, prepared, monkeypatch):
    """The journey: 2026-Q2 (Oct-Dec 2026) filed on 1 Dec 2026 was accepted."""
    prepared.sudo()._guarded().write({"quarter": "2026-Q2"})
    _on(monkeypatch, date(2026, 12, 1))
    _refused(prepared.with_user(c.filer).action_file, "ACK-Q2", match="last day is 2026-12-31")
    _on(monkeypatch, date(2027, 1, 1))
    prepared.with_user(c.filer).action_file("ACK-Q2")
    assert prepared.state == "filed"


def test_n3_the_real_clock_is_a_dhaka_day():
    """The seam the guard reads is the Asia/Dhaka calendar day."""
    import pytz
    from odoo import fields

    now = pytz.utc.localize(fields.Datetime.now()).astimezone(pytz.timezone("Asia/Dhaka"))
    assert fix_tax_returns._dhaka_today() == now.date()
