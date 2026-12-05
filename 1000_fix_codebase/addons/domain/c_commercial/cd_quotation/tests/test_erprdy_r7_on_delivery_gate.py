# ruff: noqa: F811  (the c fixture is imported from the M36 suite)
# ERP readiness round 7 (CX P3, cx5 step 8r): a goods order's on-delivery
# billing share was invoiced while its delivery was only "confirmed" - the
# customer was billed for goods still in the warehouse. The on-delivery share
# is now refused until the quotation's delivery is done; milestone and
# on-completion shares are unchanged.
import pytest
from odoo.addons.cd_quotation.tests.test_a04_m36_controls import (  # noqa: F401  (fixtures)
    _sent_quote,
    c,
)
from odoo.addons.cd_quotation.tests.test_a04_m36_p2_fulfilment import _accept, _goods
from odoo.exceptions import UserError


def test_the_on_delivery_share_waits_for_the_delivery(c, monkeypatch):
    ptype = c.env["stock.picking.type"].search([("code", "=", "outgoing")], limit=1)
    if not ptype:
        pytest.skip("no outgoing operation type in this database")
    part = _goods(c, "R7 stocked part", 2500.0)
    q = _sent_quote(
        c,
        quote_type="project",
        picking_type_id=ptype.id,
        line_ids=[
            (
                0,
                0,
                {"product_id": part.id, "line_type": "goods", "quantity": 2, "unit_price": 2500.0},
            )
        ],
    )
    _accept(c, monkeypatch, q)
    q._ensure_billing_plan()
    share = q.billing_line_ids
    assert [(b.kind, b.pct) for b in share] == [("on_delivery", 100.0)]
    handoff = q.handoff_ids.filtered(lambda h: h.kind == "delivery")
    picking = c.env["stock.picking"].browse(handoff.res_id)
    assert picking.state not in ("done", "cancel")
    with pytest.raises(UserError, match="once its delivery is done"), c.env.cr.savepoint():
        share.action_invoice()
    assert share.state == "planned" and not share.invoice_id
    # the storekeeper delivers the goods; the share is billed
    picking.sudo().move_ids.write({"quantity": 2.0, "picked": True})
    picking.sudo()._action_done()
    assert picking.state == "done"
    share.action_invoice()
    assert share.state == "invoiced" and share.invoice_id


def test_an_on_delivery_share_with_no_delivery_is_refused(c, monkeypatch):
    q = _sent_quote(
        c,
        quote_type="project",
        line_ids=[
            (0, 0, {"description": "Fit-out", "line_type": "installation", "unit_price": 9000.0})
        ],
        billing_line_ids=[
            (0, 0, {"kind": "on_delivery", "pct": 50.0}),
            (0, 0, {"kind": "on_completion", "pct": 50.0}),
        ],
    )
    _accept(c, monkeypatch, q)
    on_delivery, on_completion = q.billing_line_ids.sorted("sequence")
    with pytest.raises(UserError, match="no delivery has been made"), c.env.cr.savepoint():
        on_delivery.action_invoice()
    # on completion is unchanged
    on_completion.action_invoice()
    assert on_completion.state == "invoiced"
