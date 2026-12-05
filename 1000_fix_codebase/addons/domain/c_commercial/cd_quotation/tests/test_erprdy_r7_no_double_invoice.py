# ruff: noqa: F811  (the c fixture is imported from the M36 suite)
# ERP readiness round 7 (CX5-1, P1 money): one accepted quotation was billed
# twice - once through a proforma converted to a tax invoice and once through
# its billing plan (either order). Both routes now count towards the one
# accepted total (BRU-QTE-10).
import itertools

import pytest
from odoo.addons.cd_quotation.tests.test_a04_m36_controls import (  # noqa: F401  (fixtures)
    _sent_quote,
    _user,
    c,
)
from odoo.addons.cd_quotation.tests.test_a04_m36_p2_fulfilment import _accept
from odoo.exceptions import UserError

_SEQ = itertools.count(1)


def _accepted_project(c, monkeypatch):
    q = _sent_quote(
        c,
        quote_type="project",
        line_ids=[
            (
                0,
                0,
                {
                    "description": "Office fit-out",
                    "line_type": "installation",
                    "unit_price": 20000.0,
                },
            )
        ],
        billing_line_ids=[
            (0, 0, {"kind": "milestone", "pct": 40.0, "note": "design signed"}),
            (0, 0, {"kind": "milestone", "pct": 60.0, "note": "handed over"}),
        ],
    )
    return _accept(c, monkeypatch, q)


def _biller(c):
    """The accountant who converts a proforma into the tax invoice."""
    return _user(c.env, "r7_biller_%d" % next(_SEQ), ["account.group_account_invoice"])


def _convert(c, pf):
    return pf.with_user(_biller(c)).action_convert_to_invoice()


def _issued_proforma(q):
    q.action_create_proforma()
    pf = q.proforma_ids.sorted("id")[-1:]
    pf.action_issue()
    assert pf.state == "issued"
    return pf


def test_a_converted_proforma_stops_the_plan_billing_it_again(c, monkeypatch):
    q = _accepted_project(c, monkeypatch)
    ceiling = q.accepted_total or q.amount_total
    pf = _issued_proforma(q)
    inv = _convert(c, pf)
    assert round(inv.total_payable, 2) == round(ceiling, 2)
    first = q.billing_line_ids.sorted("sequence")[:1]
    with pytest.raises(UserError, match="BRU-QTE-10"), c.env.cr.savepoint():
        first.action_invoice()
    with pytest.raises(UserError, match="invoiced in full"), c.env.cr.savepoint():
        q.action_create_proforma()
    assert q._fix_invoiced_total() == round(ceiling, 2)


def test_a_fully_planned_quotation_takes_no_proforma_and_converts_none(c, monkeypatch):
    q = _accepted_project(c, monkeypatch)
    early = _issued_proforma(q)  # raised before the plan billed anything
    for line in q.billing_line_ids.sorted("sequence"):
        line.action_invoice()
    ceiling = q.accepted_total or q.amount_total
    assert abs(q._fix_invoiced_total() - ceiling) <= 0.02
    with pytest.raises(UserError, match="BRU-QTE-10"), c.env.cr.savepoint():
        _convert(c, early)
    assert not early.invoice_id
    with pytest.raises(UserError, match="invoiced in full"), c.env.cr.savepoint():
        q.action_create_proforma()


def test_a_partial_plan_leaves_room_only_for_the_rest(c, monkeypatch):
    q = _accepted_project(c, monkeypatch)
    q.billing_line_ids.sorted("sequence")[:1].action_invoice()  # 40% billed
    pf = _issued_proforma(q)  # a full-value proforma would bill 140%
    with pytest.raises(UserError, match="BRU-QTE-10"), c.env.cr.savepoint():
        _convert(c, pf)
    # the plan's remaining 60% still bills normally
    q.billing_line_ids.sorted("sequence")[1:].action_invoice()
    assert q.billing_line_ids.mapped("state") == ["invoiced", "invoiced"]
