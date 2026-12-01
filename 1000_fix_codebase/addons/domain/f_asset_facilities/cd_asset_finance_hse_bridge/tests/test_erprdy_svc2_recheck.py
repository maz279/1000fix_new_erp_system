# ruff: noqa: F811 (the c / claim fixtures are imported, and named as test parameters)
"""ERP readiness round 2 (1 Dec 2026), N4: a device change made BEFORE a
warranty claim was assembled does not put the claim on a device re-check.

The round-2 service journey registered the device's warranty at intake; the
relay handed that device.warranty_updated event to M09 after the claim had
been created, and the new claim was refused at submission for a "device
change" it had been assembled against. Only a change made after the claim's
creation flags it. Live ORM through the registered consumer, rolled back.
"""

from __future__ import annotations

from datetime import timedelta

from odoo import fields
from odoo.addons.cd_asset_finance_hse_bridge.tests.test_a07_p1_handoffs import (  # noqa: F401
    _deliver,
    c,
    claim,
)


def _set_created(env, claim_rec, when):
    env.flush_all()
    env.cr.execute(
        "UPDATE fix_warranty_claim SET create_date = %s WHERE id = %s", [when, claim_rec.id]
    )
    claim_rec.invalidate_recordset(["create_date"])


def _event(device, emitted_at, event_id):
    return {
        "event_id": event_id,
        "event_type": "device.warranty_updated",
        "aggregate": "fix.device",
        "aggregate_id": device.id,
        "payload": {"device_id": device.id},
        "metadata": {"emitted_at": emitted_at.isoformat() if emitted_at else None},
    }


def test_a_warranty_registered_before_the_claim_does_not_flag_it(c, claim):
    env = c.env
    cl = claim.claim
    # the fixture registered the warranty, then the claim was assembled; the
    # claim is dated after that event, as it is when the relay runs later
    _set_created(env, cl, fields.Datetime.now() + timedelta(hours=1))
    _deliver(c, "consumer_device_warranty_updated", "device.warranty_updated", claim.device)
    cl.invalidate_recordset()
    assert not cl.device_recheck_required
    assert not cl.device_recheck_reason


def test_only_a_change_after_the_claim_flags_it(c, claim):
    env = c.env
    cl = claim.claim
    created = fields.Datetime.now() - timedelta(hours=2)
    _set_created(env, cl, created)
    Claim = env["fix.warranty.claim"]
    # a change an hour BEFORE the claim was created: no re-check
    flagged = Claim.consume_device_warranty_updated(
        _event(claim.device, created - timedelta(hours=1), "evt-before")
    )
    assert cl not in flagged
    cl.invalidate_recordset()
    assert not cl.device_recheck_required
    # a change an hour AFTER: the claim is put on a re-check naming it
    flagged = Claim.consume_device_warranty_updated(
        _event(claim.device, created + timedelta(hours=1), "evt-after")
    )
    assert cl in flagged
    cl.invalidate_recordset()
    assert cl.device_recheck_required
    assert "[evt-after]" in cl.device_recheck_reason
    assert "[evt-before]" not in cl.device_recheck_reason


def test_an_event_with_no_time_still_flags_the_claim(c, claim):
    """The safe side: a change whose time is unknown is re-checked."""
    cl = claim.claim
    _set_created(c.env, cl, fields.Datetime.now() + timedelta(hours=1))
    c.env["fix.warranty.claim"].consume_device_warranty_updated(
        _event(claim.device, None, "evt-untimed")
    )
    cl.invalidate_recordset()
    assert cl.device_recheck_required
