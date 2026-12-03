# ERP readiness round 4 (3 Dec 2026), fin3 ASOF-CANCEL: the as-of AR proof,
# ageing and snapshot dropped an invoice CANCELLED or a receipt REVERSED after
# the as-of day from that day's view (a November receipt reversed on 2 Dec put
# the 30-Nov proof out by -7,777 and would refuse the November close), while
# the GL as of the day did not move.
#
# The cancellation / reversal date is now recorded and a document counts as
# live on every day before it. The tests book the 30-Nov position, reverse
# the receipt and cancel the invoice today, and prove the 30-Nov proof still
# holds (GL = sub-ledger = ageing = snapshot), and today's too. Real role
# holders act: accountants raise, issue and reverse; a finance manager who
# neither raised nor issued the invoice cancels it.
# ruff: noqa: F811  (fixtures are imported and used as parameters)
from datetime import date, timedelta

import pytest
from odoo.addons.cd_billing_engine.tests.test_a08_m20_controls import (  # noqa: F401 (fixture)
    as_,
    c,
    c_raw,
    inv,
    rcpt,
)
from odoo.addons.cd_billing_engine.tests.test_erprdy_fin2_ar_asof import (
    _ageing_total,
    _ar_proof_row,
    _gl,
    _subledger,
)

pytestmark = [pytest.mark.financial]
D30 = date(2026, 11, 30)


@pytest.fixture
def reversed_book(c):
    """30 November (fin3's day): an invoice of 11,500 and an unapplied
    receipt of 7,777. Today (December): the receipt is reversed (cheque
    bounced) and the invoice cancelled."""
    from odoo.addons.cd_billing_engine.models.fix_ar_engine import _dhaka_today

    today = _dhaka_today()
    d0 = D30 if today > D30 else today - timedelta(days=1)
    i1 = inv(c, taxable=10000.0, when=d0)
    r1 = rcpt(c, c.acct, 7777.0, receipt_date=d0)
    before = {
        "control": _gl(c, c.acc["ar"], d0),
        "parts": _subledger(c, d0),
        "ageing": _ageing_total(c, d0),
    }
    r1.with_user(c.acct2).action_reverse("cheque bounced")
    i1.with_user(c.mgr).action_cancel(reason="raised on the wrong customer")
    return d0, today, before, i1, r1


def test_r4_cancel_and_reversal_dates_are_recorded(reversed_book):
    d0, today, _before, i1, r1 = reversed_book
    assert i1.state == "cancelled" and i1.cancelled_date == today
    assert r1.state == "reversed" and r1.reversed_date == today
    assert r1._fix_live_on(d0) and not r1._fix_live_on(today)


def test_r4_the_30_nov_ar_proof_holds_after_a_later_reversal_and_cancellation(reversed_book, c):
    d0, _today, before, _i1, _r1 = reversed_book
    assert before["control"] == 3723.0  # 11,500 - 7,777
    assert round(sum(before["parts"].values()), 2) == before["control"]
    # the GL of 30 Nov does not move ...
    assert _gl(c, c.acc["ar"], d0) == 3723.0
    # ... and neither does its sub-ledger
    parts = _subledger(c, d0)
    assert parts == before["parts"]
    assert parts["open_invoices"] == 11500.0
    assert parts["unapplied_receipts"] == -7777.0
    assert round(sum(parts.values()), 2) == 3723.0
    assert _ageing_total(c, d0) == 3723.0 == before["ageing"]
    snap = as_(c, c.acct)["fix.ar.aging.snapshot"].create(
        {"company_id": c.company.id, "as_of_date": d0}
    )
    snap.action_capture()
    assert round(snap.total_open, 2) == 3723.0
    row = _ar_proof_row(c, d0)
    assert row["control"] == row["subledger"] == 3723.0 and row["variance"] == 0.0


def test_r4_todays_ar_proof_drops_the_cancelled_and_reversed_documents(reversed_book, c):
    _d0, today, _before, _i1, _r1 = reversed_book
    control = _gl(c, c.acc["ar"], today)
    assert control == 0.0  # 3,723 + 7,777 reinstated - 11,500 cancelled
    for as_of in (today, None):
        parts = _subledger(c, as_of)
        assert parts["open_invoices"] == 0.0
        assert parts["unapplied_receipts"] == 0.0
        assert round(sum(parts.values()), 2) == control
    assert _ageing_total(c, today) == control
    snap = as_(c, c.acct)["fix.ar.aging.snapshot"].create(
        {"company_id": c.company.id, "as_of_date": today}
    )
    snap.action_capture()
    assert round(snap.total_open, 2) == 0.0
    row = _ar_proof_row(c, today)
    assert row["variance"] == 0.0
