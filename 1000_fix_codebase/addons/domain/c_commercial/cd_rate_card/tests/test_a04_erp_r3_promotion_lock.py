"""A04 ERP audit, round 3 (30 Nov 2026) - a promotion's budget is never
overspent by concurrent sales.

fix.promotion.consume reads the budget and the usage cap under a row lock
(_fix_lock_budget: SELECT ... FOR UPDATE, id order). These tests need two real
database connections, so the promotion they race on must be COMMITTED (a row
made inside a rolled-back test is invisible to the other connection). Each
test commits its own promotion and deletes it afterwards, whatever happens.
"""

import threading
import time
import uuid
from datetime import timedelta
from unittest import mock

import pytest
from odoo import SUPERUSER_ID, api, fields
from odoo.exceptions import UserError

CTX = {"lang": "en_US", "tz": "Asia/Dhaka"}


def _env(cr):
    return api.Environment(cr, SUPERUSER_ID, dict(CTX))


@pytest.fixture
def committed_promo(odoo_registry):
    """An active promotion with a BDT 100 budget, committed; removed after."""
    code = "R32LOCK-%s" % uuid.uuid4().hex[:10]
    with odoo_registry.cursor() as cr:
        env = _env(cr)
        today = fields.Date.context_today(env["res.partner"])
        promo = (
            env["fix.promotion"]
            .sudo()
            .create(
                {
                    "name": "R3 lock test %s" % code,
                    "code": code,
                    "discount_type": "fixed",
                    "value": 80.0,
                    "budget_amount": 100.0,
                    "valid_from": today - timedelta(days=1),
                    "valid_until": today + timedelta(days=5),
                }
            )
        )
        promo._guarded().write({"state": "active"})
        env.flush_all()
        pid = promo.id
        cr.commit()
    try:
        yield pid
    finally:
        with odoo_registry.cursor() as cr:
            cr.execute(
                "DELETE FROM mail_message WHERE model = 'fix.promotion' AND res_id = %s", [pid]
            )
            cr.execute(
                "DELETE FROM mail_followers WHERE res_model = 'fix.promotion' AND res_id = %s",
                [pid],
            )
            cr.execute("DELETE FROM fix_promotion WHERE id = %s", [pid])
            cr.commit()


def _close(*cursors):
    for cr in cursors:
        try:
            cr.rollback()
        finally:
            cr.close()


def test_consume_takes_the_row_lock_before_it_reads_the_budget(odoo_registry, committed_promo):
    """Another sale holds the promotion's row: consume waits on the lock
    BEFORE it reads or writes a counter (here it times out), so it can never
    act on a budget figure the other sale is about to change."""
    holder, worker = odoo_registry.cursor(), odoo_registry.cursor()
    try:
        holder.execute("SELECT id FROM fix_promotion WHERE id = %s FOR UPDATE", [committed_promo])
        worker.execute("SET LOCAL lock_timeout = '700ms'")
        env = _env(worker)
        promo = env["fix.promotion"].browse(committed_promo)
        Promo = type(promo)
        real_write = Promo.write
        writes = []

        def spy(self, vals):
            writes.append(dict(vals))
            return real_write(self, vals)

        with mock.patch.object(Promo, "write", spy), pytest.raises(Exception) as caught:
            promo.consume(10.0)
            env.flush_all()
        assert getattr(caught.value, "pgcode", None) == "55P03", caught.value  # lock_not_available
        assert writes == [], "consume wrote its counters before it held the row lock"
    finally:
        _close(worker, holder)


def test_two_orders_cannot_overspend_the_budget(odoo_registry, committed_promo):
    """Two checkouts priced with the promotion (both read BDT 0 spent) each
    spend BDT 80 of its BDT 100 budget at the same moment: the second waits
    for the first, is refused, and on its retry is refused for the budget.
    Only BDT 80 is ever spent."""
    first, second = odoo_registry.cursor(), odoo_registry.cursor()
    outcome = {}
    try:
        env_a, env_b = _env(first), _env(second)
        promo_a = env_a["fix.promotion"].browse(committed_promo)
        promo_b = env_b["fix.promotion"].browse(committed_promo)
        assert promo_a.budget_used == 0.0 and promo_b.budget_used == 0.0
        promo_a.consume(80.0)
        env_a.flush_all()

        def second_sale():
            try:
                promo_b.consume(80.0)
                env_b.flush_all()
                second.commit()
                outcome["second"] = "committed"
            except Exception as exc:  # the outcome is asserted below
                outcome["second"] = exc
                second.rollback()

        worker = threading.Thread(target=second_sale)
        worker.start()
        time.sleep(1.0)
        assert worker.is_alive(), "the second sale did not wait for the first one's lock"
        first.commit()
        worker.join(15)
        assert not worker.is_alive()
        assert outcome["second"] != "committed"
    finally:
        _close(second, first)
    # the retried second sale sees the first one's spend: not enough budget
    with odoo_registry.cursor() as retry:
        promo = _env(retry)["fix.promotion"].browse(committed_promo)
        assert (promo.budget_used, promo.use_count) == (80.0, 1)
        with pytest.raises(UserError, match="not enough budget"):
            promo.consume(80.0)
        retry.rollback()
