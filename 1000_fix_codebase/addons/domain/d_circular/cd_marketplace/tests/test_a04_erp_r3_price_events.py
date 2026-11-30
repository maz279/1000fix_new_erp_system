"""A04 ERP audit, round 3 (30 Nov 2026), stream R3-1: M12 consumes the M11 /
M37 price events (pricing.book_activated, pricing.price_changed,
pricing.promotion_activated, catalogue.item_activated).

The events are raised by the real M11 transitions (a floor change and a
promotion approved from the M63 inbox) and delivered by the real relay. A
live listing whose catalogue part's M11 floor now exceeds its price is
flagged and paused, and cannot be resumed until its price clears the floor; a
listing above the floor is left live; a replay changes nothing. Real users,
the live ORM, rolled back."""

import itertools
import types
import uuid
from datetime import timedelta

import pytest
from odoo import Command, fields
from odoo.addons.cd_workflow_engine.tests.approval_helpers import approve_via_inbox
from odoo.exceptions import AccessError, UserError

TAG = "R3M-%s" % uuid.uuid4().hex[:6].upper()
_SEQ = itertools.count(1)
OFFICER = "cd_rate_card.group_pricing_officer"
RELEASER = "cd_rate_card.group_price_releaser"
OPERATOR = "cd_marketplace.group_marketplace_operator"
CONSUMER = "fix.marketplace.price.consumers"


@pytest.fixture
def m(odoo_env):
    env = odoo_env
    env["ir.config_parameter"].sudo().set_param("cd_rate_card.margin_floor_pct", "0")
    users = env["res.users"].with_context(no_reset_password=True)

    def user(tag, *groups):
        n = next(_SEQ)
        return users.create(
            {
                "name": "%s %s %d" % (TAG, tag, n),
                "login": "%s.%s.%d@r3.test" % (TAG.lower(), tag, n),
                "group_ids": [
                    Command.set([env.ref("base.group_user").id] + [env.ref(g).id for g in groups])
                ],
            }
        )

    x = types.SimpleNamespace(env=env)
    x.today = fields.Date.context_today(env["res.users"])
    x.officer = user("officer", OFFICER)
    x.releaser = user("releaser", RELEASER)
    x.operator = user("operator", OPERATOR)
    x.category = env["product.category"].create({"name": "%s Screens" % TAG})
    x.seller = env["fix.marketplace.seller"].create(
        {
            "name": "%s Shop" % TAG,
            "partner_id": env["res.partner"].create({"name": "%s Shop" % TAG}).id,
            "category_ids": [Command.set(x.category.ids)],
        }
    )
    x.seller.write({"kyc_status": "verified", "cfo_approved": True})
    return x


def _part(m):
    code = "%s-%d" % (TAG, next(_SEQ))
    product = m.env["product.product"].create({"name": "Panel %s" % code, "default_code": code})
    item = m.env["fix.catalogue.item"].search(
        [("product_tmpl_id", "=", product.product_tmpl_id.id)], limit=1
    ) or m.env["fix.catalogue.item"].create(
        {"product_tmpl_id": product.product_tmpl_id.id, "item_type": "part"}
    )
    return product, item


def _live_listing(m, item, price):
    listing = m.env["fix.marketplace.listing"].create(
        {
            "name": "%s listing %d" % (TAG, next(_SEQ)),
            "seller_id": m.seller.id,
            "category_id": m.category.id,
            "list_price": price,
        }
    )
    m.env["fix.seller.stock"].create(
        {
            "listing_id": listing.id,
            "sku": "SKU-%d" % next(_SEQ),
            "part_id": item.id,
            "qty_on_hand": 5,
        }
    )
    listing._guarded().write({"state": "active"})  # approved through M63 elsewhere
    return listing


def _relay(m, event_type, aggregate_id):
    event = m.env["fix.event.outbox"].search(
        [("event_type", "=", event_type), ("aggregate_id", "=", aggregate_id)],
        order="id desc",
        limit=1,
    )
    assert event, "%s was not emitted" % event_type
    m.env["fix.event.outbox"].cron_relay()
    delivery = m.env["fix.event.consumer.delivery"].search(
        [("event_id", "=", event.id), ("subscription_id.model", "=", CONSUMER)]
    )
    assert delivery.state == "done", delivery.last_error
    return event


def test_a_raised_floor_pauses_a_listing_below_it(m):
    product, item = _part(m)
    floor = (
        m.env["fix.price.floor"]
        .with_user(m.officer)
        .create(
            {"name": "%s floor" % TAG, "product_code": product.default_code, "floor_price": 800.0}
        )
    )
    below = _live_listing(m, item, 1000.0)
    above = _live_listing(m, item, 1500.0)
    # the floor rises to 1,200 through an approved price change
    floor.with_user(m.officer).write(
        {"proposed_floor_price": 1200.0, "floor_change_reason": "cost rose"}
    )
    floor.with_user(m.officer).action_request_floor_change()
    change = m.env["fix.price.change"].search([("floor_id", "=", floor.id)])
    approve_via_inbox(change, m.releaser, requester=m.officer)
    assert floor.floor_price == 1200.0
    event = _relay(m, "pricing.price_changed", change.id)

    assert below.price_check_state == "below_floor" and below.state == "paused"
    assert "below the M11 floor 1200.00" in below.price_check_note
    assert above.price_check_state == "ok" and above.state == "active"
    # the check is the consumer's, never typed
    with pytest.raises(UserError, match="cannot be set directly"), m.env.cr.savepoint():
        below.with_user(m.operator).write({"price_check_state": "ok"})
    # a replay changes nothing
    messages = len(below.message_ids)
    m.env[CONSUMER].consume_pricing_price_changed(event._relay_event_dict())
    assert below.state == "paused" and len(below.message_ids) == messages
    with pytest.raises(AccessError), m.env.cr.savepoint():
        m.env[CONSUMER].with_user(m.operator).consume_pricing_price_changed(
            event._relay_event_dict()
        )
    # it is not resumed under the floor ...
    with pytest.raises(UserError, match="below the M11 marketplace floor"), m.env.cr.savepoint():
        below.with_user(m.operator).action_resume()
    # ... nor re-submitted under it; once its price clears the floor it is
    below.with_user(m.operator).action_withdraw()
    below.with_user(m.operator).write({"list_price": 1100.0})
    with pytest.raises(UserError, match="below the M11 marketplace floor"), m.env.cr.savepoint():
        below.with_user(m.operator).action_submit()
    below.with_user(m.operator).write({"list_price": 1250.0})
    below.with_user(m.operator).action_submit()
    assert below.price_check_state == "ok" and below.state == "submitted"


def test_an_activated_promotion_rechecks_the_listings_it_names(m):
    product, item = _part(m)
    other_product, other_item = _part(m)
    named = _live_listing(m, item, 1000.0)
    untouched = _live_listing(m, other_item, 1000.0)
    m.env["fix.rate.card"].with_user(m.officer).create(
        {"product_code": product.default_code, "unit_price": 1100.0, "line_type": "part"}
    )._guarded().write({"state": "released"})
    promo = (
        m.env["fix.promotion"]
        .with_user(m.officer)
        .create(
            {
                "name": "%s promo" % TAG,
                "code": "%s-P" % TAG,
                "value": 10.0,
                "channel": "portal",
                "valid_from": m.today,
                "valid_until": m.today + timedelta(days=30),
                "catalogue_item_ids": [Command.set(item.ids)],
            }
        )
    )
    promo.with_user(m.officer).action_submit()
    approve_via_inbox(promo, m.releaser, requester=m.officer)
    assert promo.state == "active"
    _relay(m, "pricing.promotion_activated", promo.id)
    assert named.price_check_state == "ok" and named.state == "active"
    assert "M11 marketplace price 990.00" in named.price_check_note  # 1,100 less 10%
    assert "promotion %s" % promo.code in named.price_check_note
    assert (
        not untouched.price_check_state
    ), "a listing the promotion does not name is not re-checked"


class TestDeployment:
    def test_the_m12_price_consumers_are_wired(self, odoo_env):
        Consumer = odoo_env["fix.event.consumer"].sudo()
        for event_type, method in (
            ("pricing.book_activated", "consume_pricing_book_activated"),
            ("pricing.price_changed", "consume_pricing_price_changed"),
            ("pricing.promotion_activated", "consume_pricing_promotion_activated"),
            ("catalogue.item_activated", "consume_catalogue_item_activated"),
        ):
            sub = Consumer.search(
                [("event_type", "=", event_type), ("model", "=", CONSUMER), ("method", "=", method)]
            )
            assert sub and sub.active, event_type
            assert callable(getattr(odoo_env[CONSUMER], method))
        Listing = odoo_env["fix.marketplace.listing"]
        for name in ("price_check_state", "price_check_note", "price_checked_at"):
            assert name in Listing._fields and name in Listing._fix_guarded_fields(), name
