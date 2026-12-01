# A02 · M01 Service Requests & Orders — models the generic workspace screens
# may read, the workflow methods they may call (/p03/model/records,
# /p03/model/action), the module KPI payload (/p03/service/kpis) and the
# built-in reports (/p03/model/report). Each SURFACES entry:
# model -> {"order", "limit", "actions"}. Reads also need the caller's own
# read access on the model; actions run in a savepoint with the caller's
# context (SoD/permissions apply).
#
# The bespoke order surfaces (list scopes, board, intake console) are served
# by p03_service_order_api.py (/p03/orders/list with scope=, /p03/stats).
import datetime
import logging

import pytz
from odoo import fields, http
from odoo.exceptions import AccessError
from odoo.http import request

from ..p03_read_scope import works_module
from ..p03_service_order_api import _require_internal, _user_error
from ._scope import (
    DHAKA,
    dhaka_day,
    dhaka_today,
    period_bounds,
    period_note,
    scope_domain,
    scoped,
)

_logger = logging.getLogger(__name__)

SURFACES = {
    "fix.service.order": {
        "order": "create_date desc, id desc",
        "limit": 200,
        "actions": {
            "action_intake",
            "action_start_diagnostic",
            "action_request_estimate",
            "action_send_estimate",
            "action_await_approval",
            "action_approve",
            # owner decision 4: free work on an unverified entitlement is
            # approved from the commercial approver's M63 inbox
            "action_request_approval",
            "action_recall_approval",
            "action_start_repair",
            "action_submit_qc",
            "action_ready",
            "action_deliver",
            "action_mark_settled",
            "action_close",
            "action_cancel",
            "action_resume_order",
            "action_issue_repair_warranty",
            # A02 workflow audit P0 (M01-1/10/12/15, FR-SRM-080): the workflow
            # actions that replaced direct writes of guarded fields
            "action_verify_settlement",
            "action_send_delivery_otp",
            "action_verify_delivery_otp",
            # M04 build (BRU-FRD-05, cd_front_desk): a third-party collector's ID
            "action_verify_collector_id",
            # A02 pass 2 (M04-06, cd_front_desk): the customer's own rating page
            "action_request_counter_rating",
            # ERP readiness (cx D4, cd_loyalty): the customer's points settle
            # the order's issued bill at the M04 collection counter
            "action_redeem_loyalty_points",
            # A02 audit B1: goodwill and zero-charge rework are REQUESTED here
            # and decided from the approver's M63 inbox (the approve methods
            # refuse a direct press, so they are not offered).
            "action_request_goodwill",
            "action_request_rework_approval",
            # A02 audit M01-P2 / B3: comeback within the repair warranty, and
            # the supervisor's deferred hold
            "action_reopen_comeback",
            "action_defer_order",
            "action_change_category",
            "action_override_priority",
            "action_fail_qc",
            "action_mark_unrepairable",
            # A02 ERP audit M01-F8: the customer's unlock code, with consent
            "action_record_passcode",
            # M02 bridge (defined in cd_field_service's extension): hand an
            # on-site order to the dispatch pipeline
            "action_create_field_order",
            # M31 bridge (defined in cd_workshop's extension): hand a bench
            # job order to the workshop pipeline
            "action_create_workshop_job",
            # M03 bridge (defined in cd_consignment's extension): hand a
            # pick&drop order to logistics
            "action_create_consignment",
            # FR-SRM-029: finance's retry of a declined repair's fee invoice
            # (cd_billing_engine; finance managers only)
            "action_invoice_diagnostic_fee",
            # A02 pass 2: supervisor corrections of what is fixed after intake
            # (M01-02/07/15), the refused-repair invoice (D6, cd_billing_engine)
            # and the cashier's confirmation of a rider's COD remittance (D1)
            "action_correct_customer_device",
            "action_correct_lci",
            "action_transfer_branch",
            "action_bill_refused_repair",
            "action_confirm_cod_remitted",
        },
    },
    "fix.estimate": {
        "order": "id desc",
        "limit": 200,
        "actions": {
            # commercial document standard (17 Nov 2026): estimate -> proforma,
            # and its A4 / 80 mm receipt print
            "action_create_proforma",
            "action_fix_print",
            "action_fix_print_receipt",
            "action_send",
            "action_approve",
            # A02 audit B1: the BRU-SRM-08 manager key is requested here and
            # given from the branch manager's M63 inbox.
            "action_request_manager_key",
            "action_dofa_approve",
            # R7: a seller may also route the discount through the M63 inbox.
            "action_request_approval",
            "action_recall_approval",
            "action_reject",
            "action_revise",
            # A02 audit M01-9: the customer's approval is a verified code or
            # a recorded signed estimate, never typed text
            "action_send_customer_otp",
            "action_verify_customer_otp",
            "action_record_signed_approval",
            # A04 audit M36-2 (eq_08): the M36 quotation lifecycle on the
            # estimate; quotation_state is no longer writable.
            "action_quote",
            "action_negotiate",
            "action_accept",
            "action_decline",
        },
    },
    "fix.qc.checklist": {
        "order": "id desc",
        "limit": 200,
        "actions": {"action_complete"},
    },
    "fix.token.queue": {
        "order": "id desc",
        "limit": 100,
        "actions": {
            "action_call",
            "action_serving",
            "action_complete",
            "action_evaluate_wait_sla",
            # M04 queue extensions (defined in cd_front_desk's ext file)
            "action_no_show",
            "action_cancel",
            # A02 ERP audit M04-F12: call the next waiting token by priority lane
            "action_call_next",
        },
    },
    "fix.walkin.intake": {
        "order": "id desc",
        "limit": 100,
        "actions": {
            "action_complete_handover",
            # M04 custody-parking step (cd_front_desk ext)
            "action_submit_for_handover",
        },
    },
    "fix.sla.policy": {
        "order": "code",
        "limit": 200,
        "actions": set(),
    },
    "fix.diagnostic.node": {
        "order": "id",
        "limit": 300,
        "actions": set(),
    },
    "fix.fault.code": {
        "order": "category, code",
        "limit": 200,
        "actions": set(),
    },
    "fix.warranty": {
        "order": "id desc",
        "limit": 200,
        # verified_by/verified_at shipped readonly with nothing to set them,
        # and 'pending' had no exit (A04 audit, 2026-11-01).
        # A02 audit B1: verification is requested here and decided from the
        # Warranty Officer's M63 inbox.
        "actions": {"action_request_approval", "action_recall_approval", "action_void"},
        # A07 operability M17-8: read as the caller; the row follows its device.
        "rules": True,
        # A07 operability M17: proof is a card or receipt, not any document.
        "pickers": {
            "proof_document_id": [
                ("document_type", "in", ["warranty_card", "invoice", "asset_document"]),
                "|",
                ("res_model", "=", False),
                ("res_model", "in", ["fix.warranty", "fix.device"]),
            ],
        },
    },
    "fix.device.history": {
        "order": "id desc",
        "limit": 200,
        "actions": set(),
        "rules": True,
    },
    # --- added by the A03 gap-closure build -------------------
    # Each of these is bound by a workspace screen below; an
    # unservable surface is what test_a03_registry_coverage exists
    # to catch, and a surface no screen opens is dead weight it
    # also catches.
    "fix.sla.item": {
        "order": "policy_id, sequence, id",
        "limit": 300,
        "actions": set(),
    },
    "fix.sla.kpi.instance": {
        "order": "started_at desc, id desc",
        "limit": 300,
        "actions": {"cancel", "pause", "resume", "succeed"},
    },
    # M01 capture audit (2026-11-17): the escalation matrix (FR-SRM-049).
    # Rules are kept by Service Supervisors (ACL); the raised escalations are
    # written by the SLA cron and move only by Acknowledge.
    "fix.escalation.rule": {
        "order": "policy_id, threshold_pct, sequence, id",
        "limit": 300,
        "actions": set(),
    },
    "fix.escalation.event": {
        "order": "fired_at desc, id desc",
        "limit": 300,
        "actions": {"action_acknowledge"},
    },
}

# open orders = the AS-06 states where the job is still live work
_OPEN_STATES = [
    "draft",
    "intake",
    "diagnostic",
    "estimate_pending",
    "estimate_sent",
    "awaiting_approval",
    "approved",
    "in_repair",
    "qc_pending",
    "qc_failed",
]
# A02 ERP audit M01-F15: resolved = reached Ready (the resolution promise is
# "intake to ready"); Ready, delivered and closed orders are resolved.
_RESOLVED_STATES = ["ready", "delivered", "closed"]
_WIP_STATES = [
    "intake",
    "diagnostic",
    "estimate_pending",
    "estimate_sent",
    "awaiting_approval",
    "approved",
    "in_repair",
    "qc_pending",
    "qc_failed",
]


def _orders(env):
    return env["fix.service.order"].sudo().with_context(lang="en_US")


# A02 pass 2 (M01-16): the rework rate and the TAT measure the last 30 days
_KPI_WINDOW_DAYS = 30

# A02 independent audit X-N2: every pack below is a HISTORY pack (it honours
# date_from / date_to on the business date named here) unless it is listed in
# SNAPSHOT_REPORTS as a picture of "now". tests/test_a02_report_scope.py fails
# when a history pack ignores the period or a pack is in neither table.
HISTORY_REPORTS = {
    "domain_events": ("fix.event.outbox", "create_date"),
    "channel_intake": ("fix.service.order", "create_date"),
    "sla_compliance": ("fix.service.order", "sla_resolution_at"),
    "estimate_funnel": ("fix.estimate", "create_date"),
    "rework_analysis": ("fix.service.order", "create_date"),
    "tat_distribution": ("fix.service.order", "sla_resolution_at"),
    "type_matrix": ("fix.service.order", "create_date"),
    "cost_margin": ("fix.service.order", "delivered_at"),
    "fault_pattern": ("fix.service.order", "create_date"),
}
SNAPSHOT_REPORTS = {
    "wip_ageing": "orders in work now",
    "uncollected_register": "devices ready and not collected now",
    "approval_thresholds": "the approval limits in force (configuration, no records)",
}
# packs that read no business records (no company scope to apply)
NO_RECORD_REPORTS = {"approval_thresholds"}


def _sla_at_risk(env, company_domain):
    """Open orders whose resolution clock is past its WARNING point (the
    policy's warn_at, 80% of the target by default) and still running: at
    risk before it breaches. A02 pass 2 (M01-16): 'at risk' counted orders
    already PAST the deadline - those are breached, not at risk."""
    Instance = env.get("fix.sla.kpi.instance")
    if Instance is None or "warn_at" not in Instance._fields:
        return 0
    order_ids = _orders(env).search([*company_domain, ("state", "in", _OPEN_STATES)]).ids
    if not order_ids:
        return 0
    now = fields.Datetime.now()
    rows = Instance.sudo()._read_group(
        [
            ("res_model", "=", "fix.service.order"),
            ("res_id", "in", order_ids),
            ("kpi_code", "=", "resolution"),
            ("state", "=", "in_progress"),
            ("warn_at", "!=", False),
            ("warn_at", "<=", now),
        ],
        ["res_id"],
        ["__count"],
    )
    return len(rows)


def _kpi_window():
    """(date_from, date_to) of the KPI window: the last 30 Dhaka days."""
    today = dhaka_today()
    return today - datetime.timedelta(days=_KPI_WINDOW_DAYS - 1), today


def kpis(env):
    """The M01 module-tile KPI row — same measures the Role Center computes
    (single source: the real fix.service.order/estimate tables).

    A02 pass 2 (M01-16 / X5-17): every measure reads the whole population
    (counts and grouped reads, no limit= cap); the rework rate is reworks
    among the period's DELIVERIES; conversion is per ORDER; at-risk reads the
    SLA clock's warning point. A02 independent audit X-N2: the window is the
    last 30 Bangladesh business days through the shared A02 scope."""
    Order = _orders(env)
    company_domain = scope_domain(env, "fix.service.order")
    since, until = _kpi_window()

    open_orders = Order.search_count([*company_domain, ("state", "in", _OPEN_STATES)])
    at_risk = _sla_at_risk(env, company_domain)

    # TAT: orders resolved (Ready) within 24h of intake (IT target), over the
    # window. A02 ERP audit M01-F15: measured intake -> Ready.
    resolved_domain = scope_domain(
        env,
        "fix.service.order",
        [("state", "in", _RESOLVED_STATES), ("intake_completed_at", "!=", False)],
        "sla_resolution_at",
        since,
        until,
    )
    tat_total = 0
    tat_24 = 0
    for row in Order.search_read(resolved_domain, ["intake_completed_at", "sla_resolution_at"]):
        tat_total += 1
        if (row["sla_resolution_at"] - row["intake_completed_at"]).total_seconds() <= 24 * 3600:
            tat_24 += 1

    # Estimate conversion per order: orders whose estimate the customer
    # decided, and of them the orders with an approved one
    Estimate = env["fix.estimate"].sudo()
    est_domain = scope_domain(env, "fix.estimate", [("order_id", "!=", False)])
    decided_orders = {
        order.id
        for (order,) in Estimate._read_group(
            [*est_domain, ("state", "in", ("approved", "superseded", "rejected", "expired"))],
            ["order_id"],
        )
    }
    approved_orders = {
        order.id
        for (order,) in Estimate._read_group(
            [*est_domain, ("state", "in", ("approved", "superseded"))], ["order_id"]
        )
    }
    decided = len(decided_orders)
    approved = len(approved_orders & decided_orders)

    delivered_domain = scope_domain(
        env,
        "fix.service.order",
        [("state", "in", ("delivered", "closed"))],
        "delivered_at",
        since,
        until,
    )
    deliveries = Order.search_count(delivered_domain)
    rework_delivered = Order.search_count([*delivered_domain, ("is_rework", "=", True)])
    delivered_not_closed = Order.search_count([*company_domain, ("state", "=", "delivered")])

    # intake speed: average intake duration in minutes from walk-in intake records
    avg_minutes = None
    if "fix.walkin.intake" in env:
        rows = (
            env["fix.walkin.intake"]
            .sudo()
            ._read_group(
                scope_domain(env, "fix.walkin.intake", [("intake_duration_seconds", ">", 0)]),
                [],
                ["intake_duration_seconds:sum", "__count"],
            )
        )
        total, count = rows[0] if rows else (0, 0)
        if count:
            avg_minutes = round(total / (count * 60.0), 1)

    return {
        "open_orders": open_orders,
        "sla_at_risk": at_risk,
        "tat_under_24h": round(100.0 * tat_24 / tat_total, 1) if tat_total else None,
        "estimate_conversion": round(100.0 * approved / decided, 1) if decided else None,
        "intake_minutes": avg_minutes,
        "rework_rate": round(100.0 * rework_delivered / deliveries, 1) if deliveries else None,
        "delivered_not_closed": delivered_not_closed,
    }


# ---------------------------------------------------------------- reports


def _fmt_day(value):
    return str(value)[:10] if value else ""


def _period(domain, field, date_from=None, date_to=None):
    """``field`` (a datetime) within the Dhaka days date_from..date_to,
    appended to ``domain`` (the A02 ERP review helper, kept for its callers;
    the packs use the shared A02 scope)."""
    start, end = period_bounds(date_from, date_to)
    if start:
        domain.append((field, ">=", start))
    if end:
        domain.append((field, "<", end))
    return domain


def channel_intake_report(env, date_from=None, date_to=None, channel=None, group_by=None, **params):
    """Daily Intake by Channel: real orders grouped by service_type and day.

    Professional-report filters (UX-001): channel scope + day/week/month
    granularity, declared in the payload so the workspace renders them —
    exports carry the same filter values (the export is the screen).

    A02 independent audit X-N1: the period ended at ``date_to + " 23:59:59"``
    in UTC and the days were UTC days, so an order taken at 02:30 Dhaka was
    counted on two report days. The bounds and the day buckets are Dhaka days."""
    # D10 (M01 audit 2026-11-06): rows, filter options and exports show the
    # selection LABELS — and the pill value rides back as a label, so map it
    # to the key before it reaches the domain.
    service_labels = dict(_orders(env)._fields["service_type"].selection)
    label_to_key = {label: key for key, label in service_labels.items()}
    extra = [("service_type", "!=", False)]
    if channel and channel != "All":
        extra.append(("service_type", "=", label_to_key.get(channel, channel)))
    domain = scope_domain(env, "fix.service.order", extra, "create_date", date_from, date_to)

    granularity = group_by if group_by in ("day", "week", "month") else "day"
    rows = []
    grouped = (
        _orders(env)
        .with_context(tz=DHAKA.zone)
        ._read_group(domain, ["service_type", "create_date:%s" % granularity], ["__count"])
    )
    for service_type, bucket, count in grouped:
        rows.append(
            {
                "day": bucket if isinstance(bucket, str) else _fmt_day(bucket),
                "service_type": service_labels.get(service_type, service_type),
                "orders": count,
            }
        )
    rows.sort(key=lambda r: (r["day"], r["service_type"]))
    channels = sorted({r["service_type"] for r in rows})
    return {
        "title": "Daily Intake by Channel",
        "cols": ["day", "service_type", "orders"],
        "labels": {
            "day": {"day": "Day", "week": "Week", "month": "Month"}[granularity],
            "service_type": "Channel",
            "orders": "Orders",
        },
        "rows": rows,
        "totals": {"service_type": "Total", "orders": sum(r["orders"] for r in rows)},
        "filters": [
            {"key": "channel", "label": "Channel", "options": ["All", *channels]},
            {"key": "group_by", "label": "Group by", "options": ["day", "week", "month"]},
        ],
        "notes": [
            "Service orders received in the period, counted by intake channel and by %s "
            "(Bangladesh time)." % granularity,
            period_note(date_from, date_to, "intake date"),
        ],
    }


def wip_ageing_report(env, **params):
    """WIP Ageing by Branch: open WIP orders bucketed by HOURS since intake.

    A02 pass 2 (M01-16): the age is the elapsed time since intake (the same
    in any zone). A snapshot of now: the period does not apply."""
    now = fields.Datetime.now()
    buckets = {"under_24h": 0, "24_48h": 0, "over_48h": 0}
    by_branch = {}
    for order in scoped(env, "fix.service.order", [("state", "in", _WIP_STATES)]):
        started = order.intake_completed_at or order.create_date or now
        hours = (now - started).total_seconds() / 3600.0
        key = "under_24h" if hours < 24 else ("24_48h" if hours < 48 else "over_48h")
        buckets[key] += 1
        name = order.branch_id.name or "—"
        by_branch.setdefault(name, {"under_24h": 0, "24_48h": 0, "over_48h": 0})[key] += 1
    rows = [
        {
            "branch": branch,
            "under_24h": counts["under_24h"],
            "24_48h": counts["24_48h"],
            "over_48h": counts["over_48h"],
            "total": sum(counts.values()),
        }
        for branch, counts in sorted(by_branch.items())
    ]
    return {
        "title": "WIP Ageing by Branch",
        "cols": ["branch", "under_24h", "24_48h", "over_48h", "total"],
        "labels": {
            "branch": "Branch",
            "under_24h": "< 24h",
            "24_48h": "24–48h",
            "over_48h": "> 48h",
            "total": "Total WIP",
        },
        "rows": rows,
        "notes": [
            "Orders still in work (from intake up to a failed quality check), grouped by the "
            "hours since the device was taken in. A picture of now: the period does not apply."
        ],
    }


def sla_compliance_report(env, date_from=None, date_to=None, **params):
    """SLA Compliance: orders resolved (Ready) before their deadline, first
    responses (diagnosis or assignment) before theirs; open orders already
    past the deadline. Measured off the real SLA clock fields.

    A02 ERP audit M01-F15: resolution is read at Ready. A02 independent audit
    M01-N11: the resolved and responded sets were capped at 1,000 orders each;
    every order of the period counts now."""
    Order = _orders(env)
    company_domain = scope_domain(env, "fix.service.order")
    closed = scoped(
        env,
        "fix.service.order",
        [("state", "in", _RESOLVED_STATES), ("sla_resolution_at", "!=", False)],
        "sla_resolution_at",
        date_from,
        date_to,
    )
    met = late = 0
    for order in closed:
        if order.sla_resolution_deadline and order.sla_resolution_at:
            if order.sla_resolution_at <= order.sla_resolution_deadline:
                met += 1
            else:
                late += 1
    responded = scoped(
        env,
        "fix.service.order",
        [("sla_response_at", "!=", False), ("sla_response_deadline", "!=", False)],
        "sla_response_at",
        date_from,
        date_to,
    )
    resp_met = sum(1 for o in responded if o.sla_response_at <= o.sla_response_deadline)
    resp_late = len(responded) - resp_met
    open_late = Order.search_count(
        [
            *company_domain,
            ("state", "in", _OPEN_STATES),
            ("sla_clock_paused", "=", False),
            ("sla_resolution_deadline", "!=", False),
            ("sla_resolution_deadline", "<", fields.Datetime.now()),
        ]
    )
    paused = Order.search_count(
        [*company_domain, ("state", "in", _OPEN_STATES), ("sla_clock_paused", "=", True)]
    )
    decided = met + late
    return {
        "title": "SLA Compliance & Escalations",
        "cols": ["measure", "value"],
        "labels": {"measure": "Measure", "value": "Orders"},
        "rows": [
            {"measure": "Resolved on time", "value": met},
            {"measure": "Resolved late", "value": late},
            {
                "measure": "Compliance %",
                "value": round(100.0 * met / decided, 1) if decided else None,
            },
            {"measure": "Open & past deadline (now)", "value": open_late},
            {"measure": "Clocks paused (holds, now)", "value": paused},
            {"measure": "First response on time", "value": resp_met},
            {"measure": "First response late", "value": resp_late},
        ],
        "notes": [
            "On time means the order was resolved (ready for collection) before its SLA "
            "deadline. The deadline moves later by the time an order spends on hold or "
            "waiting for the customer's decision.",
            "The first response is the start of diagnosis or the technician's assignment, "
            "whichever came first. Open and paused orders are counted as of now.",
            period_note(date_from, date_to, "resolution / first-response time"),
        ],
    }


def _estimate_outcome(versions):
    """One order's estimate outcome from its versions (A02 independent audit
    M01-N11: a superseded version is an APPROVED one a later approval
    replaced, so the order is approved; it used to count as a separate sent
    estimate)."""
    states = set(versions.mapped("state"))
    if states & {"approved", "superseded"}:
        return "approved"
    latest = versions.sorted(lambda e: (e.version, e.id))[-1]
    return latest.state if latest.state in ("rejected", "expired") else "pending"


def estimate_funnel_report(env, date_from=None, date_to=None, **params):
    """Estimate Conversion Funnel, per ORDER: orders whose estimate was sent in
    the period, and what the customer decided.

    A02 independent audit M01-N11: the funnel ignored the period and counted
    every version (an order revised three times was three 'sent' estimates,
    and its superseded versions inflated 'sent' without ever converting)."""
    versions = scoped(
        env,
        "fix.estimate",
        [("state", "!=", "draft"), ("order_id", "!=", False)],
        "create_date",
        date_from,
        date_to,
    )
    by_order = {}
    for est in versions:
        by_order.setdefault(est.order_id.id, env["fix.estimate"].sudo())
        by_order[est.order_id.id] |= est
    outcomes = {"approved": 0, "rejected": 0, "expired": 0, "pending": 0}
    for group in by_order.values():
        outcomes[_estimate_outcome(group)] += 1
    sent = len(by_order)
    decided = outcomes["approved"] + outcomes["rejected"] + outcomes["expired"]
    return {
        "title": "Estimate Conversion Funnel",
        "cols": ["stage", "value"],
        "labels": {"stage": "Stage", "value": "Orders"},
        "rows": [
            {"stage": "Estimate sent to customer", "value": sent},
            {"stage": "Approved", "value": outcomes["approved"]},
            {"stage": "Rejected", "value": outcomes["rejected"]},
            {"stage": "Expired", "value": outcomes["expired"]},
            {"stage": "Awaiting the customer", "value": outcomes["pending"]},
            {
                "stage": "Conversion % (approved / decided)",
                "value": round(100.0 * outcomes["approved"] / decided, 1) if decided else None,
            },
        ],
        "notes": [
            "One row per service order, whatever the number of estimate versions: an order is "
            "approved when any version was approved (a superseded version is an approved one "
            "a later approval replaced), else it takes its latest version's decision.",
            period_note(date_from, date_to, "estimate date"),
        ],
    }


def rework_analysis_report(env, date_from=None, date_to=None, **params):
    """Rework & Repeat-Fault Analysis: rework orders taken in during the
    period, by state, by device model, and attributed to the branch and the
    technician of the ORIGINAL repair (BRU-SRM-06 same-device-within-30-days).

    A02 independent audit M01-N11: the pack had no period and no attribution."""
    Order = _orders(env)
    rework = scoped(
        env, "fix.service.order", [("is_rework", "=", True)], "create_date", date_from, date_to
    )
    by_state, by_model, by_tech, by_branch = {}, {}, {}, {}
    for order in rework:
        by_state[order.state] = by_state.get(order.state, 0) + 1
        model = order.device_id.device_model_id.name or "—"
        by_model[model] = by_model.get(model, 0) + 1
        original = order.rework_of_id
        tech = original.technician_id.name if original else ""
        tech = tech or "Not recorded"
        by_tech[tech] = by_tech.get(tech, 0) + 1
        branch = (original.branch_id.name if original else "") or "Not recorded"
        by_branch[branch] = by_branch.get(branch, 0) + 1
    # D10 (M01 audit 2026-11-06): state rows carry the selection label
    state_labels = dict(Order._fields["state"].selection)

    def ranked(counts, prefix):
        return [
            {"dimension": "%s: %s" % (prefix, key), "orders": count}
            for key, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ]

    rows = (
        [
            {"dimension": "state: %s" % state_labels.get(state, state), "orders": count}
            for state, count in sorted(by_state.items())
        ]
        + ranked(by_model, "model")
        + ranked(by_branch, "original branch")
        + ranked(by_tech, "original technician")
    )
    return {
        "title": "Rework & Repeat-Fault Analysis",
        "cols": ["dimension", "orders"],
        "labels": {"dimension": "Dimension", "orders": "Rework Orders"},
        "rows": rows,
        "totals": {"dimension": "Rework orders in the period", "orders": len(rework)},
        "notes": [
            "A rework is a device returned with the same fault within 30 days of an earlier "
            "repair (business rule BRU-SRM-06). It is attributed to the branch and the "
            "technician of that earlier repair.",
            period_note(date_from, date_to, "date the rework was taken in"),
        ],
    }


def tat_distribution_report(env, date_from=None, date_to=None, **params):
    """Order Cycle-Time (TAT) distribution: hours from intake to resolution
    (Ready) for resolved orders. A02 independent audit M01-N11: capped at
    1,000 orders; every order of the period counts now."""
    closed = scoped(
        env,
        "fix.service.order",
        [("state", "in", _RESOLVED_STATES), ("sla_resolution_at", "!=", False)],
        "sla_resolution_at",
        date_from,
        date_to,
    )
    buckets = {"< 4h": 0, "4–24h": 0, "24–72h": 0, "> 72h": 0}
    for order in closed:
        if not (order.intake_completed_at and order.sla_resolution_at):
            continue
        hours = (order.sla_resolution_at - order.intake_completed_at).total_seconds() / 3600.0
        if hours < 4:
            buckets["< 4h"] += 1
        elif hours <= 24:
            buckets["4–24h"] += 1
        elif hours <= 72:
            buckets["24–72h"] += 1
        else:
            buckets["> 72h"] += 1
    return {
        "title": "Order Cycle-Time (TAT) Distribution",
        "cols": ["bucket", "orders"],
        "labels": {"bucket": "Turnaround", "orders": "Resolved Orders"},
        "rows": [{"bucket": k, "orders": v} for k, v in buckets.items()],
        "notes": [
            "Turnaround time is measured from intake to the moment the device was ready for "
            "collection.",
            period_note(date_from, date_to, "date ready"),
        ],
    }


def uncollected_register_report(env, **params):
    """Uncollected Device Register: repaired devices Ready and not collected,
    oldest first, aged from the moment they became Ready. A snapshot of now.
    A02 independent audit M01-N11: capped at the oldest 300; every one now."""
    now = fields.Datetime.now()
    rows = []
    for order in scoped(
        env, "fix.service.order", [("state", "=", "ready")], order="ready_at asc, id asc"
    ):
        since = order.ready_at or order.write_date
        rows.append(
            {
                "order": order.name,
                "customer": order.customer_id.name or "—",
                "device": order.device_id.name or order.device_serial or "—",
                "state": order.state,
                "ready_since": _fmt_day(since),
                "days_uncollected": (now - since).days if since else None,
            }
        )
    return {
        "title": "Uncollected Device Register",
        "cols": ["order", "customer", "device", "state", "ready_since", "days_uncollected"],
        "labels": {
            "order": "Order",
            "customer": "Customer",
            "device": "Device",
            "state": "State",
            "ready_since": "Ready Since",
            "days_uncollected": "Days Uncollected",
        },
        "rows": rows,
        "notes": [
            "Devices that are repaired and ready, but have not been collected by the customer "
            "(as of now)."
        ],
    }


def type_matrix_report(env, date_from=None, date_to=None, **params):
    """Order Types: real order counts by service_type × order_category over
    the orders taken in during the period."""
    grouped = _orders(env)._read_group(
        scope_domain(env, "fix.service.order", [], "create_date", date_from, date_to),
        ["service_type", "order_category"],
        ["__count"],
    )
    rows = [
        {"service_type": service_type or "—", "order_category": category or "—", "orders": count}
        for service_type, category, count in grouped
    ]
    rows.sort(key=lambda r: -r["orders"])
    return {
        "title": "Order Types — Live Streams",
        "cols": ["service_type", "order_category", "orders"],
        "labels": {
            "service_type": "Channel / Type",
            "order_category": "Category",
            "orders": "Orders",
        },
        "rows": rows,
        "notes": [
            "Every combination of intake channel and order category among the orders taken in.",
            period_note(date_from, date_to, "intake date"),
        ],
    }


def approval_thresholds_report(env, **params):
    """Approval Thresholds: the live BRU-SRM-07/08 values actually enforced by
    fix.estimate. A02 lead gaps M01-N12 (owner decision D26): the M63 rule
    book decides; the parameter and the coded default are only the fallback
    when no rule is in force, and the Source column says which applied."""
    Estimate = env["fix.estimate"]
    customer, customer_source = Estimate._d26_threshold("customer")
    dual, dual_source = Estimate._d26_threshold("dual")
    return {
        "title": "Estimate Approval Thresholds",
        "cols": ["gate", "threshold_bdt", "source"],
        "labels": {"gate": "Approval Gate", "threshold_bdt": "Threshold (BDT)", "source": "Source"},
        "rows": [
            {
                "gate": "BRU-SRM-07 — documented customer approval",
                "threshold_bdt": customer,
                "source": customer_source,
            },
            {
                "gate": "BRU-SRM-08 — + branch manager approval",
                "threshold_bdt": dual,
                "source": dual_source,
            },
        ],
        "notes": [
            "These are the approval limits the system applies to every estimate today. "
            "The M63 rule book (Approval Matrix rows 'Estimate - Customer Approval "
            "Threshold' and 'Estimate - Branch-Manager Approval Threshold') is the single "
            "source (owner decision D26); a DoA Administrator changes a limit with a new "
            "rule version. The parameter or coded default applies only while no rule is in "
            "force."
        ],
    }


# ------------------------------------------------- M01-N10: cost and margin

# fix.stock.consumption.total_cost is readable by the stock cost viewers only
# (cd_inventory COST_GROUP); a report that shows repair costs follows that rule.
COST_VIEWER_GROUP = "cd_wms_structure.group_stock_cost_viewer"
_REVENUE_INVOICE_STATES = ("issued", "paid", "credited", "written_off")


def _require_cost_viewer(env, title):
    if env.su or env.user.has_group(COST_VIEWER_GROUP):
        return
    raise AccessError(
        "%s shows repair costs: it is open to the Stock Cost Viewer role only." % title
    )


def _order_revenue(env, orders):
    """{order id: revenue ex-VAT} from the order's M20 invoices: the taxable
    value of every issued invoice, less the ex-VAT share of its issued credit
    notes."""
    out = {}
    if "fix.ar.invoice" not in env or not orders:
        return out
    invoices = scoped(
        env,
        "fix.ar.invoice",
        [
            ("source_model", "=", "fix.service.order"),
            ("source_id", "in", orders.ids),
            ("state", "in", _REVENUE_INVOICE_STATES),
        ],
    )
    for inv in invoices:
        taxable = inv.taxable_amount or 0.0
        gross = inv.total_payable or 0.0
        credited = inv.credited_amount or 0.0
        if gross and credited:
            taxable -= taxable * min(credited / gross, 1.0)
        out[inv.source_id] = out.get(inv.source_id, 0.0) + taxable
    return out


def _order_costs(env, orders):
    """{order id: {"parts": x, "labour": y}} from the order's own job lines:
    bench work-order parts at their issue cost, workshop jobs (fitted parts,
    labour and consumables at the workshop's rates) and the parts fitted on
    its field orders. Each flow is read once, from its own lines."""
    costs = {o.id: {"parts": 0.0, "labour": 0.0} for o in orders}
    if not orders:
        return costs
    for line in scoped(env, "fix.work.order.part", [("work_order_id.order_id", "in", orders.ids)]):
        order_id = line.work_order_id.order_id.id
        if order_id in costs:
            costs[order_id]["parts"] += (line.quantity or 0.0) * (line.unit_cost or 0.0)
    if "fix.workshop.job" in env:
        jobs = scoped(
            env, "fix.workshop.job", [("order_id", "in", orders.ids), ("state", "!=", "cancelled")]
        )
        for job in jobs:
            entry = costs.get(job.order_id.id)
            if entry is None:
                continue
            labour = job.labour_cost if "labour_cost" in job._fields else job.labour_total
            entry["labour"] += labour or 0.0
            entry["parts"] += max((job.total_repair_cost or 0.0) - (labour or 0.0), 0.0)
    if "fix.field.order.part" in env:
        for line in scoped(
            env,
            "fix.field.order.part",
            [("field_order_id.order_id", "in", orders.ids), ("state", "=", "consumed")],
        ):
            entry = costs.get(line.field_order_id.order_id.id)
            if entry is not None:
                entry["parts"] += (line.quantity or 0.0) * (line.unit_cost or 0.0)
    return costs


def cost_margin_report(env, date_from=None, date_to=None, branch=None, **params):
    """Service Order Cost & Margin (FR-SRM-033/078, A02 independent audit
    M01-N10): per order delivered in the period, the revenue its M20 invoices
    carry (ex-VAT), the parts and labour its jobs consumed, the margin and the
    margin %. Computed from the records; it does not depend on stored roll-up
    fields on the order."""
    _require_cost_viewer(env, "Service Order Cost & Margin")
    extra = [("state", "in", ("delivered", "closed")), ("delivered_at", "!=", False)]
    if branch and branch != "All":
        extra.append(("branch_id.name", "=", branch))
    orders = scoped(
        env,
        "fix.service.order",
        extra,
        "delivered_at",
        date_from,
        date_to,
        order="delivered_at desc, id desc",
    )
    revenue = _order_revenue(env, orders)
    costs = _order_costs(env, orders)
    rows = []
    tot = {"revenue": 0.0, "parts": 0.0, "labour": 0.0}
    for order in orders:
        rev = round(revenue.get(order.id, 0.0), 2)
        parts = round(costs[order.id]["parts"], 2)
        labour = round(costs[order.id]["labour"], 2)
        cost = round(parts + labour, 2)
        tot["revenue"] += rev
        tot["parts"] += parts
        tot["labour"] += labour
        rows.append(
            {
                "order": order.name,
                "branch": order.branch_id.name or "—",
                "delivered": _fmt_day(dhaka_day(order.delivered_at)),
                "revenue": rev,
                "parts_cost": parts,
                "labour_cost": labour,
                "total_cost": cost,
                "margin": round(rev - cost, 2),
                "margin_pct": round(100.0 * (rev - cost) / rev, 1) if rev else None,
            }
        )
    total_cost = tot["parts"] + tot["labour"]
    branches = sorted({r["branch"] for r in rows})
    return {
        "title": "Service Order Cost & Margin",
        "cols": [
            "order",
            "branch",
            "delivered",
            "revenue",
            "parts_cost",
            "labour_cost",
            "total_cost",
            "margin",
            "margin_pct",
        ],
        "labels": {
            "order": "Order",
            "branch": "Branch",
            "delivered": "Delivered",
            "revenue": "Revenue ex-VAT (BDT)",
            "parts_cost": "Parts Cost (BDT)",
            "labour_cost": "Labour Cost (BDT)",
            "total_cost": "Total Cost (BDT)",
            "margin": "Margin (BDT)",
            "margin_pct": "Margin %",
        },
        "rows": rows,
        "totals": {
            "order": "Total",
            "revenue": round(tot["revenue"], 2),
            "parts_cost": round(tot["parts"], 2),
            "labour_cost": round(tot["labour"], 2),
            "total_cost": round(total_cost, 2),
            "margin": round(tot["revenue"] - total_cost, 2),
            "margin_pct": (
                round(100.0 * (tot["revenue"] - total_cost) / tot["revenue"], 1)
                if tot["revenue"]
                else None
            ),
        },
        "filters": [{"key": "branch", "label": "Branch", "options": ["All", *branches]}],
        "notes": [
            "Revenue is the taxable value of the order's issued M20 invoices less the ex-VAT "
            "share of their issued credit notes. Costs are the order's own job lines: bench "
            "parts at their issue cost, workshop jobs (fitted parts, labour on the work clock "
            "and consumables) and parts fitted on its field orders. Field labour has no rate "
            "and is not costed.",
            period_note(date_from, date_to, "delivery date"),
        ],
        "empty": "No order was delivered in the period.",
    }


def _order_fault_codes(order):
    """The fault codes an order was diagnosed with: its multi-fault lines,
    else its work orders' diagnosed codes."""
    codes = {(code or "").strip() for code in order.fault_line_ids.mapped("fault_code")}
    codes.discard("")
    if not codes:
        codes = {(c or "").strip() for c in order.work_order_ids.mapped("diagnosed_fault_code")}
        codes.discard("")
    return codes or {"Not coded"}


def fault_pattern_report(env, date_from=None, date_to=None, **params):
    """Fault Pattern (FR-SRM-078, A02 independent audit M01-N10): which faults
    which brands and models bring in, from the orders taken in during the
    period - orders, reworks among them, and the share of the period's
    orders. An order with several fault codes counts under each."""
    orders = scoped(env, "fix.service.order", [], "create_date", date_from, date_to)
    groups = {}
    for order in orders:
        model = order.device_id.device_model_id
        brand = model.brand_id.name if model and "brand_id" in model._fields else ""
        for code in _order_fault_codes(order):
            key = (brand or "—", model.name or "—", code)
            row = groups.setdefault(key, {"orders": 0, "reworks": 0})
            row["orders"] += 1
            row["reworks"] += 1 if order.is_rework else 0
    total = len(orders)
    rows = [
        {
            "brand": brand,
            "model": model,
            "fault": code,
            "orders": v["orders"],
            "reworks": v["reworks"],
            "share_pct": round(100.0 * v["orders"] / total, 1) if total else None,
        }
        for (brand, model, code), v in sorted(
            groups.items(), key=lambda kv: (-kv[1]["orders"], kv[0])
        )
    ]
    return {
        "title": "Fault Pattern by Brand & Model",
        "cols": ["brand", "model", "fault", "orders", "reworks", "share_pct"],
        "labels": {
            "brand": "Brand",
            "model": "Model",
            "fault": "Fault Code",
            "orders": "Orders",
            "reworks": "Of Which Reworks",
            "share_pct": "Share of Orders %",
        },
        "rows": rows,
        "totals": {"brand": "Orders taken in", "orders": total},
        "notes": [
            "The fault codes are the order's diagnosis lines, else its work orders' diagnosed "
            "codes; an order diagnosed with several faults counts under each, so the shares "
            "can add up to more than 100%.",
            period_note(date_from, date_to, "intake date"),
        ],
        "empty": "No order was taken in during the period.",
    }


# The aggregates cd_service_order publishes under (its publish() call sites).
_M01_EVENT_AGGREGATES = ("fix.service.order", "fix.estimate", "fix.sla.kpi.instance")


def domain_events_report(env, date_from=None, date_to=None, **params):
    """Domain Events Published: what M01 has written to the transactional
    outbox, per event type, in the period. Counts and the latest timestamp
    only - a payload is never read here."""
    Outbox = env["fix.event.outbox"].sudo()
    domain = scope_domain(
        env,
        "fix.event.outbox",
        [("aggregate", "in", list(_M01_EVENT_AGGREGATES))],
        "create_date",
        date_from,
        date_to,
    )
    by_type = {}
    for event_type, aggregate, status, count, last in Outbox._read_group(
        domain, ["event_type", "aggregate", "status"], ["__count", "create_date:max"]
    ):
        row = by_type.setdefault(
            (event_type, aggregate),
            {
                "event_type": event_type,
                "aggregate": aggregate,
                "total": 0,
                "published": 0,
                "pending": 0,
                "failed": 0,
                "last": None,
            },
        )
        row["total"] += count
        if status in ("published", "pending", "failed"):
            row[status] += count
        if last and (row["last"] is None or last > row["last"]):
            row["last"] = last
    rows = [by_type[key] for key in sorted(by_type)]
    for row in rows:
        row["last"] = (
            pytz.utc.localize(row["last"]).astimezone(DHAKA).strftime("%Y-%m-%d %H:%M")
            if row["last"]
            else None
        )
    return {
        "title": "Domain Events Published (Outbox)",
        "cols": ["event_type", "aggregate", "total", "published", "pending", "failed", "last"],
        "labels": {
            "event_type": "Event",
            "aggregate": "Record",
            "total": "Events",
            "published": "Published to the Bus",
            "pending": "Waiting in the Outbox",
            "failed": "Failed",
            "last": "Latest Event (Dhaka)",
        },
        "rows": rows,
        "notes": [
            "Each change to an order, an estimate or an SLA clock is recorded as an event "
            "and then delivered to the systems that subscribe to it.",
            "A growing number of waiting or failed events means delivery has stopped and "
            "should be reported to IT support.",
            period_note(date_from, date_to, "event date"),
        ],
    }


REPORTS = {
    "domain_events": domain_events_report,
    "channel_intake": channel_intake_report,
    "wip_ageing": wip_ageing_report,
    "sla_compliance": sla_compliance_report,
    "estimate_funnel": estimate_funnel_report,
    "rework_analysis": rework_analysis_report,
    "tat_distribution": tat_distribution_report,
    "uncollected_register": uncollected_register_report,
    "type_matrix": type_matrix_report,
    "approval_thresholds": approval_thresholds_report,
    # A02 independent audit M01-N10
    "cost_margin": cost_margin_report,
    "fault_pattern": fault_pattern_report,
}


class P03M01Controller(http.Controller):
    """The M01 module KPI row — served here so the A02 fragment owns its
    whole surface (same shape as /p03/finance/kpis for A08)."""

    @http.route("/p03/service/kpis", type="jsonrpc", auth="user", readonly=True)
    def service_kpis(self, **kw):
        _require_internal(request.env)
        try:
            # keyed by module — the same shape /p03/finance/kpis returns, so
            # the workspace's kpi loader reads res[mid] identically
            # ERP readiness round 2 (N1, owner decision 2): the tiles aggregate
            # the module's registers as superuser; a caller whose role does
            # not work the module sees none of them
            if not works_module(request.env, "M01"):
                return {"M01": {}}
            return {"M01": kpis(request.env)}
        except Exception:
            _logger.exception("p03 service_kpis failed")
            return {"error": _user_error("KPI computation failed")}
