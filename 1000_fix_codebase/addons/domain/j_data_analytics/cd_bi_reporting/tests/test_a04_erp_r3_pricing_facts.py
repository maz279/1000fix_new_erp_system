"""A04 ERP audit, round 3 (30 Nov 2026), stream R3-1: M25 consumes the M11
pricing events it reports on (pricing.book_activated,
pricing.promotion_activated).

The events are raised by the real M11 transitions (a price-book version and
a promotion approved from the M63 inbox) and delivered by the real relay.
Each lands as one append-only pricing fact in its company - a replay adds
nothing - and the M25 snapshot engine carries the month's counts. Real users,
the live ORM, rolled back."""

import itertools
import json
import uuid
from datetime import timedelta

import pytest
from odoo import Command, fields
from odoo.addons.cd_workflow_engine.tests.approval_helpers import approve_via_inbox
from odoo.exceptions import AccessError, UserError

TAG = "R3B-%s" % uuid.uuid4().hex[:6].upper()
_SEQ = itertools.count(1)
OFFICER = "cd_rate_card.group_pricing_officer"
RELEASER = "cd_rate_card.group_price_releaser"
FACT = "fix.bi.pricing.fact"


class Ctx:
    pass


@pytest.fixture
def b(odoo_env):
    if "fix.promotion" not in odoo_env:
        pytest.skip("cd_rate_card (M11) is not installed")
    env = odoo_env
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

    x = Ctx()
    x.env = env
    x.today = fields.Date.context_today(env["res.users"].with_context(tz="Asia/Dhaka"))
    x.officer = user("officer", OFFICER)
    x.releaser = user("releaser", RELEASER)
    x.plain = user("plain")
    return x


def _relay(b, event_type, aggregate_id):
    event = b.env["fix.event.outbox"].search(
        [("event_type", "=", event_type), ("aggregate_id", "=", aggregate_id)],
        order="id desc",
        limit=1,
    )
    assert event, "%s was not emitted" % event_type
    b.env["fix.event.outbox"].cron_relay()
    delivery = b.env["fix.event.consumer.delivery"].search(
        [("event_id", "=", event.id), ("subscription_id.model", "=", FACT)]
    )
    assert delivery.state == "done", delivery.last_error
    return event


def _metrics(b):
    cfg = b.env["fix.bi.sync.config"].create(
        {"name": "%s cfg" % TAG, "company_id": b.env.company.id}
    )
    return cfg._compute_snapshot_metrics()


def test_a_promotion_start_is_one_pricing_fact_and_counts_in_the_snapshot(b):
    before = _metrics(b)["promotions_activated_mtd"]
    promo = (
        b.env["fix.promotion"]
        .with_user(b.officer)
        .create(
            {
                "name": "%s promo" % TAG,
                "code": "%s-P" % TAG,
                "value": 15.0,
                "valid_from": b.today,
                "valid_until": b.today + timedelta(days=20),
            }
        )
    )
    promo.with_user(b.officer).action_submit()
    approve_via_inbox(promo, b.releaser, requester=b.officer)
    assert promo.state == "active"
    event = _relay(b, "pricing.promotion_activated", promo.id)

    fact = b.env[FACT].search([("event_id", "=", event.event_id)])
    assert len(fact) == 1
    assert (fact.event_type, fact.reference, fact.discount_type, fact.discount_value) == (
        "pricing.promotion_activated",
        promo.code,
        "percent",
        15.0,
    )
    assert (fact.company_id, fact.fact_date, fact.valid_until) == (
        promo.company_id,
        b.today,
        promo.valid_until,
    )
    assert fact.approved_by_id == b.releaser
    assert json.loads(fact.payload_json)["code"] == promo.code
    assert _metrics(b)["promotions_activated_mtd"] == before + 1

    # a replay adds nothing
    again = b.env[FACT].consume_pricing_promotion_activated(event._relay_event_dict())
    assert again == {"duplicate": True, "id": fact.id}
    assert b.env[FACT].search_count([("event_id", "=", event.event_id)]) == 1
    # only the relay records a fact; nobody rewrites or deletes one
    with pytest.raises(AccessError), b.env.cr.savepoint():
        b.env[FACT].with_user(b.plain).consume_pricing_promotion_activated(
            event._relay_event_dict()
        )
    with pytest.raises(UserError, match="append-only"), b.env.cr.savepoint():
        fact.write({"discount_value": 1.0})
    with pytest.raises(UserError, match="append-only"), b.env.cr.savepoint():
        fact.unlink()
    # ERP readiness round 5: the pricing facts are read by the BI roles (BI
    # author, BI finance) and the administrator - no longer by every internal
    # user (fresh env: no prefetch)
    with pytest.raises(AccessError), b.env.cr.savepoint():
        b.env(user=b.plain.id)[FACT].browse(fact.id).reference
    with pytest.raises(AccessError), b.env.cr.savepoint():
        b.env(user=b.plain.id)[FACT].create(
            {
                "event_id": "x",
                "event_type": "pricing.book_activated",
                "company_id": b.env.company.id,
                "fact_date": b.today,
            }
        )


def test_a_price_book_version_in_force_is_one_pricing_fact(b):
    before = _metrics(b)["price_books_activated_mtd"]
    book = b.env["fix.price.book"].with_user(b.officer).create({"name": TAG, "code": TAG})
    version = (
        b.env["fix.price.version"]
        .with_user(b.officer)
        .create({"name": "v1", "book_id": book.id, "version": "1", "effective_from": b.today})
    )
    product = b.env["product.product"].create(
        {"name": "%s item" % TAG, "default_code": "%s-I" % TAG}
    )
    card = (
        b.env["fix.rate.card"]
        .with_user(b.officer)
        .create(
            {
                "product_code": product.default_code,
                "unit_price": 500.0,
                "line_type": "part",
                "version_id": version.id,
            }
        )
    )
    card._guarded().write({"state": "released"})
    version.with_user(b.officer).action_submit()
    approve_via_inbox(version, b.releaser, requester=b.officer)
    assert version.state == "active"
    event = _relay(b, "pricing.book_activated", version.id)
    fact = b.env[FACT].search([("event_id", "=", event.event_id)])
    assert (fact.event_type, fact.reference, fact.version, fact.items_affected) == (
        "pricing.book_activated",
        book.code,
        "1",
        1,
    )
    assert fact.fact_date == b.today and fact.source_id == version.id
    assert _metrics(b)["price_books_activated_mtd"] == before + 1


class TestDeployment:
    def test_the_m25_pricing_consumers_acl_and_rule_exist(self, odoo_env):
        Consumer = odoo_env["fix.event.consumer"].sudo()
        for event_type, method in (
            ("pricing.book_activated", "consume_pricing_book_activated"),
            ("pricing.promotion_activated", "consume_pricing_promotion_activated"),
        ):
            sub = Consumer.search(
                [("event_type", "=", event_type), ("model", "=", FACT), ("method", "=", method)]
            )
            assert sub and sub.active, event_type
        acl = odoo_env["ir.model.access"].sudo().search([("model_id.model", "=", FACT)])
        assert acl and not any(acl.mapped("perm_write") + acl.mapped("perm_create"))
        assert odoo_env.ref("cd_bi_reporting.rule_fix_bi_pricing_fact_company")
