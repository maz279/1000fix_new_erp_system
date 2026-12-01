# ruff: noqa: F811  (the c fixture is imported from the M36 suite)
"""A04 ERP audit, round 3 (30 Nov 2026), stream R3-1: M36 consumes the M11 /
M37 price events (pricing.book_activated, pricing.price_changed,
catalogue.item_activated).

Each event is raised by the real M11 / M37 transition (a released price
change approved from the M63 inbox, a price-book version approved into force)
and delivered by the real relay (fix.event.outbox.cron_relay). The consumer
re-checks the open quotations holding the item: a quotation priced from the
rate card before the change is flagged for re-price and cannot be submitted
until it is re-priced; an issued quotation keeps its locked price; a replay
changes nothing. Real users, the live ORM, rolled back."""

import itertools
import uuid

import pytest
from odoo.addons.cd_quotation.tests.test_a04_m36_controls import (  # noqa: F401
    _quote,
    _sent_quote,
    c,
)
from odoo.addons.cd_workflow_engine.tests.approval_helpers import approve_via_inbox
from odoo.exceptions import AccessError, UserError

from libs.py.fix_events import publish

TAG = "R3Q-%s" % uuid.uuid4().hex[:6].upper()
_SEQ = itertools.count(1)
OFFICER = "cd_rate_card.group_pricing_officer"
RELEASER = "cd_rate_card.group_price_releaser"
CONSUMER = "fix.a04.quotation.price.consumers"


def _pricing_user(env, tag, group):
    n = next(_SEQ)
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "%s %s %d" % (TAG, tag, n),
                "login": "%s.%s.%d@r3.test" % (TAG.lower(), tag, n),
                "group_ids": [(6, 0, [env.ref("base.group_user").id, env.ref(group).id])],
            }
        )
    )


@pytest.fixture
def m11(c):
    env = c.env
    env["ir.config_parameter"].sudo().set_param("cd_rate_card.margin_floor_pct", "0")
    c.officer = _pricing_user(env, "officer", OFFICER)
    c.officer2 = _pricing_user(env, "officer2", OFFICER)
    c.releaser = _pricing_user(env, "releaser", RELEASER)
    return c


def _product(c):
    code = "%s-%d" % (TAG, next(_SEQ))
    return c.env["product.product"].create({"name": "Item %s" % code, "default_code": code})


def _released_card(c, product, price, **kw):
    vals = {"product_code": product.default_code, "unit_price": price, "line_type": "part"}
    vals.update(kw)
    card = c.env["fix.rate.card"].with_user(c.officer).create(vals)
    card._guarded().write({"state": "released"})
    return c.env["fix.rate.card"].browse(card.ids)


def _line(product, price=None):
    vals = {"description": product.name, "line_type": "part", "product_id": product.id}
    if price is not None:
        vals["unit_price"] = price
    return (0, 0, vals)


def _change_price(c, card, new_price):
    """A released rate changes through an approved price change (M11)."""
    card.with_user(c.officer2).write({"proposed_unit_price": new_price, "change_reason": "survey"})
    card.with_user(c.officer2).action_request_change()
    change = c.env["fix.price.change"].search(
        [("rate_card_id", "=", card.id), ("state", "=", "pending")]
    )
    approve_via_inbox(change, c.releaser, requester=c.officer2)
    return change


def _relay(c, event_type, aggregate_id):
    event = c.env["fix.event.outbox"].search(
        [("event_type", "=", event_type), ("aggregate_id", "=", aggregate_id)],
        order="id desc",
        limit=1,
    )
    assert event, "%s was not emitted" % event_type
    c.env["fix.event.outbox"].cron_relay()
    delivery = c.env["fix.event.consumer.delivery"].search(
        [("event_id", "=", event.id), ("subscription_id.model", "=", CONSUMER)]
    )
    assert delivery.state == "done", delivery.last_error
    return event


def test_a_price_change_flags_open_quotations_and_spares_issued_ones(m11):
    c = m11
    product = _product(c)
    card = _released_card(c, product, 1000.0)
    issued = _sent_quote(c, line_ids=[_line(product)])
    draft = _quote(c, line_ids=[_line(product)])
    (line,) = draft.line_ids
    assert (line.unit_price, line.price_source) == (1000.0, "rate_card")
    assert not draft.reprice_required

    change = _change_price(c, card, 950.0)
    event = _relay(c, "pricing.price_changed", change.id)

    assert draft.reprice_required
    assert "priced 1000.00 from the rate card; M11 now prices it 950.00" in draft.reprice_reason
    # the issued quotation's price is locked for its validity
    assert not issued.reprice_required and issued.line_ids.unit_price == 1000.0
    # a flagged quotation goes no further until it is re-priced
    with pytest.raises(UserError, match="re-price"), c.env.cr.savepoint():
        draft.with_user(c.author).action_submit(justification="test")
    # the flag is the consumer's, never typed
    with pytest.raises(UserError, match="cannot be set directly"), c.env.cr.savepoint():
        draft.with_user(c.author).write({"reprice_required": False})

    # a replay of the event changes nothing
    messages = len(draft.message_ids)
    out = c.env[CONSUMER].consume_pricing_price_changed(event._relay_event_dict())
    assert out["quotations"] >= 1
    assert draft.reprice_required and len(draft.message_ids) == messages
    with pytest.raises(AccessError), c.env.cr.savepoint():
        c.env[CONSUMER].with_user(c.author).consume_pricing_price_changed(event._relay_event_dict())

    draft.with_user(c.author).action_reprice()
    assert line.unit_price == 950.0 and line.price_source == "rate_card"
    assert not draft.reprice_required and not draft.reprice_reason
    draft.with_user(c.author).action_submit(justification="test")
    with pytest.raises(UserError, match="locked"), c.env.cr.savepoint():
        issued.with_user(c.author).action_reprice()


def test_a_price_book_coming_into_force_flags_a_typed_line(m11):
    c = m11
    product = _product(c)
    # no released price yet: the author typed one
    draft = _quote(c, line_ids=[_line(product, 700.0)])
    assert draft.line_ids.price_source == "manual"
    book = c.env["fix.price.book"].with_user(c.officer).create({"name": TAG, "code": TAG})
    version = (
        c.env["fix.price.version"]
        .with_user(c.officer)
        .create({"name": "v1", "book_id": book.id, "version": "1", "effective_from": c.today})
    )
    _released_card(c, product, 500.0, version_id=version.id)
    version.with_user(c.officer).action_submit()
    approve_via_inbox(version, c.releaser, requester=c.officer)
    assert version.state == "active"
    _relay(c, "pricing.book_activated", version.id)
    assert draft.reprice_required
    assert "list price was 700.00; M11 now lists it at 500.00" in draft.reprice_reason


def test_an_activated_item_flags_the_quotations_holding_it(m11):
    c = m11
    product = _product(c)
    draft = _quote(c, line_ids=[_line(product, 700.0)])
    other = _quote(c, line_ids=[_line(_product(c), 700.0)])
    _released_card(c, product, 650.0)
    item = c.env["fix.catalogue.item"].search(
        [("product_tmpl_id", "=", product.product_tmpl_id.id)], limit=1
    ) or c.env["fix.catalogue.item"].create(
        {"product_tmpl_id": product.product_tmpl_id.id, "item_type": "part"}
    )
    # the M37 activation's own event (fix_catalogue_item.action_approve's payload)
    publish(
        c.env,
        "catalogue.item_activated",
        "fix.catalogue.item",
        item.id,
        dict(item._payload(), approved_by_id=c.env.uid),
    )
    _relay(c, "catalogue.item_activated", item.id)
    assert draft.reprice_required and "650.00" in draft.reprice_reason
    assert not other.reprice_required, "an item the event does not touch is not re-checked"


class TestDeployment:
    def test_the_m36_price_consumers_are_wired(self, odoo_env):
        Consumer = odoo_env["fix.event.consumer"].sudo()
        for event_type, method in (
            ("pricing.book_activated", "consume_pricing_book_activated"),
            ("pricing.price_changed", "consume_pricing_price_changed"),
            ("catalogue.item_activated", "consume_catalogue_item_activated"),
        ):
            sub = Consumer.search(
                [("event_type", "=", event_type), ("model", "=", CONSUMER), ("method", "=", method)]
            )
            assert sub and sub.active, event_type
            assert callable(getattr(odoo_env[CONSUMER], method))
        Quote = odoo_env["fix.quotation"]
        for name in ("reprice_required", "reprice_reason", "reprice_checked_at"):
            assert name in Quote._fields and name in Quote._fix_guarded_fields(), name
