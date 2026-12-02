# ruff: noqa: F811 (the c / claim fixtures are imported, and named as test parameters)
"""ERP readiness round-3 journeys (2 Dec 2026), SVC3-3 (P3): the same-second
edge of the round-2 re-check fix (N4).

The round-3 warranty journey registered the device's warranty and assembled
the OEM claim in the same second; the claim was still put on a device
re-check and its submission refused. The event's time was the wall clock
cut to the second, the claim's create_date its transaction start to the
microsecond, compared with "<=". The change's time is now the outbox row's
own create_date (full precision) and only a claim created strictly before it
is flagged. Live ORM through the registered consumer, rolled back.
"""

from __future__ import annotations

import json
from datetime import timedelta

from odoo.addons.cd_asset_finance_hse_bridge.tests.test_a07_p1_handoffs import (  # noqa: F401
    c,
    claim,
)


def _outbox_event(row, emitted_at):
    meta = json.loads(row.metadata_json or "{}")
    meta["emitted_at"] = emitted_at.isoformat()
    return {
        "event_id": row.event_id,
        "event_type": row.event_type,
        "aggregate": row.aggregate,
        "aggregate_id": row.aggregate_id,
        "payload": json.loads(row.payload or "{}"),
        "metadata": meta,
    }


def _raw_created(env, table, rec_id):
    env.flush_all()
    env.cr.execute("SELECT create_date FROM %s WHERE id = %%s" % table, [rec_id])
    return env.cr.fetchone()[0]


def _warranty_rows(env, device):
    return env["fix.event.outbox"].search(
        [
            ("event_type", "=", "device.warranty_updated"),
            ("aggregate", "=", "fix.device"),
            ("aggregate_id", "=", device.id),
        ],
        order="id",
    )


def test_a_claim_assembled_in_the_same_second_after_the_change_is_not_flagged(c, claim):
    env = c.env
    cl = claim.claim
    rows = _warranty_rows(env, claim.device)
    assert rows
    # the fixture registered the warranty, THEN assembled the claim, in one
    # transaction: both carry its start time; the wall clock had moved on
    # into the next second when the event was stamped
    created = _raw_created(env, "fix_warranty_claim", cl.id)
    assert all(_raw_created(env, "fix_event_outbox", row.id) == created for row in rows)
    for row in rows:
        env["fix.warranty.claim"].consume_device_warranty_updated(
            _outbox_event(row, created + timedelta(seconds=1))
        )
    cl.invalidate_recordset()
    assert not cl.device_recheck_required, cl.device_recheck_reason


def test_a_change_in_a_later_transaction_still_flags_it(c, claim):
    env = c.env
    cl = claim.claim
    row = _warranty_rows(env, claim.device)[-1:]
    created = _raw_created(env, "fix_warranty_claim", cl.id)
    env.cr.execute(
        "UPDATE fix_event_outbox SET create_date = %s WHERE id = %s",
        [created + timedelta(milliseconds=300), row.id],
    )
    row.invalidate_recordset(["create_date"])
    flagged = env["fix.warranty.claim"].consume_device_warranty_updated(_outbox_event(row, created))
    assert cl in flagged
    cl.invalidate_recordset()
    assert cl.device_recheck_required
