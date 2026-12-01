# ruff: noqa: F811  (the storefront fixtures are imported and used as parameters)
"""A04 ERP audit, round 3 (30 Nov 2026) - M38 storefront.

  item 2  the storefront spends the promotions that price its orders: each
          promotion M11 applies by itself (and the checkout voucher) loses
          budget and a use at placement, a spent promotion refuses the order
          or prices without it, a line's units share the budget left, and a
          cancel or a refund gives it back (the concurrency proof, with two
          real connections, is cd_rate_card test_a04_erp_r3_promotion_lock)
  item 3  the legacy RMA (fix.storefront.rma) names its lines: never more
          units than were sold, counted across returns and RMAs; a refund of at
          most what the customer paid for them; one order returned by line or
          whole, never both, across both models
  item 4  the M38 consumers of pricing.book_activated / promotion_activated /
          price_changed and catalogue.item_activated re-price open carts, flag
          what can no longer be sold, check items for the storefront, and are
          idempotent

Every test runs as the storefront's users (assisted-sales clerk, operator,
cashier) against the ORM, and is built so only the new rule can refuse it.
"""

import itertools
from datetime import timedelta

import pytest
from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError

from libs.py.fix_events import publish

from .test_a04_c2_c13_storefront import (  # noqa: F401  (fixtures)
    _mk,
    _paid,
    published_item,
    released_card,
    w,
)

REFUSED = (UserError, ValidationError, AccessError)
_SEQ = itertools.count(1)


# ---------------------------------------------------------------- helpers
def _product(w, price=2173.91):
    n = next(_SEQ)
    p = w.env["product.template"].create(
        {"name": "A4R3 Cable %d" % n, "list_price": 1.0, "sale_ok": True}
    )
    p.product_variant_id.default_code = "A4R3-CBL-%d" % n
    released_card(w.env, p, price)
    published_item(w.env, p)
    return p


def _promo(w, value=10.0, products=None, voucher=False, **vals):
    """An active promotion M11 applies by itself (online), scoped to the
    products named (default: the storefront charger)."""
    n = next(_SEQ)
    today = fields.Date.context_today(w.env["res.partner"])
    items = (products or w.product).sudo().mapped("catalogue_item_id")
    promo = (
        w.env["fix.promotion"]
        .sudo()
        .create(
            dict(
                {
                    "name": "R3 promo %d" % n,
                    "code": "A4R3P%d" % n,
                    "discount_type": "percent",
                    "value": value,
                    "channel": "portal",
                    "valid_from": today - timedelta(days=1),
                    "valid_until": today + timedelta(days=10),
                    "storefront_voucher": voucher,
                    "company_id": w.env.company.id,
                    "catalogue_item_ids": [Command.set(items.ids)],
                },
                **vals,
            )
        )
    )
    promo._guarded().write({"state": "active"})
    return promo


def _cart(w, lines):
    """lines: [(product, qty)]"""
    cart = w.env["fix.storefront.cart"].with_user(w.clerk).create({"customer_id": w.customer.id})
    for product, qty in lines:
        w.env["fix.storefront.cart.line"].with_user(w.clerk).create(
            {"cart_id": cart.id, "product_id": product.id, "quantity": qty}
        )
    return cart


def _place(cart, **kw):
    return cart.action_place_order(shipping_method="branch_pickup", payment_rail="bkash", **kw)


def _goods(order):
    return order.sudo().line_ids.filtered(lambda ln: ln.line_type == "product")


def _delivered(w, lines):
    order = _paid(w, _place(_cart(w, lines)))
    order.with_user(w.operator).action_dispatch()
    order.with_user(w.operator).action_deliver()
    return order


# ================================================================ item 2
def test_r3_placement_spends_the_promotion_m11_applied(w):
    promo = _promo(w, 10.0, budget_amount=10000.0, max_uses=5)
    order = _place(_cart(w, [(w.product, 2)])).sudo()
    line = _goods(order)
    # 10% of 2,173.91 = 217.39 off each unit; the customer pays 2,250.00 a unit
    assert (line.unit_price_excl, line.unit_price, line.price_source) == (1956.52, 2250.0, "card")
    assert (promo.use_count, promo.budget_used) == (1, 434.78)
    [use] = order.promotion_use_ids
    assert (use.promotion_id, use.kind, use.order_line_id, use.amount, use.counts_use) == (
        promo,
        "auto",
        line,
        434.78,
        True,
    )
    # a second order spends a second use
    _place(_cart(w, [(w.product, 1)]))
    assert (promo.use_count, promo.budget_used) == (2, 652.17)


def test_r3_a_spent_cap_prices_the_next_order_without_it(w):
    promo = _promo(w, 10.0, max_uses=1)
    first = _place(_cart(w, [(w.product, 1)])).sudo()
    assert _goods(first).unit_price == 2250.0
    assert (promo.use_count, promo.state) == (1, "ended")
    second = _place(_cart(w, [(w.product, 1)])).sudo()
    assert _goods(second).unit_price == 2500.0 and not second.promotion_use_ids
    assert promo.use_count == 1


def test_r3_a_line_shares_the_budget_left(w):
    """BDT 300 of budget left: two units get 150.00 off each, not 217.39
    each (434.78 would overspend)."""
    promo = _promo(w, 10.0, budget_amount=300.0)
    order = _place(_cart(w, [(w.product, 2)])).sudo()
    assert _goods(order).unit_price_excl == 2023.91
    assert (promo.budget_used, promo.use_count, promo.state) == (300.0, 1, "ended")


def test_r3_a_promotion_the_order_would_overspend_refuses_it(w):
    """Two lines each fit what is left of the budget, together they do not:
    the order is refused under the promotion's lock, nothing is spent."""
    other = _product(w)
    promo = _promo(w, 10.0, products=w.product | other, budget_amount=300.0)
    cart = _cart(w, [(w.product, 1), (other, 1)])
    with (
        pytest.raises(UserError, match="Order not placed.*not enough budget"),
        w.env.cr.savepoint(),
    ):
        _place(cart)
    assert cart.state != "ordered"
    assert (promo.budget_used, promo.use_count, promo.state) == (0.0, 0, "active")


def test_r3_cancel_gives_the_promotion_back(w):
    promo = _promo(w, 10.0, max_uses=1, budget_amount=1000.0)
    order = _place(_cart(w, [(w.product, 1)]))
    assert (promo.use_count, promo.budget_used, promo.state) == (1, 217.39, "ended")
    order.with_user(w.operator).action_cancel(reason="customer changed mind")
    assert (promo.use_count, promo.budget_used, promo.state) == (0, 0.0, "active")
    use = order.sudo().promotion_use_ids
    assert (use.released_amount, use.use_released) == (217.39, True)
    # the next order is priced with it again; a replayed release gives nothing
    again = _place(_cart(w, [(w.product, 1)])).sudo()
    assert _goods(again).unit_price == 2250.0 and promo.use_count == 1
    order.sudo()._sf_release_promotions(why="replay")
    assert (promo.use_count, promo.budget_used) == (1, 217.39)


def test_r3_cancel_gives_the_voucher_back(w):
    voucher = _promo(w, 10.0, voucher=True, max_uses=3)
    order = _place(_cart(w, [(w.product, 2)]), voucher_code=voucher.code)
    assert (voucher.use_count, voucher.budget_used) == (1, 434.78)
    assert order.sudo().promotion_use_ids.mapped("kind") == ["voucher"]
    order.with_user(w.operator).action_cancel(reason="duplicate")
    assert (voucher.use_count, voucher.budget_used) == (0, 0.0)


def test_r3_a_refunded_line_return_gives_back_its_units_share(w):
    """A refunded return gives back the budget of the units it returned;
    the order's use comes back with its last discounted unit (the full M20
    path is cd_storefront_finance test_a04_erp_r3_books)."""
    promo = _promo(w, 10.0, budget_amount=5000.0)
    order = _delivered(w, [(w.product, 3)])
    assert (promo.use_count, promo.budget_used) == (1, 652.17)
    line = _goods(order)

    def refunded(qty):
        ret = (
            w.env["fix.storefront.return"]
            .with_user(w.operator)
            .create(
                {
                    "order_id": order.id,
                    "customer_id": order.customer_id.id,
                    "reason": "defective",
                    "line_ids": [Command.create({"order_line_id": line.id, "quantity": qty})],
                }
            )
        )
        ret.sudo()._guarded().write({"state": "refunded"})  # as the M20 credit note does
        return ret

    first = refunded(1)
    assert (promo.use_count, promo.budget_used) == (1, 434.78)
    assert first.sudo().promotion_released
    refunded(2)
    assert (promo.use_count, promo.budget_used) == (0, 0.0)


def test_r3_the_spend_ledger_is_the_servers(w):
    _promo(w, 10.0)
    order = _place(_cart(w, [(w.product, 1)]))
    use = order.sudo().promotion_use_ids
    with pytest.raises(REFUSED), w.env.cr.savepoint():
        use.with_user(w.operator).write({"released_amount": 217.39})
    with pytest.raises(REFUSED), w.env.cr.savepoint():
        w.env["fix.storefront.promotion.use"].with_user(w.operator).create(
            {"order_id": order.id, "promotion_id": use.promotion_id.id, "kind": "auto"}
        )


# ================================================================ item 3
def _rma(w, order, lines, user=None, **vals):
    return (
        w.env["fix.storefront.rma"]
        .with_user(user or w.operator)
        .create(
            dict(
                {
                    "order_id": order.id,
                    "customer_id": order.customer_id.id,
                    "reason": "warranty",
                    "line_ids": [
                        Command.create({"order_line_id": ln.id, "quantity": q}) for ln, q in lines
                    ],
                },
                **vals,
            )
        )
    )


def _return(w, order, lines):
    return (
        w.env["fix.storefront.return"]
        .with_user(w.operator)
        .create(
            {
                "order_id": order.id,
                "customer_id": order.customer_id.id,
                "reason": "defective",
                "line_ids": [
                    Command.create({"order_line_id": ln.id, "quantity": q}) for ln, q in lines
                ],
            }
        )
    )


def test_r3_an_rma_names_its_lines_and_refunds_what_they_cost(w):
    order = _delivered(w, [(w.product, 3)])
    line = _goods(order)
    rma = _rma(w, order, [(line, 1)])
    rl = rma.sudo().line_ids
    assert (rl.rma_id, rl.quantity, rl.unit_refund, rl.amount) == (rma, 1.0, 2500.0, 2500.0)
    assert rma.sudo().refund_amount == 2500.0  # defaults to what the lines cost
    assert rl.company_id == order.sudo().company_id
    with pytest.raises(ValidationError, match="lines returned"), w.env.cr.savepoint():
        rma.with_user(w.operator).write({"refund_amount": 2600.0})
    with pytest.raises(UserError), w.env.cr.savepoint():
        rl.with_user(w.operator).write({"unit_refund": 9999.0})
    # frozen once authorised
    rma.with_user(w.operator).action_approve()
    with pytest.raises(UserError, match="authorised"), w.env.cr.savepoint():
        rma.sudo().line_ids.write({"quantity": 2.0})


def test_r3_returns_and_rmas_together_never_take_back_more_than_sold(w):
    order = _delivered(w, [(w.product, 3)])
    line = _goods(order)
    _return(w, order, [(line, 2)])
    with pytest.raises(ValidationError, match="sold 3"), w.env.cr.savepoint():
        _rma(w, order, [(line, 2)])
    last = _rma(w, order, [(line, 1)])  # 2 + 1 = 3: the last unit
    assert last.sudo().line_ids.quantity == 1.0
    with pytest.raises(ValidationError, match="sold 3"), w.env.cr.savepoint():
        _return(w, order, [(line, 1)])
    # a rejected RMA frees its unit
    last.with_user(w.operator).action_reject(reason="not received")
    assert _return(w, order, [(line, 1)]).sudo().line_ids.quantity == 1.0


def test_r3_an_rma_refunds_what_the_customer_paid_net_of_the_voucher(w):
    voucher = _promo(w, 10.0, voucher=True)
    order = _paid(w, _place(_cart(w, [(w.product, 2)]), voucher_code=voucher.code))
    order.with_user(w.operator).action_dispatch()
    order.with_user(w.operator).action_deliver()
    rma = _rma(w, order, [(_goods(order), 1)])
    # 4,500.00 paid for 2: one unit refunds 2,250.00, never 2,500.00
    assert (rma.sudo().line_ids.unit_refund, rma.sudo().refund_amount) == (2250.0, 2250.0)
    with pytest.raises(ValidationError, match="lines returned"), w.env.cr.savepoint():
        rma.with_user(w.operator).write({"refund_amount": 2500.0})


def test_r3_one_order_is_returned_by_line_or_whole_across_both_models(w):
    order = _delivered(w, [(w.product, 3)])
    _rma(w, order, [(_goods(order), 1)])
    with pytest.raises(ValidationError, match="line by line"), w.env.cr.savepoint():
        w.env["fix.storefront.return"].with_user(w.operator).create(
            {
                "order_id": order.id,
                "customer_id": order.customer_id.id,
                "reason": "defective",
                "refund_amount": 100.0,
            }
        )
    other = _delivered(w, [(w.product, 1)])
    w.env["fix.storefront.return"].with_user(w.operator).create(
        {
            "order_id": other.id,
            "customer_id": other.customer_id.id,
            "reason": "defective",
            "refund_amount": 100.0,
        }
    )
    with pytest.raises(ValidationError, match="as a whole"), w.env.cr.savepoint():
        _rma(w, other, [(_goods(other), 1)])


def test_r3_a_return_line_belongs_to_one_return_or_one_rma(w):
    order = _delivered(w, [(w.product, 2)])
    line = _goods(order)
    rma = _rma(w, order, [(line, 1)])
    ret_order = _delivered(w, [(w.product, 1)])
    ret = _return(w, ret_order, [(_goods(ret_order), 1)])
    Line = w.env["fix.storefront.return.line"].with_user(w.operator)
    with pytest.raises(REFUSED), w.env.cr.savepoint():
        Line.create({"rma_id": rma.id, "return_id": ret.id, "order_line_id": line.id})
    with pytest.raises(REFUSED), w.env.cr.savepoint():
        Line.create({"order_line_id": line.id, "quantity": 1.0})
    with pytest.raises(UserError, match="stays on"), w.env.cr.savepoint():
        rma.sudo().line_ids.with_user(w.operator).write({"rma_id": False, "return_id": ret.id})
    # an RMA line names a line of its own order
    with pytest.raises(ValidationError, match="returns a line of order"), w.env.cr.savepoint():
        Line.create({"rma_id": rma.id, "order_line_id": _goods(ret_order).id, "quantity": 1.0})


# ================================================================ item 4
def _consumers(w):
    return w.env["fix.storefront.event.consumers"]


def _event(w, etype, model, res_id, payload):
    publish(w.env, etype, model, res_id, payload)
    row = (
        w.env["fix.event.outbox"]
        .sudo()
        .search([("event_type", "=", etype), ("aggregate_id", "=", res_id)], order="id desc")[:1]
    )
    return row._relay_event_dict()


def _card(w, product):
    return (
        w.env["fix.rate.card"]
        .sudo()
        .search([("product_code", "=", product.product_variant_id.default_code)], order="id desc")[
            :1
        ]
    )


def test_r3_a_price_change_reprices_open_carts_once(w):
    cart = _cart(w, [(w.product, 2)])
    ordered = _cart(w, [(w.product, 1)])
    order = _place(ordered)
    line = cart.sudo().line_ids
    assert line.unit_price == 2500.0
    card = _card(w, w.product)
    card._guarded().write({"unit_price": 2000.0})
    event = _event(
        w,
        "pricing.price_changed",
        "fix.rate.card",
        card.id,
        {"target_model": "fix.rate.card", "target_id": card.id, "product_code": card.product_code},
    )
    out = _consumers(w).consume_pricing_price_changed(event)
    line.invalidate_recordset()
    assert (line.unit_price_excl, line.unit_price, line.subtotal) == (2000.0, 2300.0, 4600.0)
    assert out["repriced"] == 1
    body = " ".join(cart.sudo().message_ids.mapped("body"))
    assert "BDT 2500.00 -&gt; BDT 2300.00" in body or "BDT 2500.00 -> BDT 2300.00" in body
    # an ordered cart keeps the price its order was placed at
    assert ordered.sudo().line_ids.unit_price == 2500.0
    assert _goods(order).unit_price == 2500.0
    # a replay changes nothing
    messages = len(cart.sudo().message_ids)
    again = _consumers(w).consume_pricing_price_changed(event)
    assert again["repriced"] == 0 and len(cart.sudo().message_ids) == messages


def test_r3_a_withdrawn_price_flags_the_cart_line(w):
    cart = _cart(w, [(w.product, 1)])
    card = _card(w, w.product)
    card._guarded().write({"state": "retired"})
    event = _event(
        w, "pricing.price_changed", "fix.rate.card", card.id, {"product_code": card.product_code}
    )
    out = _consumers(w).consume_pricing_price_changed(event)
    line = cart.sudo().line_ids
    assert out["flagged"] == 1 and line.price_issue
    assert line.unit_price == 2500.0  # kept, flagged - never silently re-set or deleted
    assert _consumers(w).consume_pricing_price_changed(event)["flagged"] == 0  # idempotent


def test_r3_a_promotion_going_live_reprices_open_carts(w):
    cart = _cart(w, [(w.product, 1)])
    promo = _promo(w, 10.0)
    event = _event(
        w, "pricing.promotion_activated", "fix.promotion", promo.id, {"code": promo.code}
    )
    assert _consumers(w).consume_pricing_promotion_activated(event)["repriced"] == 1
    assert cart.sudo().line_ids.unit_price == 2250.0
    voucher = _promo(w, 20.0, voucher=True)
    skipped = _consumers(w).consume_pricing_promotion_activated(
        _event(w, "pricing.promotion_activated", "fix.promotion", voucher.id, {})
    )
    assert "skipped" in skipped and cart.sudo().line_ids.unit_price == 2250.0


def test_r3_a_book_going_live_reprices_the_company_carts(w):
    cart = _cart(w, [(w.product, 1)])
    _card(w, w.product)._guarded().write({"unit_price": 2000.0})
    event = {"event_type": "pricing.book_activated", "company_id": w.env.company.id}
    out = _consumers(w).consume_pricing_book_activated(event)
    assert out["repriced"] >= 1 and cart.sudo().line_ids.unit_price == 2300.0


def _category(w):
    Category = w.env["product.category"].sudo()
    return Category.search([], limit=1) or Category.create({"name": "A4R3 Parts"})


def _approved_item(w, priced=True):
    n = next(_SEQ)
    product = w.env["product.template"].create(
        {"name": "A4R3 New Item %d" % n, "sale_ok": True, "name_bn": "নতুন %d" % n}
    )
    product.product_variant_id.default_code = "A4R3-NEW-%d" % n
    if priced:
        released_card(w.env, product, 1000.0)
    author = _mk(w.env, "a4r3_cat_author_%d" % n)
    item = (
        w.env["fix.catalogue.item"]
        .with_user(author)
        .sudo()
        .create(
            {
                "product_tmpl_id": product.id,
                "item_type": "part",
                "vat_class": "standard_15",
                "revenue_recognition": "on_delivery",
                "category_id": _category(w).id,
            }
        )
    )
    approver = _mk(w.env, "a4r3_cat_approver_%d" % n)
    item._guarded().write({"state": "approved", "is_published": False, "approved_by": approver.id})
    return item, approver


def test_r3_an_activated_item_is_checked_for_the_storefront(w):
    item, approver = _approved_item(w, priced=False)
    event = _event(
        w,
        "catalogue.item_activated",
        "fix.catalogue.item",
        item.id,
        dict(item._payload(), approved_by_id=approver.id),
    )
    out = _consumers(w).consume_catalogue_item_activated(event)
    assert out["ready"] is False and "no released M11 storefront price" in out["gaps"]
    acts = item.activity_ids.filtered(lambda a: (a.summary or "").startswith("Storefront:"))
    assert acts.summary == "Storefront: not publishable yet"
    # replay: nothing changes, no second task
    assert _consumers(w).consume_catalogue_item_activated(event)["changed"] is False
    assert len(item.activity_ids.filtered(lambda a: "Storefront" in (a.summary or ""))) == 1
    # its price is released: the price change makes it ready, the approver is asked
    card = released_card(w.env, item.product_tmpl_id, 1000.0)
    _consumers(w).consume_pricing_price_changed(
        _event(
            w,
            "pricing.price_changed",
            "fix.rate.card",
            card.id,
            {"product_code": card.product_code},
        )
    )
    assert item.storefront_ready and not item.storefront_gaps
    [act] = item.activity_ids.filtered(lambda a: (a.summary or "").startswith("Storefront:"))
    assert act.summary == "Storefront: ready to publish" and act.user_id == approver


def test_r3_consumers_run_from_the_relay_only(w):
    with pytest.raises(UserError, match="event relay"), w.env.cr.savepoint():
        _consumers(w).with_user(w.operator).consume_pricing_book_activated({})


def test_r3_the_relay_delivers_a_price_change_to_the_storefront(w):
    cart = _cart(w, [(w.product, 1)])
    card = _card(w, w.product)
    card._guarded().write({"unit_price": 2000.0})
    publish(
        w.env,
        "pricing.price_changed",
        "fix.rate.card",
        card.id,
        {"target_model": "fix.rate.card", "target_id": card.id, "product_code": card.product_code},
    )
    w.env["fix.event.outbox"].sudo().cron_relay()
    sub = w.env.ref("cd_storefront.consumer_storefront_price_changed")
    delivery = (
        w.env["fix.event.consumer.delivery"]
        .sudo()
        .search([("subscription_id", "=", sub.id)], order="id desc", limit=1)
    )
    assert delivery.state == "done", delivery.last_error
    assert cart.sudo().line_ids.unit_price == 2300.0


# ================================================================ wiring
class TestDeployment:
    def test_wiring(self, odoo_env):
        env = odoo_env
        Consumer = env["fix.event.consumer"].sudo()
        for xmlid, etype, method in (
            (
                "consumer_storefront_book_activated",
                "pricing.book_activated",
                "consume_pricing_book_activated",
            ),
            (
                "consumer_storefront_promotion_activated",
                "pricing.promotion_activated",
                "consume_pricing_promotion_activated",
            ),
            (
                "consumer_storefront_price_changed",
                "pricing.price_changed",
                "consume_pricing_price_changed",
            ),
            (
                "consumer_storefront_item_activated",
                "catalogue.item_activated",
                "consume_catalogue_item_activated",
            ),
        ):
            sub = env.ref("cd_storefront.%s" % xmlid)
            assert (sub.event_type, sub.model, sub.method, sub.active) == (
                etype,
                "fix.storefront.event.consumers",
                method,
                True,
            )
            assert hasattr(env[sub.model], method)
            assert (
                Consumer.search_count([("event_type", "=", etype), ("model", "=", sub.model)]) == 1
            )
        acl = (
            env["ir.model.access"]
            .sudo()
            .search([("model_id.model", "=", "fix.storefront.promotion.use")])
        )
        assert acl and not acl.filtered(lambda a: a.perm_write or a.perm_create or a.perm_unlink)
        assert not acl.filtered(lambda a: a.group_id == env.ref("base.group_portal"))
        assert env.ref("cd_storefront.rule_fix_storefront_promotion_use_company")
        assert "rma_id" in env["fix.storefront.return.line"]._fields
        assert "line_ids" in env["fix.storefront.rma"]._fields
        assert "promotion_released" in env["fix.storefront.rma"]._fields
        for name in ("consume", "release", "_fix_lock_budget"):
            assert hasattr(env["fix.promotion"], name)
