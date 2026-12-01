# A02 · M03 Service Logistics (Pick & Drop) — models the generic workspace
# screens may read, the workflow methods they may call (/p03/model/records,
# /p03/model/action), the module KPI payload (/p03/logistics/kpis) and the
# built-in reports (/p03/model/report). Same contract as a02/m01..m31.
import logging

from odoo import http
from odoo.http import request

from .. import p03_read_scope as read_scope
from ..p03_service_order_api import _require_internal
from ._scope import dhaka_day, dhaka_today, period_note, scope_domain, scoped

_logger = logging.getLogger(__name__)

SURFACES = {
    "fix.consignment": {
        "order": "scheduled_date desc, id desc",
        "limit": 200,
        # A02 audit M03-4: action_deliver is the internal delivery gate (it
        # needs a verified POD); the workspace closes a leg through the POD
        # code or the hub receipt, never by calling it directly.
        "actions": {
            "action_confirm",
            "action_start_transit",
            "action_verify_hub_intake",
            # A02 audit M03-P2: the weight half of the hub intake (one prompt each)
            "action_record_receive_weight",
            "action_out_for_delivery",
            "action_generate_otp",
            "action_verify_pod",
            "action_confirm_receipt",
            "action_return",
            # A02 ERP audit M03-F4: the origin hub's receipt closes a return
            "action_receive_return",
            "action_report_lost",
            "action_release_hold",
            # BRU-LOG-03: the second signature on a high-value dispatch
            "action_countersign_dispatch",
            # A02 ERP audit pass 2 M03-04: proof of collection at the door
            "action_send_pickup_otp",
            "action_verify_pickup_otp",
            "action_attach_pickup_evidence",
            "action_scan_pickup_serial",
        },
    },
    # A02 ERP audit pass 2 M03-05 (D22): the pick & drop tariff (zone x weight)
    "fix.logistics.tariff": {
        "order": "zone_id, consignment_type, weight_from_kg, id",
        "limit": 300,
        "actions": set(),
    },
    "fix.courier.partner": {
        "order": "name",
        "limit": 100,
        # A02 independent M03-N4: unpaid courier freight to an AP bill.
        "actions": {"action_bill_freight"},
    },
    "fix.courier.booking": {
        "order": "booked_on desc, id desc",
        "limit": 400,
        # A02 audit M03-P2: pick-up starts the consignment's custody, and
        # delivery closes it on the courier's POD. M03 audit 2026-11-13: the
        # POD itself could not be recorded (guarded field, method not served),
        # so no courier booking could ever be marked delivered.
        # A02 ERP audit M03-F6: a booking is cancelled before pick-up, or
        # closed as returned once its parcel is back
        "actions": {
            "action_pick_up",
            "action_record_pod",
            "action_deliver",
            "action_cancel",
            "action_mark_returned",
        },
    },
    "fix.damage.claim": {
        "order": "claimed_on desc, id desc",
        "limit": 300,
        # A02 audit B1: the payout is approved from the M63 inbox; the claim
        # handler requests (or recalls) the approval, never presses Approve.
        "actions": {
            "action_request_approval",
            "action_recall_approval",
            "action_reject",
            "action_settle",
            # A02 independent M03-N5/N6: the Tier 4 cap override and the
            # deferred rider recovery posting.
            "action_override_ceiling",
            "action_book_rider_recovery",
        },
    },
    # BRU-LOG-05: who may carry restricted items (recorded by a logistics manager)
    "fix.rider.certification": {
        "order": "valid_until desc, id desc",
        "limit": 300,
        "actions": set(),
    },
    "fix.custody.scan": {
        "order": "scanned_at desc, id desc",
        "limit": 300,
        "actions": set(),
    },
}


def _dhaka_day(stamp):
    """The Asia/Dhaka calendar day of a naive-UTC datetime."""
    return dhaka_day(stamp)


def _cons(env):
    return env["fix.consignment"].sudo().with_context(lang="en_US")


# A02 independent audit X-N2 / M03-N8: every pack is a HISTORY pack (it
# honours date_from / date_to on the business date named here) unless listed
# in SNAPSHOT_REPORTS. tests/test_a02_report_scope.py enforces both tables.
HISTORY_REPORTS = {
    "cycle_time": ("fix.consignment", "create_date"),
    "custody_exceptions": ("fix.consignment", "create_date"),
    "courier_performance": ("fix.courier.booking", "booked_on"),
    "cod_settlement": ("fix.cod.settlement", "settlement_date"),
    "reverse_volume": ("fix.consignment", "create_date"),
    "damage_claims": ("fix.damage.claim", "claimed_on"),
    "zone_charges": ("fix.consignment", "create_date"),
    "manifest_register": ("fix.consignment", "create_date"),
    "rider_day": ("fix.consignment", "scheduled_date"),
    "route_manifest": ("fix.consignment", "scheduled_date"),
}
SNAPSHOT_REPORTS = {}
NO_RECORD_REPORTS = set()


def kpis(env):
    """The M03 module-tile KPI row (registry-canonical metrics), through the
    shared A02 scope (caller's companies, Dhaka business day)."""
    Cons = _cons(env)
    domain = scope_domain(env, "fix.consignment")
    today = dhaka_today()

    in_transit = Cons.search_count([*domain, ("state", "=", "in_transit")])

    # A02 ERP audit pass 2 X5-17: every delivered leg
    delivered = Cons.search([*domain, ("state", "=", "delivered")])
    # A02 ERP audit M03-F20: on-time = delivered by the promise: dispatch + the
    # courier's SLA, or the own-fleet SLA setting. A leg with no promise is
    # not judged.
    judged = on_time = 0
    for c in delivered:
        due = c._m03_due_at()
        closed = c.delivered_at or c.write_date
        if not due or not closed:
            continue
        judged += 1
        on_time += 1 if closed <= due else 0
    on_time_pct = round(100.0 * on_time / judged, 1) if judged else None

    # M03 audit 2026-11-13: one count per leg, seal/weight tamper holds included
    custody_exceptions = Cons.search_count(
        [
            *domain,
            "|",
            "|",
            ("chain_broken", "=", True),
            ("state", "in", ("lost", "held")),
            ("seal_status", "=", "tampered_mismatch"),
        ]
    )

    # COD Today is money (BDT): the cash on delivery handed in today, by the
    # riders (their settlements, submitted or settled - never a draft) AND by
    # the couriers (their remittances, by the COD they cover). A02 independent
    # audit M03-N8: the courier remittances were left out.
    cod_today = None
    if "fix.cod.settlement" in env:
        cod_today = sum(
            scoped(
                env,
                "fix.cod.settlement",
                [("state", "in", ("submitted", "settled"))],
                "settlement_date",
                today,
                today,
            ).mapped("remitted_amount")
        )
        if "fix.courier.remittance" in env:
            cod_today += sum(
                scoped(
                    env,
                    "fix.courier.remittance",
                    [("state", "in", ("submitted", "settled"))],
                    "remittance_date",
                    today,
                    today,
                ).mapped("gross_amount")
            )
        cod_today = round(cod_today, 2)

    round_trips = [
        ((c.delivered_at or c.write_date) - c.create_date).total_seconds() / 86400.0
        for c in delivered
        if c.create_date and (c.delivered_at or c.write_date)
    ]
    avg_round_trip = round(sum(round_trips) / len(round_trips), 1) if round_trips else None

    # rider shifts: no rider-shift model exists (P09 app scope) — honest null
    return {
        "in_transit": in_transit,
        "on_time_delivery": on_time_pct,
        "custody_exceptions": custody_exceptions,
        "cod_today": cod_today,
        "avg_round_trip": avg_round_trip,
        "rider_shifts_open": None,
    }


# ---------------------------------------------------------------- reports


def _labels(model, field):
    """Selection key -> label for a report cell (rows showed raw keys)."""
    return dict(model._fields[field]._description_selection(model.env))


def _closed_at(consignment):
    """When a consignment closed, from its own stamps (A02 audit M03-P2: the
    report read write_date, which any later edit moved): the delivery
    stamp, or the server-stamped 'returned' custody scan."""
    if consignment.state == "delivered":
        return consignment.delivered_at
    returned = consignment.custody_ids.filtered(lambda s: s.step == "returned")
    return max(returned.mapped("scanned_at")) if returned else None


def _legs(env, extra=None, date_from=None, date_to=None, field="create_date", order=None):
    """The caller's consignments of the period (A02 ERP audit M03-F21), on the
    shared A02 scope: Dhaka days, no cap."""
    return scoped(
        env, "fix.consignment", list(extra or []), field, date_from, date_to, order=order
    ).with_context(lang="en_US")


def _cycle_time_report(env, date_from=None, date_to=None, **params):
    legs = _legs(env, [("state", "in", ("delivered", "returned"))], date_from, date_to)
    rows = []
    for ctype in ("pickup", "delivery", "branch_transfer", "return_to_vendor"):
        done = legs.filtered(lambda c, t=ctype: c.consignment_type == t)
        spans = [
            (_closed_at(c) - c.create_date).total_seconds() / 86400.0
            for c in done
            if c.create_date and _closed_at(c)
        ]
        rows.append(
            {
                "type": ctype.replace("_", " ").title(),
                "closed": len(done),
                "avg_days": round(sum(spans) / len(spans), 1) if spans else None,
                "max_days": round(max(spans), 1) if spans else None,
            }
        )
    return {
        "title": "Consignment Cycle Time",
        "cols": ["type", "closed", "avg_days", "max_days"],
        "labels": {
            "type": "Consignment Type",
            "closed": "Closed",
            "avg_days": "Avg Days",
            "max_days": "Max Days",
        },
        "rows": rows,
        "notes": [
            "Creation → close, delivered/returned consignments only. Close is the "
            "delivery stamp or the returned custody scan; legs closed before those "
            "stamps existed are left out.",
            period_note(date_from, date_to, "date the leg was booked"),
        ],
    }


def _custody_exception_report(env, date_from=None, date_to=None, **params):
    """Custody Exception Register (spec §14: seal breaks, discrepancies,
    unexplained gaps). One row per consignment, every issue named."""
    Cons = _cons(env)
    types = _labels(Cons, "consignment_type")
    states = _labels(Cons, "state")
    seals = _labels(Cons, "seal_status")
    found = _legs(
        env,
        [
            "|",
            "|",
            "|",
            ("chain_broken", "=", True),
            ("state", "in", ("lost", "held")),
            ("seal_status", "=", "tampered_mismatch"),
            ("custody_ids.exception_reason", "!=", False),
        ],
        date_from,
        date_to,
        order="scheduled_date desc, id desc",
    )
    rows = []
    for c in found:
        issues = []
        if c.seal_status == "tampered_mismatch" or c.hold_reason:
            issues.append(c.hold_reason or seals.get(c.seal_status, ""))
        if c.chain_broken:
            issues.append("Broken chain: %s" % (c.chain_problem or "out of order"))
        if c.state == "lost":
            issues.append("Reported lost: %s" % (c.exception_note or "no reason recorded"))
        notes = [s.exception_reason for s in c.custody_ids if s.exception_reason]
        if notes:
            issues.append("Scan exception: %s" % "; ".join(notes))
        rows.append(
            {
                "consignment": c.name,
                "type": types.get(c.consignment_type, c.consignment_type),
                "state": states.get(c.state, c.state),
                "seal": seals.get(c.seal_status, c.seal_status or ""),
                "variance_g": c.weight_variance_g or None,
                "issue": " | ".join(i for i in issues if i),
                "released_by": c.hold_released_by_id.name or "",
                "chain": c.custody_summary or "",
            }
        )
    return {
        "title": "Custody Exception Register",
        "cols": [
            "consignment",
            "type",
            "state",
            "seal",
            "variance_g",
            "issue",
            "released_by",
            "chain",
        ],
        "labels": {
            "consignment": "Consignment",
            "type": "Type",
            "state": "State",
            "seal": "Seal Verdict",
            "variance_g": "Weight Variance (g)",
            "issue": "Exception",
            "released_by": "Hold Released By",
            "chain": "Recorded Chain",
        },
        "rows": rows,
        "notes": [
            "Seal or weight mismatches at hub intake (the leg is held until a logistics "
            "manager releases it), broken custody chains, lost consignments and scans "
            "recorded with an exception. One row per consignment.",
            period_note(date_from, date_to, "date the leg was booked"),
        ],
        "empty": "No custody exception recorded.",
    }


def _courier_performance_report(env, date_from=None, date_to=None, **params):
    """Courier performance from the real booking records, on each partner's
    contractual SLA; COD held is cash on delivered bookings not yet paid over."""
    bookings = scoped(env, "fix.courier.booking", [], "booked_on", date_from, date_to)
    partners = scoped(env, "fix.courier.partner")
    rows = []
    for partner in partners:
        mine = bookings.filtered(lambda b, p=partner: b.partner_id.id == p.id)
        delivered = mine.filtered(lambda b: b.state == "delivered")
        returned = mine.filtered(lambda b: b.state == "returned")
        sla_days = max(1, -(-(partner.sla_delivery_hours or 48) // 24))
        on_time = delivered.filtered(
            lambda b, d=sla_days: b.delivered_on
            and b.booked_on
            and (b.delivered_on - b.booked_on).days <= d
        )
        rows.append(
            {
                "courier": partner.name,
                "sla": "%dh" % (partner.sla_delivery_hours or 48),
                "bookings": len(mine),
                "delivered": len(delivered),
                "returned": len(returned),
                "on_time_pct": round(100.0 * len(on_time) / len(delivered), 1)
                if delivered
                else None,
                "charges": round(sum(mine.mapped("charged_amount")), 2),
                "cod_open": round(
                    sum(delivered.filtered(lambda b: not b.cod_settled_on).mapped("cod_amount")),
                    2,
                ),
            }
        )
    return {
        "title": "Courier Performance - %d booking(s) across %d partner(s)"
        % (len(bookings), len(partners)),
        "cols": [
            "courier",
            "sla",
            "bookings",
            "delivered",
            "returned",
            "on_time_pct",
            "charges",
            "cod_open",
        ],
        "labels": {
            "courier": "Courier",
            "sla": "Delivery SLA",
            "bookings": "Bookings",
            "delivered": "Delivered",
            "returned": "Returned",
            "on_time_pct": "On-time %",
            "charges": "Charges (৳)",
            "cod_open": "COD Held by Courier (৳)",
        },
        "rows": rows,
        "notes": [
            "On-time = delivered within the courier's contractual SLA (booking date to "
            "delivery date, whole days). COD held is cash on delivered bookings the "
            "courier has not yet paid over (Treasury M50 courier remittance).",
            period_note(date_from, date_to, "booking date"),
        ],
        "empty": "No courier bookings yet.",
    }


def _live_cod_legs(env):
    """COD legs already counted by a live (not disputed) rider settlement or
    courier remittance of the caller's companies."""
    legs = env["fix.consignment"].sudo()
    for model in ("fix.cod.settlement", "fix.courier.remittance"):
        if model in env and "consignment_ids" in env[model]._fields:
            legs |= scoped(env, model, [("state", "!=", "disputed")]).mapped("consignment_ids")
    return legs


def _outstanding_cod_rows(env):
    """Cash on delivery collected and not yet handed in, NOW: delivered
    service-order COD legs not remitted and in no live settlement or
    remittance, per holder (the rider, else the courier)."""
    if "cod_amount" not in env["fix.consignment"]._fields:
        return []
    legs = _legs(env, [("state", "=", "delivered"), ("cod_amount", ">", 0.005)])
    if "cod_remitted_at" in legs._fields:
        legs = legs.filtered(lambda c: not c.cod_remitted_at)
    legs -= _live_cod_legs(env)
    by_holder = {}
    for leg in legs:
        if leg.rider_id:
            key = ("Rider", leg.rider_id.name or "")
        elif "courier_partner_id" in leg._fields and leg.courier_partner_id:
            key = ("Courier", leg.courier_partner_id.name or "")
        else:
            key = ("Unassigned", "")
        entry = by_holder.setdefault(key, {"orders": 0, "amount": 0.0, "oldest": None})
        entry["orders"] += 1
        entry["amount"] += leg.cod_amount or 0.0
        day = dhaka_day(leg.delivered_at or leg.write_date)
        if day and (entry["oldest"] is None or day < entry["oldest"]):
            entry["oldest"] = day
    return [
        {
            "kind": "Outstanding COD (%s)" % kind,
            "settlement": "-",
            "date": "since %s" % v["oldest"] if v["oldest"] else "now",
            "holder": holder,
            "orders": v["orders"],
            "expected": round(v["amount"], 2),
            "remitted": None,
            "charges": None,
            "variance": None,
            "state": "Not handed in",
        }
        for (kind, holder), v in sorted(by_holder.items(), key=lambda kv: -kv[1]["amount"])
    ]


def _cod_settlement_report(env, date_from=None, date_to=None, **params):
    """Cash on delivery, end to end (A02 independent audit M03-N8): the rider
    hand-overs (M50 settlements) and the courier remittances of the period,
    then the COD still outstanding now with whoever holds it. It listed the
    rider settlements only (capped at 200), so courier cash and cash never
    handed in were invisible."""
    rows = []
    if "fix.cod.settlement" in env:
        Settlement = env["fix.cod.settlement"].sudo()
        states = _labels(Settlement, "state")
        for s in scoped(
            env,
            "fix.cod.settlement",
            [],
            "settlement_date",
            date_from,
            date_to,
            order="settlement_date desc, id desc",
        ):
            rows.append(
                {
                    "kind": "Rider hand-over",
                    "settlement": s.name or str(s.id),
                    "date": str(s.settlement_date or "")[:10],
                    "holder": s.rider_id.name or "",
                    "orders": s.order_count,
                    "expected": s.expected_amount,
                    "remitted": s.remitted_amount,
                    "charges": None,
                    "variance": s.variance,
                    "state": states.get(s.state, s.state or ""),
                }
            )
    if "fix.courier.remittance" in env:
        Remittance = env["fix.courier.remittance"].sudo()
        rstates = _labels(Remittance, "state")
        for r in scoped(
            env,
            "fix.courier.remittance",
            [],
            "remittance_date",
            date_from,
            date_to,
            order="remittance_date desc, id desc",
        ):
            rows.append(
                {
                    "kind": "Courier remittance",
                    "settlement": r.name or r.batch_ref or str(r.id),
                    "date": str(r.remittance_date or "")[:10],
                    "holder": r.courier_id.display_name or "",
                    "orders": r.order_count,
                    "expected": r.gross_amount,
                    "remitted": r.net_amount,
                    "charges": r.total_charges,
                    "variance": r.difference,
                    "state": rstates.get(r.state, r.state or ""),
                }
            )
    rows += _outstanding_cod_rows(env)
    return {
        "title": "COD Settlement Report",
        "cols": [
            "kind",
            "settlement",
            "date",
            "holder",
            "orders",
            "expected",
            "remitted",
            "charges",
            "variance",
            "state",
        ],
        "labels": {
            "kind": "What",
            "settlement": "Settlement / Remittance",
            "date": "Date",
            "holder": "Rider / Courier",
            "orders": "COD Orders",
            "expected": "COD Expected (৳)",
            "remitted": "Received (৳)",
            "charges": "Courier Charges (৳)",
            "variance": "Variance (৳)",
            "state": "State",
        },
        "rows": rows,
        "notes": [
            "Rider hand-overs are reconciled against the delivered cash-on-delivery orders "
            "(BRU-LOG-06: zero tolerance for an unexplained variance; a shortage needs an "
            "approval and is recovered through HR). A courier remittance is the COD it covers "
            "less the charges it deducted against what the bank received. Prepared and "
            "settled in Treasury (M50).",
            "Outstanding COD is the cash on delivery collected and not yet handed in or "
            "remitted, as of now, with whoever holds it.",
            period_note(date_from, date_to, "settlement / remittance date"),
        ],
        "empty": "No cash on delivery recorded yet.",
    }


def _reverse_volume_report(env, date_from=None, date_to=None, **params):
    """Reverse logistics: returns to vendor (FR-LOG-024) and legs returned to
    origin (FR-LOG-026), booked in the period."""
    Cons = _cons(env)
    types = _labels(Cons, "consignment_type")
    states = _labels(Cons, "state")
    found = _legs(
        env,
        [
            "|",
            ("state", "in", ("returning", "returned")),
            ("consignment_type", "=", "return_to_vendor"),
        ],
        date_from,
        date_to,
        order="scheduled_date desc, id desc",
    )
    rows = [
        {
            "consignment": c.name,
            "flow": "Return to vendor"
            if c.consignment_type == "return_to_vendor"
            else ("Returning to origin" if c.state == "returning" else "Returned to origin"),
            "type": types.get(c.consignment_type, c.consignment_type),
            "state": states.get(c.state, c.state),
            "reference": c.purchase_order_id.display_name or c.service_order_id.display_name or "",
            "reason": c.exception_note or "",
            "chain": c.custody_summary or "",
        }
        for c in found
    ]
    return {
        "title": "Reverse Logistics Volume",
        "cols": ["consignment", "flow", "type", "state", "reference", "reason", "chain"],
        "labels": {
            "consignment": "Consignment",
            "flow": "Reverse Flow",
            "type": "Type",
            "state": "State",
            "reference": "Order / PO",
            "reason": "Return Reason",
            "chain": "Chain",
        },
        "rows": rows,
        "notes": [
            "Returns to vendor (any state) and legs returned (or returning) to origin.",
            period_note(date_from, date_to, "date the leg was booked"),
        ],
        "empty": "No reverse logistics movement yet.",
    }


def _damage_claims_report(env, date_from=None, date_to=None, **params):
    """Damage & Insurance Claims (spec §14 loss and damage register): the
    claims raised in the period, then the legs booked in the period and lost
    with no claim. A02 independent audit M03-N8: the pack ignored the period
    (and read 300 claims and 200 lost legs at most)."""
    Claim = env["fix.damage.claim"].sudo()
    kinds = _labels(Claim, "damage_kind")
    states = _labels(Claim, "state")
    liability = _labels(Claim, "liability")
    claims = scoped(
        env,
        "fix.damage.claim",
        [],
        "claimed_on",
        date_from,
        date_to,
        order="claimed_on desc, id desc",
    )
    rows = [
        {
            "ref": c.name,
            "consignment": c.consignment_id.name or "",
            "kind": kinds.get(c.damage_kind, c.damage_kind or ""),
            "liability": liability.get(c.liability, c.liability or ""),
            "claimed": c.claimed_amount or None,
            "approved": c.approved_amount or None,
            "settled": c.settled_amount or None,
            "state": states.get(c.state, c.state or ""),
        }
        for c in claims
    ]
    claimed = set(scoped(env, "fix.damage.claim").mapped("consignment_id").ids)
    for c in _legs(env, [("state", "=", "lost")], date_from, date_to):
        if c.id in claimed:
            continue
        rows.append(
            {
                "ref": "No claim yet",
                "consignment": c.name,
                "kind": "Lost in transit",
                "liability": "",
                "claimed": None,
                "approved": None,
                "settled": None,
                "state": "Candidate: last custody %s" % (c.custody_summary or "unknown"),
            }
        )
    return {
        "title": "Damage & Insurance Claims",
        "cols": [
            "ref",
            "consignment",
            "kind",
            "liability",
            "claimed",
            "approved",
            "settled",
            "state",
        ],
        "labels": {
            "ref": "Claim",
            "consignment": "Consignment",
            "kind": "Damage Kind",
            "liability": "Liability",
            "claimed": "Claimed (৳)",
            "approved": "Approved (৳)",
            "settled": "Settled (৳)",
            "state": "State",
        },
        "rows": rows,
        "notes": [
            "Claims raised on consignments, with the payout approved in the M63 approval "
            "inbox (DOFA tier; never by the person who raised it; capped at the claim and "
            "the declared value). Lost consignments without a claim follow as candidates.",
            period_note(date_from, date_to, "claim date (lost legs: booking date)"),
        ],
        "empty": "No damage claim and no lost consignment.",
    }


def _zone_charges_report(env, date_from=None, date_to=None, **params):
    """Distance & Zone Charging: the freight leg's own charging basis —
    origin branch → destination branch with weight and the money columns,
    every leg booked in the period (it read 400 at most)."""
    groups = {}
    for c in _legs(env, [], date_from, date_to):
        key = (
            c.origin_branch_id.name or "—",
            c.dest_branch_id.name or "—",
        )
        row = groups.setdefault(
            key,
            {
                "consignments": 0,
                "chargeable_kg": 0.0,
                "base_freight": 0.0,
                "surcharge": 0.0,
                "insurance": 0.0,
            },
        )
        row["consignments"] += 1
        row["chargeable_kg"] += c.chargeable_weight_kg or 0.0
        row["base_freight"] += c.base_freight_bdt or 0.0
        row["surcharge"] += c.volumetric_surcharge_bdt or 0.0
        row["insurance"] += c.insurance_fee_bdt or 0.0
    rows = [
        {
            "origin": origin,
            "destination": destination,
            "consignments": v["consignments"],
            "chargeable_kg": round(v["chargeable_kg"], 2) or None,
            "base_freight": round(v["base_freight"], 2) or None,
            "surcharge": round(v["surcharge"], 2) or None,
            "insurance": round(v["insurance"], 2) or None,
            "total": round(v["base_freight"] + v["surcharge"] + v["insurance"], 2) or None,
        }
        for (origin, destination), v in sorted(groups.items())
    ]
    return {
        "title": "Distance & Zone Charging",
        "cols": [
            "origin",
            "destination",
            "consignments",
            "chargeable_kg",
            "base_freight",
            "surcharge",
            "insurance",
            "total",
        ],
        "labels": {
            "origin": "Origin Branch",
            "destination": "Destination Branch",
            "consignments": "Consignments",
            "chargeable_kg": "Chargeable (kg)",
            "base_freight": "Base Freight (৳)",
            "surcharge": "Volumetric Surcharge (৳)",
            "insurance": "Insurance (৳)",
            "total": "Total (৳)",
        },
        "rows": rows,
        "notes": [
            "Every leg, priced from its courier's tariff (base + per-kg) or, for an own-fleet "
            "leg, the default BDT 80 + 40/kg until a zone tariff is set; insurance is 1% of "
            "the declared value. Computed per leg - no logistics invoice is raised yet (M20).",
            period_note(date_from, date_to, "date the leg was booked"),
        ],
    }


def _manifest_register_report(env, date_from=None, date_to=None, **params):
    """Item Manifests: the dispatch manifest per consignment — packaging,
    security bag, seals, weights and declared value; every leg of the period
    (it read 200 at most)."""
    Cons = _cons(env)
    type_labels = dict(Cons._fields["consignment_type"].selection)
    state_labels = dict(Cons._fields["state"].selection)
    pkg_labels = dict(Cons._fields["packaging_type"].selection)
    rows = []
    for c in _legs(env, [], date_from, date_to, order="scheduled_date desc, id desc"):
        rows.append(
            {
                "name": c.name,
                "type": type_labels.get(c.consignment_type, c.consignment_type),
                "state": state_labels.get(c.state, c.state),
                "packaging": pkg_labels.get(c.packaging_type, c.packaging_type or "—"),
                "bag": c.security_bag_barcode or "—",
                "seal": c.outbound_seal_number or "—",
                "chargeable_kg": c.chargeable_weight_kg or None,
                "declared": c.declared_value_bdt or None,
            }
        )
    return {
        "title": "Item Manifests",
        "cols": ["name", "type", "state", "packaging", "bag", "seal", "chargeable_kg", "declared"],
        "labels": {
            "name": "Consignment No.",
            "type": "Type",
            "state": "State",
            "packaging": "Packaging",
            "bag": "Security Bag",
            "seal": "Outbound Seal",
            "chargeable_kg": "Chargeable (kg)",
            "declared": "Declared Value (৳)",
        },
        "rows": rows,
        "notes": [
            "The physical dispatch manifest fields each consignment carries; "
            "weights reconcile at hub intake (variance is flagged on the leg).",
            period_note(date_from, date_to, "date the leg was booked"),
        ],
    }


def _rider_day_report(env, date_from=None, date_to=None, **params):
    """The rider's day: assigned legs per rider per run date (Dhaka) with the
    live state mix and carried weight. Serves Route Manifests and the Rider
    App (P09) preview (route_manifest / rider_day below)."""
    groups = {}
    for c in _legs(env, [("rider_id", "!=", False)], date_from, date_to, "scheduled_date"):
        stamp = c.scheduled_date or c.create_date
        # A02 ERP audit pass 2 X5-23: the run date is the Dhaka day
        day = dhaka_day(stamp)
        key = (c.rider_id.name, day)
        row = groups.setdefault(
            key, {"jobs": 0, "open": 0, "transit": 0, "delivered": 0, "kg": 0.0, "value": 0.0}
        )
        row["jobs"] += 1
        if c.state in ("draft", "confirmed"):
            row["open"] += 1
        elif c.state in ("in_transit", "held", "returning"):
            row["transit"] += 1
        elif c.state in ("delivered", "returned"):
            row["delivered"] += 1
        row["kg"] += c.chargeable_weight_kg or 0.0
        row["value"] += c.declared_value_bdt or 0.0
    rows = [
        {
            "rider": rider,
            "day": str(day),
            "jobs": v["jobs"],
            "to_start": v["open"] or None,
            "in_progress": v["transit"] or None,
            "completed": v["delivered"] or None,
            "chargeable_kg": round(v["kg"], 2) or None,
            "declared": round(v["value"], 2) or None,
        }
        for (rider, day), v in sorted(groups.items(), key=lambda kv: (kv[0][1], kv[0][0]))
    ]
    return {
        "title": params.get("_title") or "Rider App (P09) Preview",
        "cols": [
            "rider",
            "day",
            "jobs",
            "to_start",
            "in_progress",
            "completed",
            "chargeable_kg",
            "declared",
        ],
        "labels": {
            "rider": "Rider",
            "day": "Run Date",
            "jobs": "Legs",
            "to_start": "Not Started",
            "in_progress": "In Transit / Held",
            "completed": "Delivered / Returned",
            "chargeable_kg": "Load (kg)",
            "declared": "Load Value (৳)",
        },
        "rows": rows,
        "notes": [
            params.get("_note")
            or "What P09 shows the rider at day start: assigned legs by run date with "
            "the live state mix, carried weight and value.",
            period_note(date_from, date_to, "run date"),
        ],
        "empty": "No consignment has a rider assigned.",
    }


def _route_manifest_report(env, date_from=None, date_to=None, **params):
    """Route Manifests: the same rider-day grouping, titled for the
    coordinator (there is no stored manifest record; stop sequencing and route
    optimisation are not built - FR-LOG-014)."""
    return _rider_day_report(
        env,
        date_from=date_from,
        date_to=date_to,
        _title="Route Manifests",
        _note="Each rider's legs per run date with the load carried (weight and declared "
        "value, for FR-LOG-029 load limits). Stop order is not sequenced yet.",
    )


REPORTS = {
    "cycle_time": _cycle_time_report,
    "custody_exceptions": _custody_exception_report,
    "courier_performance": _courier_performance_report,
    "cod_settlement": _cod_settlement_report,
    "reverse_volume": _reverse_volume_report,
    "damage_claims": _damage_claims_report,
    # M03 sweep audit 2026-11-06: the three screens that borrowed the nearest
    # report now have their own computed packs (D14/D17 variant fix).
    "zone_charges": _zone_charges_report,
    "manifest_register": _manifest_register_report,
    "rider_day": _rider_day_report,
    "route_manifest": _route_manifest_report,
}


class P03M03Controller(http.Controller):
    @http.route("/p03/logistics/kpis", type="jsonrpc", auth="user", readonly=True)
    def logistics_kpis(self, **kw):
        _require_internal(request.env)
        try:
            return read_scope.module_kpis(request.env, "M03", kpis)
        except Exception:
            _logger.exception("p03 logistics_kpis failed")
            return {"error": "KPI computation failed"}
