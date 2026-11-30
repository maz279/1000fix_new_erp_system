"""A02 independent audit (30 Nov 2026), stream S2: M03 damage claims and courier COD.

  M03-N5   the claim payout is capped at the insured value still available
           (a Tier 4 approved BDT 50,000 on a leg declared at 1,000); above it
           only with an override a Tier 4 holder recorded first. A claim on a
           leg whose custody has not started (draft) is refused.
  M03-N9   courier COD not remitted within the courier's settlement cycle is
           alerted to logistics and finance, once per leg.

Non-admin actors (the M03 P0 world). ``odoo_env`` rolls back.
"""

# ruff: noqa: F811  (the fixtures are imported and used as parameters)
from datetime import timedelta

from odoo import fields
from odoo.addons.cd_consignment.tests.test_a02_p0_m03 import _inbox, refused, w  # noqa: F401


# ==================================================== M03-N5 custody started
def test_n5_no_claim_on_a_leg_that_carried_nothing(w):
    draft = w.cons("draft")
    err = refused(w.env, lambda: w.claim(500.0, consignment=draft))
    assert err and "custody has not started" in err
    confirmed = w.cons("confirmed")
    assert refused(w.env, lambda: w.claim(500.0, consignment=confirmed))
    # a leg in transit (or delivered, lost...) takes a claim
    assert w.claim(500.0, consignment=w.cons("in_transit")).state == "open"


# ==================================================== M03-N5 the insured cap
def test_n5_the_payout_is_capped_at_the_insured_value(w):
    """The probe: Tier 4 approved BDT 50,000 on a leg declared at 1,000."""
    leg = w.cons("delivered", declared_value_bdt=1000.0)
    cl = w.claim(50000.0, consignment=leg)
    assert cl.dofa_tier == "tier_4"
    err = refused(w.env, lambda: _inbox(cl, w.approver))
    assert err and "insured value" in err
    assert cl.state == "open" and not cl.approved_amount

    # an override: Tier 4, never the claim's creator, with a reason
    assert refused(w.env, lambda: cl.with_user(w.approver_t2).action_override_ceiling(
        reason="x", amount=50000))  # fmt: skip
    assert refused(w.env, lambda: cl.with_user(w.approver).action_override_ceiling(amount=50000))
    cl.with_user(w.approver).action_override_ceiling(
        reason="Declared value was entered wrong; invoice shows 52,000", amount=50000
    )
    assert cl.ceiling_override_by_id == w.approver and cl.ceiling_override_amount == 50000.0
    assert refused(w.env, lambda: cl.with_user(w.clerk).write({"ceiling_override_amount": 9e6}))
    _inbox(cl, w.approver)
    assert cl.state == "approved" and cl.approved_amount == 50000.0


def test_n5_within_the_cap_no_override_is_needed_and_settle_rechecks(w):
    leg = w.cons("delivered", declared_value_bdt=5000.0)
    cl = w.claim(4000.0, consignment=leg)
    _inbox(cl, w.approver_t2)
    assert cl.state == "approved"
    # another claim on the leg settles first and uses the cover
    other = w.claim(3000.0, consignment=leg)
    other._guarded().write({"state": "settled", "settled_amount": 3000.0})
    assert refused(w.env, lambda: cl.with_user(w.manager).action_settle())
    assert cl.state != "settled" and not cl.settled_amount


# ==================================================== M03-N9 courier COD cycle
def test_n9_courier_cod_past_its_cycle_is_alerted_once(w):
    courier = w.env["fix.courier.partner"].create(
        {"name": "S2 M03 Courier", "code": "S2M3C", "cod_cycle_days": 3}
    )
    late = w.cons("delivered", courier_partner_id=courier.id, rider_id=False)
    fresh = w.cons("delivered", courier_partner_id=courier.id, rider_id=False)
    w.env.cr.execute(
        "UPDATE fix_consignment SET cod_amount = 900, cod_collected_at = %s WHERE id = %s",
        (fields.Datetime.now() - timedelta(days=5), late.id),
    )
    w.env.cr.execute(
        "UPDATE fix_consignment SET cod_amount = 900, cod_collected_at = %s WHERE id = %s",
        (fields.Datetime.now() - timedelta(days=1), fresh.id),
    )
    (late | fresh).invalidate_recordset()
    Leg = w.env["fix.consignment"]
    assert Leg._m03_overdue_courier_legs() & (late | fresh) == late
    Leg._cron_alert_overdue_cod()
    summary = "Courier COD overdue: %s" % late.name
    acts = late.activity_ids.filtered(lambda a: a.summary == summary)
    assert acts and w.manager in acts.user_id
    assert not fresh.activity_ids.filtered(lambda a: "Courier COD overdue" in a.summary)
    n = len(late.activity_ids)
    Leg._cron_alert_overdue_cod()
    assert len(late.activity_ids) == n
    # remitted: no longer overdue
    late._m03_mark_cod_remitted()
    assert late not in Leg._m03_overdue_courier_legs()
