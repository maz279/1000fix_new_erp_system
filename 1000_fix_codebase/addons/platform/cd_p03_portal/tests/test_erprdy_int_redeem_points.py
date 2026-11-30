# ruff: noqa: F811 - pytest fixtures imported from the suites that define them
# ERP readiness integration (30 Nov 2026), item 3: loyalty redemption is
# reachable from the screens. cx built fix.ar.invoice.action_redeem_loyalty_points
# (D4) but no screen offered it. The A08 invoice close-out list (M20) and the M04
# collection counter (the order's bill) now call it through /p03/model/action,
# as the people who do the work. Who may redeem: the billing role
# (account.group_account_invoice) and the counter cashier
# (cd_front_desk.group_fd_cashier); a plain employee or a front-desk agent
# without the cashier role is refused and nothing is deducted.
import types

import pytest
from odoo.addons.cd_billing_engine.tests.test_a08_m20_controls import (  # noqa: F401
    as_,
    c,
    c_raw,
    inv,
)
from odoo.addons.cd_loyalty.tests.test_erprdy_loyalty_gl import _configure, loy  # noqa: F401

CASHIER = "cd_front_desk.group_fd_cashier"


@pytest.fixture
def action(c):
    import odoo.addons.cd_p03_portal.controllers.p03_generic_api as g

    ctl = g.P03GenericApiController()
    fn = getattr(
        g.P03GenericApiController.model_action,
        "original_endpoint",
        g.P03GenericApiController.model_action,
    )
    old = getattr(g, "request", None)
    holder = types.SimpleNamespace(env=None)
    g.request = holder

    def call(user, model, ids, method, **kwargs):
        holder.env = as_(c, user)
        return fn(ctl, model=model, ids=ids, method=method, kwargs=kwargs)

    try:
        yield call
    finally:
        g.request = old


def _user(c, login, *groups):
    env = c.env
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "%s %s" % (login, c.tag),
                "login": "%s-%s@redeem.test" % (login, c.tag),
                "company_id": c.company.id,
                "company_ids": [(6, 0, c.company.ids)],
                "assigned_operating_unit_ids": [(6, 0, c.ou.ids)],
                "default_operating_unit_id": c.ou.id,
                "group_ids": [(6, 0, [env.ref(g).id for g in ("base.group_user", *groups)])],
            }
        )
    )


def _order_bill(c):
    """An issued bill raised from a service order of the customer."""
    env = c.env
    entity = env["fix.entity"].create(
        {
            "code": "RD%s" % c.tag[:3],
            "legal_name": "Redeem %s Ltd" % c.tag,
            "company_id": c.company.id,
        }
    )
    branch = env["fix.branch"].create(
        {
            "code": "RB%s" % c.tag[:3],
            "name": "Redeem Branch %s" % c.tag,
            "entity_id": entity.id,
            "operating_unit_id": c.ou.id,
        }
    )
    brand = env["fix.brand"].create({"name": "RedeemBrand %s" % c.tag, "code": "R%s" % c.tag[:3]})
    model = env["fix.device.model"].create(
        {"brand_id": brand.id, "name": "RB-1", "device_type": "laptop"}
    )
    device = env["fix.device"].create(
        {
            "serial_number": "SN-RDM-%s" % c.tag,
            "device_model_id": model.id,
            "owner_id": c.customer.id,
        }
    )
    order = env["fix.service.order"].create(
        {
            "customer_id": c.customer.id,
            "branch_id": branch.id,
            "device_id": device.id,
            "fault_description": "Hinge",
            "company_id": c.company.id,
        }
    )
    bill = inv(c)
    bill.sudo()._guarded().write({"source_model": "fix.service.order", "source_id": order.id})
    return order, bill


def test_redeem_points_from_the_a08_invoice_screen(loy, action):
    c = loy
    _configure(c)
    invoice = inv(c)
    res = action(
        c.billing, "fix.ar.invoice", [invoice.id], "action_redeem_loyalty_points", points=200
    )
    assert res["success"] is True, res
    assert res["result"]["amount"] == 100.0
    invoice.invalidate_recordset()
    assert invoice.amount_residual == 11400.0
    assert c.account.points_balance == 800


def test_redeem_points_role_gate_on_the_screen(loy, action):
    c = loy
    _configure(c)
    invoice = inv(c)
    desk = _user(c, "desk", "cd_rbac_ext.group_ws_front_desk")
    for who in (c.plain, desk):
        res = action(
            who, "fix.ar.invoice", [invoice.id], "action_redeem_loyalty_points", points=200
        )
        assert res["success"] is False, (who.login, res)
    assert c.account.points_balance == 1000
    invoice.invalidate_recordset()
    assert invoice.amount_residual == 11500.0
    cashier = _user(c, "cashier", CASHIER)
    res = action(
        cashier, "fix.ar.invoice", [invoice.id], "action_redeem_loyalty_points", points=200
    )
    assert res["success"] is True, res
    assert c.account.points_balance == 800


def test_redeem_points_from_the_m04_collection_counter(loy, action):
    c = loy
    _configure(c)
    order, bill = _order_bill(c)
    cashier = _user(c, "cashier", CASHIER)
    # a plain employee may not spend the customer's points
    res = action(
        c.plain, "fix.service.order", [order.id], "action_redeem_loyalty_points", points=200
    )
    assert res["success"] is False
    assert c.account.points_balance == 1000
    res = action(
        cashier, "fix.service.order", [order.id], "action_redeem_loyalty_points", points=200
    )
    assert res["success"] is True, res
    bill.invalidate_recordset()
    assert bill.amount_residual == 11400.0
    assert c.account.points_balance == 800
    redemption = c.env["fix.loyalty.bill.redemption"].search([("invoice_id", "=", bill.id)])
    assert redemption.redeemed_by_id == cashier and redemption.service_order_id == order


def test_redeem_points_on_an_order_without_an_issued_bill_is_refused(loy, action):
    c = loy
    _configure(c)
    order, bill = _order_bill(c)
    bill.sudo()._guarded().write({"source_id": order.id + 10_000_000})
    cashier = _user(c, "cashier", CASHIER)
    res = action(
        cashier, "fix.service.order", [order.id], "action_redeem_loyalty_points", points=200
    )
    assert res["success"] is False and "no issued bill" in res["error"]
    assert c.account.points_balance == 1000
