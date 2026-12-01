# A02 · M02 Field Service & Dispatch — models the generic workspace screens
# may read, the workflow methods they may call (/p03/model/records,
# /p03/model/action), the module KPI payload (/p03/field/kpis) and the
# built-in reports (/p03/model/report). Same contract as a02/m01.py.
#
# The bespoke dispatch surfaces (board with suggestions, the live map) are
# served by /p03/field/* endpoints below + the existing /p03/dispatch/map_data.
import datetime
import logging

import pytz
from odoo import fields, http
from odoo.http import request

from .. import p03_read_scope as read_scope
from ..p03_service_order_api import _require_internal
from ._scope import dhaka_today, period_bounds, period_note, scope_domain, scoped, scoped_count

_logger = logging.getLogger(__name__)

SURFACES = {
    "fix.field.order": {
        "order": "scheduled_start desc, id desc",
        "limit": 200,
        # A02 audit P0: every method checks its own authority (dispatcher for
        # dispatch, reassign, the geofence waiver and cancel in dispatch; the
        # assigned technician for accept, decline and progress).
        "actions": {
            "action_request_dispatch",
            # action_dispatch is NOT here (M02 capture audit 2026-11-18): the
            # workspace dispatches by saving a fix.dispatch.decision, which
            # keeps the engine's first choice and the override reason
            # (BRU-FSM-04); a bare dispatch would bypass both.
            "action_reassign",
            # A09 M22-F3: an uncertified technician needs a routed waiver
            "action_request_certification_waiver",
            "action_accept",
            "action_decline",
            "action_start_travel",
            "action_waive_geofence",
            "action_arrive",
            "action_start_work",
            "action_record_collection",
            "action_complete",
            "action_handover_field_cash",
            # A02 ERP audit M02-F1: a cashier of the order's branch accepts the
            # declared cash into that branch's drawer (the method checks who)
            "action_accept_field_cash",
            # A02 ERP audit M02-F3: the dispatcher moves the arrival fence
            "action_set_geofence",
            "action_cancel",
        },
        # int5 (decision 2): the branch cashier who accepts the declared field
        # cash holds no field-order row (the order is field service's
        # register); the method checks who (cashier / branch manager of the
        # order's branch, never the collector) and reads as the service
        "actions_beyond_scope": {"action_accept_field_cash"},
    },
    # A02 audit M02-P2: parts fitted on site. Lines are written by the
    # technician app (consume_part) and frozen once fitted, so the workspace
    # reads them and calls nothing.
    "fix.field.order.part": {
        "order": "id desc",
        "limit": 200,
        "actions": set(),
    },
    "fix.field.route": {
        "order": "date desc, id desc",
        "limit": 100,
        "actions": {"action_optimize_route", "action_start_route", "action_complete_route"},
    },
    "fix.field.decline.log": {
        "order": "id desc",
        "limit": 100,
        "actions": set(),
    },
    "fix.technician.location": {
        "order": "timestamp desc, id desc",
        "limit": 100,
        "actions": set(),
    },
    "fix.work.order": {
        "order": "id desc",
        "limit": 200,
        # action_assign: the dispatcher-only way to name a slot's technician
        # (it checks the dispatcher group itself and sets the slot Assigned)
        "actions": {"action_assign", "action_request_certification_waiver"},
    },
    "fix.geofence": {
        "order": "id",
        "limit": 100,
        "actions": set(),
    },
    "fix.offline.idempotency.ledger": {
        # Offline Sync Monitor (registry screen M02-offline): the P02 app's
        # command journal — replay status and conflicts, read-only.
        "order": "client_created_at desc, id desc",
        "limit": 300,
        "actions": set(),
    },
    # M02 capture audit (2026-11-18): the six capture registers. Each model
    # checks who may write it; the workspace saves them through their forms.
    "fix.dispatch.decision": {"order": "decided_at desc, id desc", "limit": 200, "actions": set()},
    "fix.technician.device": {
        "order": "state, enrolled_at desc, id desc",
        "limit": 200,
        "actions": {"action_revoke"},
    },
    "fix.offline.conflict.review": {
        "order": "reviewed_at desc, id desc",
        "limit": 200,
        "actions": set(),
    },
    "fix.tracking.pause": {
        "order": "started_at desc, id desc",
        "limit": 200,
        "actions": {"action_end"},
    },
    "fix.field.visit.exception": {
        "order": "recorded_at desc, id desc",
        "limit": 200,
        # A02 ERP audit pass 2 M02-12 (D21): a dispatcher waives the fee
        "actions": {"action_waive_fee"},
    },
    "fix.field.cash.recon": {
        "order": "recon_date desc, id desc",
        "limit": 200,
        # A08 wave 7 (M50): the treasury extension clears an open variance
        # (cash/payroll recovery, or an investigated close) after confirmation.
        # A02 independent M02-N10: a cashier/branch manager accepts a surplus.
        "actions": {
            "action_submit",
            "action_confirm",
            "action_clear_variance",
            "action_accept_overage",
        },
    },
    # fix.workshop.evidence (Field Evidence Hub) is already surfaced by the
    # M31 workshop module in this same area's SURFACES — declaring it twice
    # raises "declared by two modules", so M02's screen reads that surface.
}

_ACTIVE_FIELD_STATES = ("dispatched", "accepted", "en_route", "arrived", "in_progress")
_OPEN_FIELD_STATES = (*_ACTIVE_FIELD_STATES, "draft", "pending_dispatch", "declined")


def _field(env):
    return env["fix.field.order"].sudo().with_context(lang="en_US")


LOCAL_TZ = "Asia/Dhaka"

# A02 independent audit X-N2 / M02-N9: every pack is a HISTORY pack (it
# honours date_from / date_to on the business date named here) unless it is
# listed in SNAPSHOT_REPORTS. tests/test_a02_report_scope.py enforces both.
HISTORY_REPORTS = {
    "crews": ("fix.work.order", "create_date"),
    "dispatch_by_zone": ("fix.field.order", "scheduled_start"),
    "dispatch_performance": ("fix.field.order", "scheduled_start"),
    "travel_time": ("fix.field.order", "completed_at"),
    "jobs_per_technician": ("fix.field.order", "completed_at"),
    "field_exceptions": ("fix.field.decline.log", "decline_date"),
    "van_stock": ("fix.stock.van.recon", "recon_date"),
    "field_payments": ("fix.field.order", "completed_at"),
    "technician_utilization": ("fix.field.order", "completed_at"),
    "ftfr_by_skill": ("fix.field.order", "completed_at"),
    "geofence_delays": ("fix.field.order", "arrived_at"),
    "cash_recon": ("fix.field.cash.recon", "recon_date"),
    "lone_worker": ("fix.hse.loneworker", "checkin_time"),
    "panic_alerts": ("fix.offline.idempotency.ledger", "client_created_at"),
}
SNAPSHOT_REPORTS = {
    "zone_workload": "open field orders per zone now",
    "day_queue": "today's scheduled field orders",
}
NO_RECORD_REPORTS = set()
# a utilisation needs a window: with no period the pack measures the last 30 days
_UTIL_DEFAULT_DAYS = 30


def kpis(env):
    """The M02 module-tile KPI row — measured off the real field tables,
    through the shared A02 scope (caller's companies, Dhaka days).

    A02 ERP audit M02-F21: the completed set was the first 500 rows in the
    model's default order (priority, schedule), not the last week's; the
    unassigned count included drafts nobody had submitted; an order with no
    scheduled start counted as a late arrival; and "now" was the server's
    local clock compared with UTC stamps."""
    FieldOrder = _field(env)
    company_domain = scope_domain(env, "fix.field.order")
    now = fields.Datetime.now()
    today = dhaka_today()
    week_from = today - datetime.timedelta(days=6)

    # Jobs / Tech / Day: completed field jobs per active technician, last 7 Dhaka days
    recent = scoped(
        env,
        "fix.field.order",
        [("state", "=", "completed"), ("technician_id", "!=", False)],
        "completed_at",
        week_from,
        today,
    )
    active_techs = len(
        set(
            FieldOrder.search(
                [
                    *company_domain,
                    ("state", "in", _ACTIVE_FIELD_STATES),
                    ("technician_id", "!=", False),
                ]
            ).technician_id.ids
        )
        | set(recent.technician_id.ids)
    )
    jobs_tech_day = round(len(recent) / max(active_techs, 1) / 7.0, 1) if recent else 0.0

    # on time = arrived at or before the scheduled start; only an order that
    # HAD a scheduled start can be on time or late
    measured = [
        *company_domain,
        ("state", "not in", ("draft", "cancelled")),
        ("arrived_at", "!=", False),
        ("scheduled_start", "!=", False),
    ]
    arrived = FieldOrder.search_count(measured)
    on_time = FieldOrder.search_count([*measured, ("on_time_arrival", "=", True)])

    # travel share over the last week's completed jobs: travel vs (travel +
    # on-site), on-site from started_work_at to completed_at
    travel_total = onsite = 0.0
    for fo in recent:
        if fo.actual_travel_minutes > 0:
            travel_total += fo.actual_travel_minutes
        onsite += _onsite_minutes(fo)
    travel_share = (
        round(100.0 * travel_total / (travel_total + onsite), 1)
        if (travel_total + onsite)
        else None
    )

    # waiting for a dispatcher for more than 15 minutes: submitted (or
    # returned) to the queue, never a draft nobody has submitted
    cutoff = now - datetime.timedelta(minutes=15)
    aged_15m = FieldOrder.search_count(
        [
            *company_domain,
            ("state", "in", ("pending_dispatch", "declined")),
            "|",
            ("dispatch_requested_at", "<", cutoff),
            "&",
            ("dispatch_requested_at", "=", False),
            ("write_date", "<", cutoff),
        ]
    )

    applied = scoped_count(env, "fix.offline.idempotency.ledger", [("status", "=", "applied")])
    total_ledger = scoped_count(env, "fix.offline.idempotency.ledger")

    dispatched_orders = FieldOrder.search_count(
        [*company_domain, ("state", "in", (*_ACTIVE_FIELD_STATES, "completed"))]
    )
    # KPI-013 "automatic assignment rate": automatic dispatches / dispatches.
    # Every dispatch is a dispatcher's choice from the suggestion engine (no
    # automatic dispatch exists, FR-FSM-002), so the rate is 0 % once there
    # are dispatches.
    auto_assignment = 0.0 if dispatched_orders else None

    return {
        "jobs_tech_day": jobs_tech_day,
        "auto_assignment": auto_assignment,
        "on_time_arrival": round(100.0 * on_time / arrived, 1) if arrived else None,
        "travel_share": travel_share,
        "unassigned_15m": aged_15m,
        "offline_sync_health": round(100.0 * applied / total_ledger, 1) if total_ledger else None,
    }


# ---------------------------------------------------------------- reports


def _onsite_minutes(fo):
    """Minutes on site: start of work to completion (0 when not measured)."""
    if fo.started_work_at and fo.completed_at:
        return max(0.0, (fo.completed_at - fo.started_work_at).total_seconds() / 60.0)
    return 0.0


def _available_minutes(employee, date_from, date_to):
    """The technician's working minutes in the Dhaka days date_from..date_to,
    from their working calendar (net of their recorded leave). None when they
    have no working calendar: the utilisation is then not measured."""
    start, end = period_bounds(date_from, date_to)
    data = employee.sudo()._get_work_days_data_batch(
        pytz.utc.localize(start), pytz.utc.localize(end)
    )
    hours = (data.get(employee.id) or {}).get("hours") or 0.0
    return hours * 60.0 if hours > 0 else None


def _utilization_report(env, date_from=None, date_to=None, **params):
    """Technician Utilisation (KPI-012): per technician, the minutes worked on
    site on jobs completed in the period as a share of their WORKING time in
    the period (their working calendar, net of leave); travel beside it.

    A02 independent audit M02-N9: the pack ignored the period and its
    'utilisation' was on-site / (on-site + travel), which is the complement of
    the travel share and reads 100 % for a technician with one job a month.
    With no period the last 30 Bangladesh days are measured (a utilisation
    needs a window)."""
    if not (date_from or date_to):
        date_to = dhaka_today()
        date_from = date_to - datetime.timedelta(days=_UTIL_DEFAULT_DAYS - 1)
    elif not date_from or not date_to:
        date_from = date_from or date_to
        date_to = date_to or dhaka_today()
    done = scoped(
        env,
        "fix.field.order",
        [("state", "=", "completed"), ("technician_id", "!=", False)],
        "completed_at",
        date_from,
        date_to,
    )
    dispatched = scoped(
        env,
        "fix.field.order",
        [("technician_id", "!=", False), ("state", "!=", "cancelled")],
        "dispatched_at",
        date_from,
        date_to,
    )
    rows = []
    for tech in (done.technician_id | dispatched.technician_id).sorted("name"):
        mine = done.filtered(lambda o, t=tech: o.technician_id == t)
        travel = sum(max(0.0, o.actual_travel_minutes or 0.0) for o in mine)
        onsite = sum(_onsite_minutes(o) for o in mine)
        available = _available_minutes(tech, date_from, date_to)
        rows.append(
            {
                "technician": tech.name,
                "jobs": len(dispatched.filtered(lambda o, t=tech: o.technician_id == t)),
                "completed": len(mine),
                "travel_min": round(travel),
                "onsite_min": round(onsite),
                "available_min": round(available) if available else None,
                "utilization_pct": round(100.0 * onsite / available, 1) if available else None,
                "travel_pct": round(100.0 * travel / available, 1) if available else None,
            }
        )
    rows.sort(key=lambda r: (-(r["utilization_pct"] or -1), r["technician"]))
    return {
        "title": "Technician Utilisation & Travel Time",
        "cols": [
            "technician",
            "jobs",
            "completed",
            "travel_min",
            "onsite_min",
            "available_min",
            "utilization_pct",
            "travel_pct",
        ],
        "labels": {
            "technician": "Technician",
            "jobs": "Jobs Dispatched",
            "completed": "Jobs Completed",
            "travel_min": "Travel Time (min)",
            "onsite_min": "On-Site Work (min)",
            "available_min": "Working Time (min)",
            "utilization_pct": "Utilisation % (KPI-012)",
            "travel_pct": "Travel % of Working Time",
        },
        "rows": rows,
        "notes": [
            "Utilisation = minutes worked on site (start of work to completion, jobs "
            "completed in the period) / the technician's working minutes in the period, from "
            "their working calendar net of recorded leave. A technician with no working "
            "calendar shows no utilisation rather than an invented one.",
            "Travel runs from leaving for the job to arriving on site.",
            period_note(date_from, date_to, "completion date"),
        ],
        "empty": "No technician had a field job in the period.",
    }


def _geofence_delay_report(env, date_from=None, date_to=None, **params):
    """Geofence Breach & Delay Log, from the arrivals themselves: the field
    orders of the viewer's companies (and the period) whose arrival was NOT
    proven by a fence, and how late the arrival was against the window."""
    from odoo.addons.cd_field_service.models.fix_field_order import _point_in_fence

    orders = scoped(
        env,
        "fix.field.order",
        [("arrived_at", "!=", False)],
        "arrived_at",
        date_from,
        date_to,
        order="arrived_at desc, id desc",
    )
    rows = []
    for fo in orders:
        fences = fo._fix_arrival_fences()
        has_pos = bool(fo.arrival_latitude or fo.arrival_longitude)
        inside = has_pos and any(
            _point_in_fence(f, fo.arrival_latitude, fo.arrival_longitude) for f in fences
        )
        if fo.geofence_waived_by:
            kind = "Arrival under dispatcher waiver"
            detail = "Waived by %s: %s" % (fo.geofence_waived_by.name, fo.geofence_waive_reason)
        elif fences and not inside:
            kind = "Arrival outside the geofence"
            detail = "Checked in at %.5f, %.5f" % (fo.arrival_latitude, fo.arrival_longitude)
        elif not fences:
            kind = "Arrival with no geofence"
            detail = (
                "Checked in at %.5f, %.5f" % (fo.arrival_latitude, fo.arrival_longitude)
                if has_pos
                else "No position recorded"
            )
        else:
            continue
        due = fo.scheduled_end or fo.scheduled_start
        late = round((fo.arrived_at - due).total_seconds() / 60.0) if due else None
        rows.append(
            {
                "event_type": kind,
                "ref": fo.name,
                "territory": fo.zone_id.name or "",
                "technician": fo.technician_id.name or "",
                "detail": detail,
                "delay": ("+%d min" % late) if late and late > 0 else ("on time" if due else ""),
                "at": _dhaka_stamp(fo.arrived_at),
            }
        )
    return {
        "title": "Geofence Breach & Delay Log",
        "cols": ["event_type", "ref", "territory", "technician", "detail", "delay", "at"],
        "labels": {
            "event_type": "Arrival",
            "ref": "Field Order",
            "territory": "Zone",
            "technician": "Technician",
            "detail": "Detail",
            "delay": "Late Against Window",
            "at": "Arrived At (Dhaka)",
        },
        "rows": rows,
        "notes": [
            "Arrivals a geofence did not prove: under a dispatcher's waiver, outside the "
            "order's fence, or where no fence was drawn. Lateness is against the end of the "
            "appointment window.",
            period_note(date_from, date_to, "arrival time"),
        ],
        "empty": "Every arrival in the period was inside its geofence.",
    }


def _dhaka_stamp(stamp):
    if not stamp:
        return ""
    return pytz.utc.localize(stamp).astimezone(pytz.timezone(LOCAL_TZ)).strftime("%Y-%m-%d %H:%M")


def _zones(env):
    """The dispatch zones (shared master data, no company)."""
    return env["fix.zone"].sudo().search([])


def _dispatch_performance_report(env, date_from=None, date_to=None, **params):
    """Dispatch Performance by Zone: the field orders booked for the period
    (their appointment), per zone: dispatched, accepted, mean acceptance time,
    on-time arrival, actual travel minutes, and the declines LOGGED in the
    period. A zone with no dispatched job shows no mean, never a zero.

    A02 independent audit M02-N9: the pack ignored the period and counted an
    order's LAST decline reason, so a job declined three times counted once
    and a reassigned one not at all; the decline log is the record."""
    orders = scoped(env, "fix.field.order", [], "scheduled_start", date_from, date_to)
    declines = scoped(env, "fix.field.decline.log", [], "decline_date", date_from, date_to)
    declines_by_zone = {}
    for log in declines:
        zone_id = log.field_order_id.zone_id.id
        declines_by_zone[zone_id] = declines_by_zone.get(zone_id, 0) + 1
    rows = []
    for zone in _zones(env):
        mine = orders.filtered(lambda o, z=zone: o.zone_id == z)
        dispatched = mine.filtered(lambda o: o.dispatched_at)
        accepted = [o for o in dispatched if o.accepted_at]
        waits = [
            (o.accepted_at - o.dispatched_at).total_seconds() / 60.0
            for o in accepted
            if o.accepted_at and o.dispatched_at
        ]
        completed = mine.filtered(lambda o: o.state == "completed")
        on_time = len(completed.filtered(lambda o: o.on_time_arrival))
        travels = [o.actual_travel_minutes for o in mine if o.actual_travel_minutes]
        rows.append(
            {
                "zone": zone.name,
                "jobs": len(mine),
                "dispatched": len(dispatched),
                "accepted": len(accepted),
                "avg_accept_min": round(sum(waits) / len(waits), 1) if waits else None,
                "completed": len(completed),
                "on_time_pct": round(100.0 * on_time / len(completed), 1) if completed else None,
                "avg_travel_min": round(sum(travels) / len(travels), 1) if travels else None,
                "declines": declines_by_zone.get(zone.id, 0),
            }
        )
    rows.sort(key=lambda r: (-r["jobs"], r["zone"]))
    total_jobs = sum(r["jobs"] for r in rows)
    return {
        "title": "Dispatch Performance by Zone - %d job(s) across %d zone(s)"
        % (total_jobs, len(rows)),
        "cols": [
            "zone",
            "jobs",
            "dispatched",
            "accepted",
            "avg_accept_min",
            "completed",
            "on_time_pct",
            "avg_travel_min",
            "declines",
        ],
        "labels": {
            "zone": "Zone",
            "jobs": "Jobs Booked",
            "dispatched": "Dispatched",
            "accepted": "Accepted",
            "avg_accept_min": "Mean accept (min)",
            "completed": "Completed",
            "on_time_pct": "On-time %",
            "avg_travel_min": "Mean travel (min)",
            "declines": "Declines Logged",
        },
        "rows": rows,
        "notes": [
            "Jobs are the field orders booked for the period (their appointment). Acceptance "
            "time is the time from dispatch until the technician accepted. On-time % covers "
            "completed jobs only. Declines are every decline recorded in the period (the "
            "decline log), by the zone of the job.",
            period_note(date_from, date_to, "appointment date"),
        ],
        "empty": "No field orders in any zone yet.",
    }


def _zone_workload_report(env, **params):
    """Territory Workload Balance: open field orders per dispatch zone, now."""
    FieldOrder = _field(env)
    company = scope_domain(env, "fix.field.order")
    rows = []
    for zone in _zones(env):
        open_jobs = FieldOrder.search_count(
            [*company, ("zone_id", "=", zone.id), ("state", "in", _OPEN_FIELD_STATES)]
        )
        unassigned = FieldOrder.search_count(
            [
                *company,
                ("zone_id", "=", zone.id),
                ("state", "in", ("draft", "pending_dispatch", "declined")),
            ]
        )
        rows.append({"zone": zone.name, "open": open_jobs, "unassigned": unassigned})
    rows.sort(key=lambda r: -r["open"])
    return {
        "title": "Territory Workload Balance",
        "cols": ["zone", "open", "unassigned"],
        "labels": {"zone": "Zone", "open": "Open Jobs", "unassigned": "Unassigned"},
        "rows": rows,
        "notes": ["Open (non-cancelled) field orders per dispatch zone, live counts."],
    }


_PAY_STATUS = {
    "pending_handover": "Cash still with the technician",
    "pending_acceptance": "Cash declared, awaiting the branch cashier",
    "pending_settlement": "Settlement not recorded on the service order",
}


def _field_pay_status(fo):
    """The reconciliation status of one field order's own collection."""
    if fo.onsite_payment_state == "settled":
        order = fo.order_id
        if order and order.settlement_verified:
            return "Reconciled (verified by %s)" % (order.settlement_verified_by.name or "-")
        return "Recorded on the service order, not yet verified"
    if fo.onsite_payment_state in _PAY_STATUS:
        return _PAY_STATUS[fo.onsite_payment_state]
    if fo.onsite_payment_method == "corporate_credit":
        return "Billed on corporate credit"
    return "No on-site collection"


def _field_pay_report(env, date_from=None, date_to=None, **params):
    """On-Site Payment Reconciliation, from each completed field order's OWN
    collection: what was collected, how, its TrxID or drawer, and where the
    money stands. A02 independent audit: every order of the period (it read
    the newest 500)."""
    FieldOrder = _field(env)
    completed = scoped(
        env,
        "fix.field.order",
        [("state", "=", "completed")],
        "completed_at",
        date_from,
        date_to,
        order="completed_at desc, id desc",
    )
    methods = dict(FieldOrder._fields["onsite_payment_method"].selection)
    rows = []
    for fo in completed:
        order = fo.order_id
        if fo.onsite_payment_method == "cash":
            reference = (
                "Cash shift #%s" % fo.cash_shift_id.id if fo.cash_shift_id else "COD/%s" % fo.name
            )
        else:
            reference = fo.onsite_payment_trx_id or "-"
        rows.append(
            {
                "field_order": fo.name,
                "service_order": order.name if order else "-",
                "customer": order.customer_id.name if order and order.customer_id else "-",
                "amount": round(fo.onsite_collection_amount or 0.0, 2),
                "method": methods.get(fo.onsite_payment_method, fo.onsite_payment_method or "-"),
                "receipt": reference,
                "status": _field_pay_status(fo),
                "completed_at": _dhaka_stamp(fo.completed_at),
            }
        )
    open_cash = round(
        sum(
            r["amount"]
            for r, fo in zip(rows, completed, strict=True)
            if fo.onsite_payment_state in ("pending_handover", "pending_acceptance")
        ),
        2,
    )
    return {
        "title": "On-Site Payment Reconciliation - BDT %.2f of field cash not yet in a drawer"
        % open_cash,
        "cols": [
            "field_order",
            "service_order",
            "customer",
            "amount",
            "method",
            "receipt",
            "status",
            "completed_at",
        ],
        "labels": {
            "field_order": "Field Order",
            "service_order": "Service Order",
            "customer": "Customer",
            "amount": "Collected On Site (BDT)",
            "method": "Channel",
            "receipt": "TrxID / Drawer",
            "status": "Reconciliation",
            "completed_at": "Completed At (Dhaka)",
        },
        "rows": rows,
        "notes": [
            "Each row is the field order's own collection. Cash is reconciled when a cashier "
            "of the service order's branch has accepted it into that branch's drawer and the "
            "service order's settlement is verified; an MFS collection when its TrxID is "
            "verified on the service order.",
            period_note(date_from, date_to, "completion date"),
        ],
        "empty": "No completed field orders in scope.",
    }


def _travel_time_report(env, date_from=None, date_to=None, **params):
    """Travel-Time Analysis: per technician, measured travel minutes against
    on-site minutes on the jobs completed in the period (no estimates).
    A02 independent audit M02-N9: the pack ignored the period."""
    done = scoped(
        env,
        "fix.field.order",
        [("state", "=", "completed"), ("technician_id", "!=", False)],
        "completed_at",
        date_from,
        date_to,
    )
    rows = []
    for tech in done.technician_id:
        jobs = done.filtered(lambda o, t=tech: o.technician_id == t)
        travel = sum(max(0.0, o.actual_travel_minutes or 0.0) for o in jobs)
        onsite = sum(_onsite_minutes(o) for o in jobs)
        total = travel + onsite
        rows.append(
            {
                "technician": tech.name,
                "jobs": len(jobs),
                "travel_min": round(travel, 1),
                "onsite_min": round(onsite, 1),
                "travel_share": round(100.0 * travel / total, 1) if total else None,
            }
        )
    rows.sort(key=lambda r: -r["travel_min"])
    return {
        "title": "Travel-Time Analysis",
        "cols": ["technician", "jobs", "travel_min", "onsite_min", "travel_share"],
        "labels": {
            "technician": "Technician",
            "jobs": "Completed Jobs",
            "travel_min": "Travel (min)",
            "onsite_min": "On-site (min)",
            "travel_share": "Travel Share %",
        },
        "rows": rows,
        "notes": [
            "Travel minutes are the actual travel time recorded on each dispatch; on-site "
            "minutes run from the start of work to completion. Nothing is estimated.",
            period_note(date_from, date_to, "completion date"),
        ],
        "empty": "No completed field jobs in the period.",
    }


def _jobs_per_technician_report(env, date_from=None, date_to=None, **params):
    """Jobs per Technician: jobs completed in the period, arrivals in the
    period and how many were on time, and the jobs each still has open now.
    A02 independent audit M02-N9: the pack ignored the period."""
    done = scoped(
        env,
        "fix.field.order",
        [("state", "=", "completed"), ("technician_id", "!=", False)],
        "completed_at",
        date_from,
        date_to,
    )
    arrived = scoped(
        env,
        "fix.field.order",
        [("technician_id", "!=", False), ("scheduled_start", "!=", False)],
        "arrived_at",
        date_from,
        date_to,
    )
    open_now = scoped(
        env,
        "fix.field.order",
        [("technician_id", "!=", False), ("state", "in", _OPEN_FIELD_STATES)],
    )
    rows = []
    for tech in (done.technician_id | open_now.technician_id | arrived.technician_id).sorted(
        "name"
    ):
        completed = len(done.filtered(lambda o, t=tech: o.technician_id == t))
        open_jobs = len(open_now.filtered(lambda o, t=tech: o.technician_id == t))
        mine_arrived = arrived.filtered(lambda o, t=tech: o.technician_id == t and o.arrived_at)
        rows.append(
            {
                "technician": tech.name,
                "open": open_jobs,
                "completed": completed,
                "total": open_jobs + completed,
                "arrivals": len(mine_arrived),
                "on_time": len(mine_arrived.filtered("on_time_arrival")),
            }
        )
    rows.sort(key=lambda r: -r["total"])
    return {
        "title": "Jobs per Technician",
        "cols": ["technician", "open", "completed", "total", "arrivals", "on_time"],
        "labels": {
            "technician": "Technician",
            "open": "Open Jobs (now)",
            "completed": "Completed",
            "total": "Total",
            "arrivals": "Arrivals",
            "on_time": "On-Time Arrivals",
        },
        "rows": rows,
        "notes": [
            "Completed jobs and arrivals are those of the period; open jobs are counted as of "
            "now. A job is on time when the technician arrived within the promised window.",
            period_note(date_from, date_to, "completion / arrival time"),
        ],
        "empty": "No technician-assigned field jobs.",
    }


def _field_exceptions_report(env, date_from=None, date_to=None, **params):
    """Field Exception Summary — declined dispatches, failed visits (by type,
    zone and technician, with the wasted-visit fee) and cancellations, in the
    period. A02 independent audit: declines are dated by their decline time
    (they were filtered on the log row's creation)."""
    declining = {}
    for log in scoped(env, "fix.field.decline.log", [], "decline_date", date_from, date_to):
        reason = dict(log._fields["reason"].selection).get(log.reason, log.reason or "other")
        declining[reason] = declining.get(reason, 0) + 1
    rows = [
        {"exception": "Declined dispatch: %s" % reason, "zone": "", "technician": "", "count": n}
        for reason, n in sorted(declining.items(), key=lambda kv: -kv[1])
    ]
    Visit = env["fix.field.visit.exception"].sudo()
    labels = dict(Visit._fields["exception_type"].selection)
    failed = {}
    for v in scoped(env, "fix.field.visit.exception", [], "recorded_at", date_from, date_to):
        key = (
            labels.get(v.exception_type, v.exception_type),
            v.zone_id.name or "",
            v.technician_id.name or "",
        )
        row = failed.setdefault(key, {"count": 0, "fee": 0.0, "waived": 0.0})
        row["count"] += 1
        if v.fee_waived_by_id:
            row["waived"] += v.wasted_fee_bdt
        else:
            row["fee"] += v.wasted_fee_bdt
    for (kind, zone, tech), v in sorted(failed.items(), key=lambda kv: -kv[1]["count"]):
        rows.append(
            {
                "exception": "Failed visit: %s" % kind,
                "zone": zone,
                "technician": tech,
                "count": v["count"],
                "fee": round(v["fee"], 2) or None,
                "waived": round(v["waived"], 2) or None,
            }
        )
    # a field order carries no cancellation stamp: its last change dates it
    cancelled = scoped_count(
        env, "fix.field.order", [("state", "=", "cancelled")], "write_date", date_from, date_to
    )
    rows.append(
        {"exception": "Cancelled field orders", "zone": "", "technician": "", "count": cancelled}
    )
    return {
        "title": "Field Exception Summary",
        "cols": ["exception", "zone", "technician", "count", "fee", "waived"],
        "labels": {
            "exception": "Exception",
            "zone": "Zone",
            "technician": "Technician",
            "count": "Occurrences",
            "fee": "Wasted-Visit Fee (BDT)",
            "waived": "Fee Waived (BDT)",
        },
        "rows": rows,
        "notes": [
            "Declines are the jobs technicians turned down, with their recorded reason; failed "
            "visits are grouped by what happened, zone and technician, with the wasted-visit "
            "fee charged or waived (D21); cancellations are field jobs that were cancelled.",
            period_note(date_from, date_to),
        ],
        "empty": "No field exceptions recorded.",
    }


def _van_stock_report(env, date_from=None, date_to=None, **params):
    """Van Stock Variance — the van counts taken in the period against what the
    ledger expected (fix.stock.van.recon), with the parts fitted from that van
    on field jobs in the same period beside it. Every count (it read the
    newest 300)."""
    cons = {}
    for line in scoped(
        env, "fix.field.order.part", [("state", "=", "consumed")], "consumed_at", date_from, date_to
    ):
        van = line.van_location_id or line.field_order_id.van_location_id
        key = van.id if van else 0
        row = cons.setdefault(key, {"qty": 0.0, "value": 0.0})
        row["qty"] += line.quantity or 0.0
        row["value"] += line.subtotal or 0.0
    rows = []
    for rec in scoped(
        env,
        "fix.stock.van.recon",
        [],
        "recon_date",
        date_from,
        date_to,
        order="recon_date desc, id desc",
    ):
        used = cons.get(rec.location_id.id, {"qty": 0.0, "value": 0.0})
        rows.append(
            {
                "recon": rec.name,
                "date": str(rec.recon_date or ""),
                "technician": rec.technician_id.name if rec.technician_id else "Unassigned",
                "expected": round(rec.expected_qty or 0.0, 2),
                "counted": round(rec.counted_qty or 0.0, 2),
                "variance": round(rec.variance or 0.0, 2),
                "consumed_qty": round(used["qty"], 2),
                "consumed_value": round(used["value"], 2),
                "state": dict(rec._fields["state"].selection).get(rec.state, rec.state),
            }
        )
    if not rows:
        return {
            "title": "Van Stock Variance - no van count recorded",
            "cols": ["recon", "date", "technician", "expected", "counted", "variance"],
            "labels": {
                "recon": "Count",
                "date": "Date",
                "technician": "Technician",
                "expected": "Expected",
                "counted": "Counted",
                "variance": "Variance",
            },
            "rows": [],
            "notes": [
                "No van stock count has been taken in the period. Parts used alone are not a "
                "variance, so none is shown until a count is taken.",
                period_note(date_from, date_to, "count date"),
            ],
            "empty": "No van stock count recorded.",
        }
    total_var = round(sum(r["variance"] for r in rows), 2)
    return {
        "title": "Van Stock Variance - %d count(s), net variance %s" % (len(rows), total_var),
        "cols": [
            "recon",
            "date",
            "technician",
            "expected",
            "counted",
            "variance",
            "consumed_qty",
            "consumed_value",
            "state",
        ],
        "labels": {
            "recon": "Count",
            "date": "Date",
            "technician": "Technician",
            "expected": "Expected (pcs)",
            "counted": "Counted (pcs)",
            "variance": "Variance (pcs)",
            "consumed_qty": "Consumed Qty",
            "consumed_value": "Consumed Value (BDT)",
            "state": "State",
        },
        "rows": rows,
        "totals": {"recon": "Net", "variance": total_var},
        "notes": [
            "Variance is the counted quantity less the expected quantity on each van count. "
            "Parts used are the parts fitted on field jobs from the same van (the field "
            "order's own part lines) in the period; they show use, not loss.",
            period_note(date_from, date_to, "count date"),
        ],
        "empty": "No van stock count recorded.",
    }


def _crews_report(env, date_from=None, date_to=None, **params):
    """Crews & Multi-Tech Jobs: service orders that carry work orders for more
    than one technician (the only crew evidence the data model holds), over
    the work orders opened in the period."""
    work_orders = scoped(
        env, "fix.work.order", [("technician_id", "!=", False)], "create_date", date_from, date_to
    )
    grouped = {}
    for wo in work_orders:
        order = wo.order_id
        if not order:
            continue
        entry = grouped.setdefault(
            order.id,
            {
                "service_order": order.name,
                "customer": order.customer_id.name if order.customer_id else "-",
                "work_orders": 0,
                "technicians": {},
            },
        )
        entry["work_orders"] += 1
        entry["technicians"][wo.technician_id.id] = wo.technician_id.name
    rows = []
    for _oid, e in grouped.items():
        if len(e["technicians"]) < 2:
            continue
        rows.append(
            {
                "service_order": e["service_order"],
                "customer": e["customer"],
                "technicians": len(e["technicians"]),
                "crew": ", ".join(sorted(e["technicians"].values())),
                "work_orders": e["work_orders"],
            }
        )
    rows.sort(key=lambda r: -r["technicians"])
    return {
        "title": "Crews & Multi-Tech Jobs - %d service order(s) with 2+ technicians" % len(rows),
        "cols": ["service_order", "customer", "technicians", "crew", "work_orders"],
        "labels": {
            "service_order": "Service Order",
            "customer": "Customer",
            "technicians": "Technicians",
            "crew": "Crew",
            "work_orders": "Work Orders",
        },
        "rows": rows,
        "notes": [
            "A crew is measured, not declared: a service order counts as a multi-tech "
            "job when it carries work orders for two or more distinct technicians. "
            "Single-technician orders are not listed.",
            period_note(date_from, date_to, "work-order date"),
        ],
        "empty": "No service order currently carries more than one technician.",
    }


def _day_queue_report(env, **_params):
    """Day / Job Queue Preview — today's (Dhaka) field orders by technician, in
    scheduled order (the P02 app's day view, server-side). A snapshot of today."""
    today = dhaka_today()
    orders = scoped(
        env,
        "fix.field.order",
        [],
        "scheduled_start",
        today,
        today,
        order="technician_id, scheduled_start, id",
    )
    tz = pytz.timezone(LOCAL_TZ)
    rows = [
        {
            "scheduled": pytz.utc.localize(o.scheduled_start).astimezone(tz).strftime("%H:%M"),
            "technician": o.technician_id.name or "Unassigned",
            "field_order": o.name,
            "service_order": o.order_id.name if o.order_id else "—",
            "zone": o.zone_id.name or "—",
            "priority": o.priority,
            "state": o.state,
        }
        for o in orders
    ]
    return {
        "title": "Day / Job Queue — %s" % today,
        "cols": [
            "scheduled",
            "technician",
            "field_order",
            "service_order",
            "zone",
            "priority",
            "state",
        ],
        "labels": {
            "scheduled": "Time",
            "technician": "Technician",
            "field_order": "Field Order",
            "service_order": "Service Order",
            "zone": "Zone",
            "priority": "Priority",
            "state": "State",
        },
        "rows": rows,
        "notes": [
            "Today's scheduled field orders in time order — the same queue the P02 "
            "technician app renders offline."
        ],
        "empty": "No field jobs scheduled today.",
    }


def _cash_recon_report(env, date_from=None, date_to=None, **_params):
    """Daily Cash Reconciliation — per TECHNICIAN (FR-FSM-056, BRU-FSM-07):
    each technician's reconciled days of the period and, for every technician
    who still holds field cash now, what is outstanding and whether it is past
    the hand-in deadline (D20).

    A02 independent audit M02-N9: the reconciled days were filtered on the
    record's creation, not on the day reconciled (recon_date)."""
    rows = []
    for r in scoped(
        env,
        "fix.field.cash.recon",
        [],
        "recon_date",
        date_from,
        date_to,
        order="recon_date desc, id desc",
    ):
        rows.append(
            {
                "date": str(r.recon_date or ""),
                "technician": r.employee_id.name or "",
                "state": r.state,
                "collected": round(r.cash_collected or 0.0, 2),
                "handed_over": round(r.cash_handed_over or 0.0, 2),
                "outstanding": round(r.cash_outstanding or 0.0, 2),
                "counted": round(r.counted_amount or 0.0, 2),
                "variance": round(r.variance or 0.0, 2),
                "overdue": "",
                "confirmed_by": r.confirmed_by_id.name or "",
            }
        )
    FieldOrder = _field(env)
    held = scoped(
        env,
        "fix.field.order",
        [
            ("onsite_payment_method", "=", "cash"),
            ("onsite_collection_amount", ">", 0),
            ("cash_handed_over_at", "=", False),
            ("state", "in", ("completed", "cancelled")),
        ],
    )
    cutoff = FieldOrder._fix_cash_handin_cutoff()
    by_tech = {}
    for fo in held:
        entry = by_tech.setdefault(fo.technician_id, {"amount": 0.0, "overdue": 0.0})
        entry["amount"] += fo.onsite_collection_amount
        if fo.onsite_collected_at and fo.onsite_collected_at < cutoff:
            entry["overdue"] += fo.onsite_collection_amount
    for tech, v in sorted(by_tech.items(), key=lambda kv: -kv[1]["amount"]):
        rows.append(
            {
                "date": "now",
                "technician": tech.name or "",
                "state": "held",
                "collected": None,
                "handed_over": None,
                "outstanding": round(v["amount"], 2),
                "counted": None,
                "variance": None,
                "overdue": round(v["overdue"], 2) or "",
                "confirmed_by": "",
            }
        )
    return {
        "title": "Daily Cash Reconciliation",
        "cols": [
            "date",
            "technician",
            "state",
            "collected",
            "handed_over",
            "outstanding",
            "counted",
            "variance",
            "overdue",
            "confirmed_by",
        ],
        "labels": {
            "date": "Day",
            "technician": "Technician",
            "state": "Status",
            "collected": "Cash Collected",
            "handed_over": "Handed To A Branch",
            "outstanding": "Still Held",
            "counted": "Counted",
            "variance": "Variance",
            "overdue": "Past Hand-In Deadline",
            "confirmed_by": "Confirmed By",
        },
        "rows": rows,
        "notes": [
            "Each technician's reconciled days of the period, then what every technician "
            "still holds now. Cash not handed to a branch cashier by the end of the next "
            "business day blocks new dispatch (D20); a confirmed shortage is recovered like a "
            "rider COD shortage.",
            period_note(date_from, date_to, "day reconciled"),
        ],
        "empty": "No field cash recorded.",
    }


def _safety_events_report(env, kind="lone_worker", date_from=None, date_to=None, **_params):
    """Field Safety: lone-worker sessions opened in the period (M59
    fix.hse.loneworker) by state, or panic alerts sent in the period (the
    technician app's panic_sos commands in the offline journal); and the
    technicians in the field now. A02 independent audit X-N2: all-time before."""
    in_field = scoped_count(env, "fix.field.order", [("state", "in", _ACTIVE_FIELD_STATES)])
    rows = []
    if kind == "lone_worker":
        title = "Lone-Worker Check-Ins"
        if "fix.hse.loneworker" in env:
            Session = env["fix.hse.loneworker"].sudo()
            labels = dict(Session._fields["state"].selection)
            counts = {}
            for session in scoped(
                env, "fix.hse.loneworker", [], "checkin_time", date_from, date_to
            ):
                counts[session.state] = counts.get(session.state, 0) + 1
            for state, label in labels.items():
                rows.append({"event": "Sessions: %s" % label, "count": counts.get(state, 0)})
        note = (
            "Lone-worker sessions are opened on the Lone-Worker Check-In screen (M59). A "
            "session past its expected end escalates to the emergency contact and HSE."
        )
    else:
        title = "Panic Alerts"
        rows.append(
            {
                "event": "Panic alerts received",
                "count": scoped_count(
                    env,
                    "fix.offline.idempotency.ledger",
                    [("operation", "=", "panic_sos")],
                    "client_created_at",
                    date_from,
                    date_to,
                ),
            }
        )
        note = (
            "A panic alert is sent from the technician app. It escalates the technician's "
            "open lone-worker session and gives every dispatcher and HSE Officer a to-do."
        )
    rows.append({"event": "Technicians in the field now", "count": in_field})
    return {
        "title": title,
        "cols": ["event", "count"],
        "labels": {"event": "Event", "count": "Count"},
        "rows": rows,
        "notes": [note, period_note(date_from, date_to)],
        "empty": "No safety events recorded.",
    }


def _ftfr_by_skill_report(env, date_from=None, date_to=None, **params):
    """First-Time Fix Rate by Skill, from real completions only: a field job
    completed on its first visit (no failed visit on it) whose service order
    did not come back as a rework. Grouped by the technician's job title;
    skills with no completed job in the period are not listed."""
    done = scoped(
        env,
        "fix.field.order",
        [("state", "=", "completed"), ("technician_id", "!=", False)],
        "completed_at",
        date_from,
        date_to,
    )
    reworked = set()
    if done:
        Order = env["fix.service.order"].sudo()
        if "rework_of_id" in Order._fields:
            reworked = set(
                Order.search([("rework_of_id", "in", done.order_id.ids)]).rework_of_id.ids
            )
    by_skill = {}
    for fo in done:
        tech = fo.technician_id
        skill = tech.job_title or tech.job_id.name or "(no job title)"
        row = by_skill.setdefault(skill, {"techs": set(), "jobs": 0, "first": 0})
        row["techs"].add(tech.id)
        row["jobs"] += 1
        if not fo.visit_exception_ids and fo.order_id.id not in reworked:
            row["first"] += 1
    rows = []
    for skill, v in by_skill.items():
        pct = round(100.0 * v["first"] / v["jobs"], 1)
        rows.append(
            {
                "skill": skill,
                "tech_count": len(v["techs"]),
                "total_jobs": v["jobs"],
                "first_time_fixes": v["first"],
                "ftfr_pct": pct,
                "sla_target": "85.0%",
                "status": "Compliant" if pct >= 85.0 else "Action Required",
            }
        )
    rows.sort(key=lambda r: -r["ftfr_pct"])
    return {
        "title": "First-Time Fix Rate by Skill",
        "cols": [
            "skill",
            "tech_count",
            "total_jobs",
            "first_time_fixes",
            "ftfr_pct",
            "sla_target",
            "status",
        ],
        "labels": {
            "skill": "Skill (Job Title)",
            "tech_count": "Technicians",
            "total_jobs": "Completed Field Jobs",
            "first_time_fixes": "First-Time Fixes",
            "ftfr_pct": "FTFR %",
            "sla_target": "SLA Benchmark",
            "status": "SLA Status",
        },
        "rows": rows,
        "notes": [
            "A first-time fix is a completed field job with no failed visit whose service "
            "order did not come back as a rework. Only completed jobs count.",
            period_note(date_from, date_to, "completion date"),
        ],
        "empty": "No completed field job in the period.",
    }


REPORTS = {
    "crews": _crews_report,
    # registry report -> function (v2 forensic audit: all six registry reports
    # plus the four original surfaces are served from measured reads)
    "dispatch_by_zone": _dispatch_performance_report,  # Dispatch Performance by Zone
    "dispatch_performance": _dispatch_performance_report,
    "travel_time": _travel_time_report,  # Travel-Time Analysis
    "jobs_per_technician": _jobs_per_technician_report,  # Jobs per Technician
    "field_exceptions": _field_exceptions_report,  # Field Exception Summary
    "van_stock": _van_stock_report,  # Van Stock Variance
    "field_payments": _field_pay_report,  # On-Site Payment Reconciliation
    # supporting surfaces / secondary screens
    "technician_utilization": _utilization_report,
    "ftfr_by_skill": _ftfr_by_skill_report,
    "geofence_delays": _geofence_delay_report,
    "zone_workload": _zone_workload_report,
    "day_queue": _day_queue_report,
    "cash_recon": _cash_recon_report,
    "lone_worker": lambda env, **kw: _safety_events_report(env, kind="lone_worker", **kw),
    "panic_alerts": lambda env, **kw: _safety_events_report(env, kind="panic", **kw),
}


class P03M02Controller(http.Controller):
    """Bespoke M02 dispatch endpoints: the suggestion engine behind the
    dispatch modal and the module KPI row."""

    @http.route("/p03/field/kpis", type="jsonrpc", auth="user", readonly=True)
    def field_kpis(self, **kw):
        _require_internal(request.env)
        try:
            # the viewer's employee: the dispatch board offers a job's next
            # step (accept, travel, arrive, work, complete) only to the
            # technician it is dispatched to - the server refuses anyone else
            shown = read_scope.module_kpis(request.env, "M02", kpis)
            return {**shown, "me_employee_id": request.env.user.employee_id.id} if shown else {}
        except Exception:
            _logger.exception("p03 field_kpis failed")
            return {"error": "KPI computation failed"}

    @http.route("/p03/field/suggest", type="jsonrpc", auth="user", readonly=True)
    def field_suggest(self, field_order_id=None, **kw):
        """Ranked technician suggestions for one field order (the explainable
        scoring engine — fix.field.order.action_suggest_technicians)."""
        _require_internal(request.env)
        fo = request.env["fix.field.order"].browse(int(field_order_id or 0)).exists()
        if not fo:
            return {"error": "Field order not found"}
        return {"suggestions": fo.sudo().action_suggest_technicians()}
