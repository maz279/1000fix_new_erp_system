# A02 · M05 Remote Support & MSP — models the generic workspace screens may
# read, the workflow methods they may call, the module KPI payload
# (/p03/msp/kpis) and the built-in reports (/p03/model/report). Same
# contract as a02/m01..m04.
#
# Iteration 2 (2026-10-26): the compliance engines landed in
# cd_msp_contract (runbooks + executions, patch policies + updates, SLA
# credits, on-call rota, maintenance windows, problem & change records),
# so every surface, KPI and report below is LIVE — only backup/restore
# test logging stays an honest absence (it belongs to the M06/M48 seam).
#
# A02 audit P0 (2026-11-03): the remote-session consent code, maintenance
# window approval, patch-policy approval and the post-implementation review
# are whitelisted here with their screen buttons; window "open" is gone (a
# window's state follows its approval and time range).
#
# A02 audit B1 (2026-11-04): the CAB change approval, the SLA credit approval
# and the patch install exception are routed through the M63 engine. Their
# surfaces offer Request / Recall Approval; the decision is taken in the
# approver's inbox, so the record's own approve method is no longer listed.
import logging
from datetime import timedelta

import pytz
from odoo import fields, http
from odoo.exceptions import AccessError
from odoo.http import request

from .. import p03_read_scope as read_scope
from ..p03_service_order_api import _require_internal
from ._scope import (
    DHAKA,
    dhaka_today,
    period_bounds,
    period_note,
    scope_domain,
    scoped,
    scoped_count,
)

_logger = logging.getLogger(__name__)


def _dhaka_today():
    return dhaka_today()


# A02 independent audit M05-N4: the M05 packs read through sudo() (the whole
# register, fenced to the caller's companies), and the M29 gate returns None
# for a user with no narrowed M05 row, so ANY internal user could view,
# download and email the MSP billing reconciliation (client fees) and the SLA
# credit register. A pack - and so its download and email, which run it - is
# open to the M05 roles (and the CFO / CCO / COO DOFA tier for the
# commercial figures) only.
MSP_REPORT_GROUPS = (
    "cd_msp_contract.group_msp_engineer",
    "cd_msp_contract.group_msp_cab_member",
    "cd_msp_contract.group_msp_change_manager",
    "cd_msp_contract.group_msp_credit_approver",
    "cd_entity_config.group_dofa_tier_4",
)


def pack_refusal(env):
    """None when the caller may run (view, download, email) the M05 packs,
    else the refusal text. Used by the packs and by the export / email gate
    in p03_generic_api."""
    if env.su:
        return None
    for xmlid in MSP_REPORT_GROUPS:
        if env.ref(xmlid, raise_if_not_found=False) and env.user.has_group(xmlid):
            return None
    return (
        "The Managed Services (M05) reports carry client contracts, fees and SLA credits: "
        "they are open to the MSP roles (engineer, CAB member, change manager, SLA credit "
        "approver) and the DOFA tier 4 only."
    )


def _require_msp_role(env):
    refusal = pack_refusal(env)
    if refusal:
        raise AccessError(refusal)


def _gated(fn):
    """An M05 pack that refuses a caller without an M05 role."""

    def pack(env, **params):
        _require_msp_role(env)
        return fn(env, **params)

    pack.__name__ = fn.__name__
    pack.__doc__ = fn.__doc__
    pack.__wrapped__ = fn
    return pack


# A02 independent audit X-N2 / M05-N5: every pack is a HISTORY pack (it
# honours date_from / date_to on the business date named here) unless listed
# in SNAPSHOT_REPORTS. tests/test_a02_report_scope.py enforces both tables.
HISTORY_REPORTS = {
    "sla_by_client": ("fix.msp.service.report", "period_label"),
    "remote_resolution": ("fix.msp.alert", "create_date"),
    "patch_compliance": ("fix.msp.patch.update", "create_date"),
    "alert_conversion": ("fix.msp.alert", "create_date"),
    "sla_credit_register": ("fix.msp.sla.credit", "period_label"),
    "backup_log": ("fix.msp.backup.job", "run_at"),
    "security_posture": ("fix.msp.patch.update", "create_date"),
}
SNAPSHOT_REPORTS = {
    "msp_billing_reconciliation": "the contract terms against the live subscriptions now",
    "estate_health": "the monitored estate's health now",
    "cloud_cost": "the active cloud subscriptions now",
    "licence_compliance": "the active subscriptions' seats now",
}
NO_RECORD_REPORTS = set()


SURFACES = {
    "fix.msp.contract": {
        "order": "id desc",
        "limit": 100,
        "actions": {
            "action_generate_monthly_report",
            "action_compute_sla_credits",
            # A02 ERP audit M05-F3: the only way the SLA / commercial terms change
            "action_amend_terms",
            # BRU-RMS-11 offboarding
            "action_start_offboarding",
            "action_record_access_revoked",
            "action_record_data_returned",  # FR-RMS-048
            "action_complete_offboarding",
        },
    },
    # capture audit pass 2 (2026-11-18): sub-module 10, the onboarding
    # project (FR-RMS-047) and its checklist; go-live binds the SLA clocks
    "fix.msp.onboarding": {
        "order": "id desc",
        "limit": 100,
        "actions": {"action_go_live"},
    },
    "fix.msp.onboarding.step": {
        "order": "onboarding_id desc, sequence",
        "limit": 400,
        "actions": {"action_mark_done"},
    },
    # M05 capture audit (2026-11-13): an engineer's health reading of an
    # asset runs the same alerting the collector does, and the alert rules
    # it is measured against are kept here.
    "fix.monitored.asset": {
        "order": "id desc",
        "limit": 200,
        "actions": {"action_record_reading", "action_record_agent_removal"},
    },
    "fix.msp.alert.rule": {
        "order": "id desc",
        "limit": 200,
        "actions": set(),
    },
    "fix.msp.alert": {
        "order": "id desc",
        "limit": 200,
        "actions": {
            "action_acknowledge",
            "action_to_ticket",
            "action_resolve",
            "action_escalate",
            # A02 ERP pass 2: reasoned reclassification while new (M05-S02),
            # waiting-on-client pauses (M05-S18), a field visit (M05-S16)
            "action_reclassify",
            "action_pause",
            "action_resume",
            "action_escalate_to_field",
        },
    },
    # A02 ERP pass 2 (M05-S13 / S18): the terms history and the SLA pauses,
    # read-only (written by Amend Terms and Pause / Resume)
    "fix.msp.terms.amendment": {
        "order": "effective_date desc, id desc",
        "limit": 200,
        "actions": set(),
    },
    "fix.msp.alert.pause": {"order": "started_at desc", "limit": 200, "actions": set()},
    "fix.remote.session": {
        "order": "id desc",
        "limit": 200,
        "actions": {
            "action_request_consent",
            "action_verify_consent",
            "action_start",
            "action_end",
            "action_open_recording",  # BRU-RMS-12: shown and logged
        },
    },
    "fix.msp.service.report": {
        "order": "id desc",
        "limit": 100,
        # A02 ERP pass 2 (M05-S15): the printable bilingual client report
        "actions": {"action_generate_bilingual_report", "action_print_service_report"},
    },
    "fix.msp.runbook": {
        "order": "id desc",
        "limit": 100,
        # Log Execution names its asset; an execution with evidence and an
        # outcome is logged on the Runbook Execution form (fix.msp.runbook.run)
        "actions": {"action_execute"},
    },
    # the execution log (spec T-08): logged complete with its outcome, so
    # nothing is left "running" to finish
    "fix.msp.runbook.run": {
        "order": "id desc",
        "limit": 200,
        "actions": set(),
    },
    # FR-RMS-039: backup job outcomes and restore tests per asset
    "fix.msp.backup.job": {
        "order": "run_at desc",
        "limit": 200,
        "actions": set(),
    },
    "fix.msp.patch.policy": {
        "order": "id desc",
        "limit": 100,
        # owner decision 4: approved from the M63 inbox
        "actions": {"action_request_approval", "action_recall_approval"},
    },
    "fix.msp.patch.update": {
        "order": "id desc",
        "limit": 200,
        "actions": {
            "action_approve",
            "action_install",
            "action_defer",
            "action_fail",
            "action_record_test",
            "action_request_window_exception",
            "action_request_test_exception",
            "action_recall_approval",
            # A02 ERP pass 2 (M05-S10): an out-of-window install needs it
            "action_record_client_approval",
        },
    },
    "fix.msp.sla.credit": {
        "order": "id desc",
        "limit": 100,
        "actions": {"action_request_approval", "action_recall_approval", "action_apply"},
    },
    "fix.msp.oncall.shift": {
        "order": "start_at desc",
        "limit": 100,
        "actions": {"action_activate", "action_close"},
    },
    "fix.msp.maintenance.window": {
        "order": "start_at desc",
        "limit": 100,
        # owner decision 4: approved from the M63 inbox
        "actions": {"action_request_approval", "action_recall_approval", "action_close"},
    },
    # M05 spec features built by the audit (2026-11-13)
    "fix.msp.client.contact": {
        "order": "msp_contract_id, escalation_order",
        "limit": 200,
        "actions": set(),
    },
    "fix.msp.major.incident": {
        "order": "id desc",
        "limit": 100,
        "actions": {"action_notify_contacts", "action_resolve", "action_record_review"},
    },
    "fix.msp.service.review": {
        "order": "meeting_date desc",
        "limit": 100,
        "actions": {"action_close"},
    },
    "fix.msp.review.action": {"order": "due_date", "limit": 200, "actions": set()},
    "fix.msp.roadmap.item": {
        "order": "id desc",
        "limit": 200,
        "actions": {
            "action_accept",
            "action_decline",
            "action_deliver",
            "action_create_opportunity",
        },
    },
    "fix.msp.cloud.subscription": {"order": "renewal_date", "limit": 200, "actions": set()},
    "fix.msp.dr.plan": {"order": "id desc", "limit": 100, "actions": set()},
    "fix.msp.dr.test": {"order": "test_date desc", "limit": 200, "actions": set()},
    "fix.msp.change.record": {
        "order": "id desc",
        "limit": 200,
        "actions": {
            "action_request_approval",
            "action_recall_approval",
            "action_reject",
            "action_implement",
            "action_record_review",
            "action_close",
        },
    },
}


def _company(env, model="fix.msp.alert"):
    return scope_domain(env, model)


def _period_note(date_from=None, date_to=None, basis="date raised"):
    return period_note(date_from, date_to, basis)


# The desk: what clients reported and every alert that became a ticket
# (the MSP Tickets screen shows exactly this set).
DESK = ["|", ("state", "in", ("ticketed", "resolved")), ("source", "!=", "monitoring")]


def _resolution_counts(env, extra=None):
    """Remote resolution, measured: of the alerts resolved, how many were
    closed without raising a service order (fixed remotely). The old figure
    divided resolved by "ticketed or resolved", which counted alerts resolved
    without a ticket as tickets and so measured nothing."""
    Alert = env["fix.msp.alert"].sudo()
    base = scope_domain(env, "fix.msp.alert") + list(extra or [])
    raised = Alert.search_count(base)
    resolved = Alert.search_count([*base, ("state", "=", "resolved")])
    remote = Alert.search_count([*base, ("state", "=", "resolved"), ("order_id", "=", False)])
    return {
        "raised": raised,
        "resolved": resolved,
        "remote": remote,
        "via_order": resolved - remote,
        "open": raised - resolved,
        "rate": round(100.0 * remote / resolved, 1) if resolved else None,
    }


def kpis(env):
    """The M05 module-tile KPI row (registry-canonical metrics), measured
    from the live models with the same definitions as the reports."""
    Alert = env["fix.msp.alert"].sudo()
    Credit = env["fix.msp.sla.credit"].sudo()
    Patch = env["fix.msp.patch.update"].sudo()
    domain = _company(env)
    today = _dhaka_today()
    month_start, _end = period_bounds(today.replace(day=1), today)

    # open desk items: client reports and tickets not yet resolved
    open_tickets = Alert.search_count(domain + DESK + [("state", "!=", "resolved")])

    # SLA credits MTD (A02 ERP pass 2, M05-S12): the credits APPROVED this
    # Dhaka month, at the amount approved. It filtered the credit's own period
    # label for the current month, but a month's credit is drafted only after
    # that month closes, so the tile always read 0. The last closed month's
    # credits (whatever their state) are a second figure.
    credits = scoped(
        env,
        "fix.msp.sla.credit",
        [("state", "in", ("approved", "applied"))],
        "approved_at",
        today.replace(day=1),
        today,
    )
    last_label = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    last_month = Credit.search(
        [*scope_domain(env, "fix.msp.sla.credit"), ("period_label", "=", last_label)]
    )
    patch_domain = scope_domain(env, "fix.msp.patch.update")
    tracked = Patch.search_count(patch_domain)
    installed = Patch.search_count([*patch_domain, ("state", "=", "installed")])
    return {
        "monitored_assets": scoped_count(env, "fix.monitored.asset"),
        "remote_resolution": _resolution_counts(env)["rate"],
        "open_msp_tickets": open_tickets,
        "sla_credits_mtd": round(sum(credits.mapped("approved_amount")), 2),
        "sla_credits_last_month": round(sum(last_month.mapped("credit_amount")), 2),
        "patch_compliance": round(100.0 * installed / tracked, 1) if tracked else None,
        "oncall_escalations": Alert.search_count(
            [*domain, ("escalated", "=", True), ("create_date", ">=", month_start)]
        ),
    }


# ---------------------------------------------------------------- reports


def _sla_by_client_report(env, date_from=None, date_to=None, **params):
    """Per MSP contract: the average attainment of its monthly reports for the
    service months of the period. A report with no attainment figure (flagged
    by the credit run) is left out of the average: it was read as 0% and
    dragged the client down. A02 independent audit M05-N5: the pack ignored
    the period (every month the contract ever had)."""
    reports = scoped(env, "fix.msp.service.report", [], "period_label", date_from, date_to)
    # a report with no figure stores NULL (read back as 0.0): ask the database
    measured_all = reports.search([("id", "in", reports.ids), ("sla_attainment", "!=", False)])
    rows = []
    for msp in scoped(env, "fix.msp.contract", order="name"):
        mine = reports.filtered(lambda r, m=msp: r.msp_contract_id == m)
        measured = measured_all.filtered(lambda r, m=msp: r.msp_contract_id == m)
        unmeasured = len(mine) - len(measured)
        if not mine:
            continue
        avg = sum(measured.mapped("sla_attainment")) / len(measured) if measured else None
        rows.append(
            {
                "client": msp.contract_id.customer_id.name or "—",
                "contract": msp.name,
                "periods": len(measured),
                "unmeasured": unmeasured,
                "avg_attainment_pct": round(avg * 100.0, 1) if avg is not None else None,
                "target_pct": round(msp.sla_target_pct, 1),
                "assets": len(msp.asset_ids),
            }
        )
    return {
        "title": "MSP SLA Attainment by Client",
        "cols": [
            "client",
            "contract",
            "periods",
            "unmeasured",
            "avg_attainment_pct",
            "target_pct",
            "assets",
        ],
        "labels": {
            "client": "Client",
            "contract": "MSP Contract",
            "periods": "Months Measured",
            "unmeasured": "Months Without a Figure",
            "avg_attainment_pct": "Avg SLA %",
            "target_pct": "Target %",
            "assets": "Assets",
        },
        "rows": rows,
        "notes": [
            "Attainment = alerts resolved within the contract's resolution target / alerts "
            "judged, per monthly report; target from the contract. A month whose report has "
            "no figure is counted separately, not as 0%.",
            _period_note(date_from, date_to, "service month"),
        ],
    }


def _remote_resolution_report(env, date_from=None, date_to=None, **params):
    c = _resolution_counts(
        env, scope_domain(env, "fix.msp.alert", [], "create_date", date_from, date_to)
    )
    rows = [
        {"measure": "Alerts and tickets raised", "value": c["raised"]},
        {"measure": "Resolved", "value": c["resolved"]},
        {"measure": "Resolved remotely (no service order)", "value": c["remote"]},
        {"measure": "Resolved through a service order", "value": c["via_order"]},
        {"measure": "Still open", "value": c["open"]},
        {"measure": "Remote resolution rate %", "value": c["rate"]},
    ]
    return {
        "title": "Remote Resolution Rate",
        "cols": ["measure", "value"],
        "labels": {"measure": "Measure", "value": "Count"},
        "rows": rows,
        "notes": [
            "Remote resolution rate = resolved without a service order / resolved.",
            _period_note(date_from, date_to),
        ],
    }


def _alert_conversion_report(env, date_from=None, date_to=None, **params):
    Alert = env["fix.msp.alert"].sudo().with_context(lang="en_US")
    base = scope_domain(env, "fix.msp.alert", [], "create_date", date_from, date_to)
    labels = dict(Alert._fields["state"].selection)
    sources = dict(Alert._fields["source"].selection)
    rows = []
    for key, source_label in sources.items():
        scoped = [*base, ("source", "=", key)]
        total = Alert.search_count(scoped)
        if not total:
            continue
        counts = {s: Alert.search_count([*scoped, ("state", "=", s)]) for s in labels}
        with_order = Alert.search_count([*scoped, ("order_id", "!=", False)])
        rows.append(
            {
                "source": source_label,
                "raised": total,
                **{s: counts[s] for s in labels},
                "converted_pct": round(100.0 * with_order / total, 1),
            }
        )
    cols = ["source", "raised", *labels, "converted_pct"]
    return {
        "title": "Alert-to-Ticket Conversion",
        "cols": cols,
        "labels": {
            "source": "Reported Through",
            "raised": "Raised",
            **labels,
            "converted_pct": "Became a Service Order %",
        },
        "rows": rows,
        "notes": [
            "Each alert or client report counts once, in its current state.",
            _period_note(date_from, date_to),
        ],
    }


def _estate_health_report(env, **params):
    """Health scoring, measured: per contract the asset mix plus the average
    health score (100 healthy / 50 degraded / 0 offline, minus 5 per open
    alert)."""
    assets = scoped(env, "fix.monitored.asset")
    if not assets:
        return {
            "title": "Estate Health Scoring",
            "cols": ["note"],
            "labels": {"note": ""},
            "rows": [{"note": "No monitored assets yet — score the estate after onboarding."}],
            "notes": ["Health score = 100/50/0 by state, minus 5 per open alert."],
        }
    by_contract = {}
    for a in assets:
        by_contract.setdefault(a.msp_contract_id.name or "—", []).append(a)
    rows = []
    for contract, group in sorted(by_contract.items()):
        scores = [a.health_score for a in group]
        rows.append(
            {
                "contract": contract,
                "assets": len(group),
                "healthy": sum(1 for a in group if a.health == "healthy"),
                "degraded": sum(1 for a in group if a.health == "degraded"),
                "offline": sum(1 for a in group if a.health == "offline"),
                "avg_score": round(sum(scores) / len(scores), 1),
            }
        )
    return {
        "title": "Estate Health Scoring",
        "cols": ["contract", "assets", "healthy", "degraded", "offline", "avg_score"],
        "labels": {
            "contract": "Contract",
            "assets": "Assets",
            "healthy": "Healthy",
            "degraded": "Degraded",
            "offline": "Offline",
            "avg_score": "Avg Score",
        },
        "rows": rows,
        "notes": ["Health score = 100/50/0 by state, minus 5 per open alert."],
    }


def _patch_compliance_report(env, date_from=None, date_to=None, **params):
    """Patch compliance per contract over the updates detected in the period
    (A02 independent audit M05-N5: every update ever tracked)."""
    updates = scoped(env, "fix.msp.patch.update", [], "create_date", date_from, date_to)
    if not updates:
        return {
            "title": "Patch Compliance Report",
            "cols": ["note"],
            "labels": {"note": ""},
            "rows": [
                {"note": "No patch updates tracked yet — the register fills as patches land."}
            ],
            "notes": [
                "Compliance = installed / tracked updates, live.",
                _period_note(date_from, date_to, "date detected"),
            ],
        }
    by_contract = {}
    for u in updates:
        by_contract.setdefault(u.msp_contract_id.name or "—", []).append(u)
    rows = []
    for contract, group in sorted(by_contract.items()):
        installed = sum(1 for u in group if u.state == "installed")
        rows.append(
            {
                "contract": contract,
                "tracked": len(group),
                "installed": installed,
                "missing": sum(1 for u in group if u.state in ("missing", "approved")),
                "failed": sum(1 for u in group if u.state == "failed"),
                "compliance_pct": round(100.0 * installed / len(group), 1),
            }
        )
    return {
        "title": "Patch Compliance Report",
        "cols": ["contract", "tracked", "installed", "missing", "failed", "compliance_pct"],
        "labels": {
            "contract": "Contract",
            "tracked": "Tracked",
            "installed": "Installed",
            "missing": "Missing",
            "failed": "Failed",
            "compliance_pct": "Compliance %",
        },
        "rows": rows,
        "notes": [
            "Compliance = installed / tracked updates detected in the period, live.",
            _period_note(date_from, date_to, "date detected"),
        ],
    }


def _sla_credit_register_report(env, date_from=None, date_to=None, **params):
    """Credits whose service month falls in the period (the period label is
    the month the credit is FOR, not the day it was computed)."""
    Credit = env["fix.msp.sla.credit"].sudo().with_context(lang="en_US")
    credits = scoped(
        env,
        "fix.msp.sla.credit",
        [],
        "period_label",
        date_from,
        date_to,
        order="period_label desc, id desc",
    ).with_context(lang="en_US")
    states = dict(Credit._fields["state"].selection)
    if not credits:
        return {
            "title": "SLA Credit Register",
            "cols": ["note"],
            "labels": {"note": ""},
            "rows": [
                {
                    "note": "No SLA credits in this period — Compute SLA Credits on a contract "
                    "drafts one for a month whose report missed its target."
                }
            ],
            "notes": [
                "Credits: draft → approved → applied to billing.",
                _period_note(date_from, date_to),
            ],
        }
    rows = [
        {
            "contract": c.msp_contract_id.name,
            "period": c.period_label,
            "attainment_pct": c.attainment_pct,
            "target_pct": c.target_pct,
            "amount": c.credit_amount,
            "manual": "Manual" if c.is_manual else "Computed",
            "state": states.get(c.state, c.state),
        }
        for c in credits
    ]
    return {
        "title": "SLA Credit Register",
        "cols": ["contract", "period", "attainment_pct", "target_pct", "amount", "manual", "state"],
        "labels": {
            "contract": "Contract",
            "period": "Service Month",
            "attainment_pct": "Attained %",
            "target_pct": "Target %",
            "amount": "Credit (BDT)",
            "manual": "Basis",
            "state": "State",
        },
        "rows": rows,
        "notes": [
            "Credits: draft → approved → applied to billing.",
            _period_note(date_from, date_to),
        ],
    }


def _backup_log_report(env, date_from=None, date_to=None, **params):
    """FR-RMS-039: the backup jobs and restore tests recorded per asset, with
    the run of failures each asset is on."""
    Job = env["fix.msp.backup.job"].sudo().with_context(lang="en_US")
    jobs = scoped(
        env, "fix.msp.backup.job", [], "run_at", date_from, date_to, order="run_at desc, id desc"
    )
    outcomes = dict(Job._fields["outcome"].selection)
    if not jobs:
        return {
            "title": "Backup & Restore Test Log",
            "cols": ["note"],
            "labels": {"note": ""},
            "rows": [
                {
                    "note": "No backup job recorded in this period — record each job with "
                    "+ Record a Backup Job on Backup Jobs."
                }
            ],
            "notes": [
                "A failed job raises an alert on its asset.",
                _period_note(date_from, date_to),
            ],
        }
    rows = [
        {
            "run_at": _dhaka_stamp(j.run_at),
            "contract": j.msp_contract_id.name,
            "asset": j.asset_id.hostname or j.asset_id.agent_id,
            "plan": j.plan_ref,
            "outcome": outcomes.get(j.outcome, j.outcome),
            "restore_tested": "Yes" if j.restore_tested else "No",
            "consecutive_failures": j.consecutive_failures,
        }
        for j in jobs
    ]
    return {
        "title": "Backup & Restore Test Log",
        "cols": [
            "run_at",
            "contract",
            "asset",
            "plan",
            "outcome",
            "restore_tested",
            "consecutive_failures",
        ],
        "labels": {
            "run_at": "Run At",
            "contract": "Contract",
            "asset": "Asset",
            "plan": "Backup Plan",
            "outcome": "Outcome",
            "restore_tested": "Restore Tested",
            "consecutive_failures": "Failures in a Row",
        },
        "rows": rows,
        "notes": [
            "A failed or partial job raises an alert on its asset; a restore test proves "
            "the backup can be read back.",
            _period_note(date_from, date_to),
        ],
    }


def _cloud_cost_report(env, **params):
    """FR-RMS-041: what each client spends on cloud subscriptions and what
    paying only for the seats in use would save."""
    Sub = env["fix.msp.cloud.subscription"].sudo().with_context(lang="en_US")
    subs = scoped(
        env, "fix.msp.cloud.subscription", [("state", "=", "active")], order="msp_contract_id, name"
    )
    providers = dict(Sub._fields["provider"].selection)
    rows = []
    for sub in subs:
        unused = max((sub.seats or 0) - (sub.seats_used or 0), 0)
        saving = round(unused * (sub.unit_cost or 0.0), 2)
        rows.append(
            {
                "contract": sub.msp_contract_id.name,
                "provider": providers.get(sub.provider, sub.provider),
                "plan": sub.name,
                "seats": sub.seats,
                "used": sub.seats_used,
                "monthly_cost": round(sub.monthly_cost, 2),
                "saving": saving,
                "advice": (
                    "Release %d unused seat(s)" % unused
                    if unused
                    else ("Renews within 30 days: review" if sub.renewal_due else "Right-sized")
                ),
            }
        )
    if not rows:
        rows = [{"advice": "No active cloud subscription is tracked yet."}]
    return {
        "title": "Cloud Cost & Optimisation",
        "cols": [
            "contract",
            "provider",
            "plan",
            "seats",
            "used",
            "monthly_cost",
            "saving",
            "advice",
        ],
        "labels": {
            "contract": "Contract",
            "provider": "Provider",
            "plan": "Plan",
            "seats": "Seats",
            "used": "In Use",
            "monthly_cost": "Monthly Cost (BDT)",
            "saving": "Possible Saving / Month (BDT)",
            "advice": "Recommendation",
        },
        "rows": rows,
        "notes": [
            "Saving = unused seats x cost per seat. Seats in use are as recorded on the subscription."
        ],
    }


def _licence_compliance_report(env, **params):
    """FR-RMS-052: seats in use against seats bought. More in use than
    bought is a licence breach; the subscriptions are the ones tracked under
    each contract."""
    subs = scoped(
        env, "fix.msp.cloud.subscription", [("state", "=", "active")], order="msp_contract_id, name"
    )
    rows = []
    for sub in subs:
        gap = (sub.seats_used or 0) - (sub.seats or 0)
        rows.append(
            {
                "contract": sub.msp_contract_id.name,
                "plan": sub.name,
                "seats": sub.seats,
                "used": sub.seats_used,
                "status": (
                    "Non-compliant: %d licence(s) short" % gap
                    if gap > 0
                    else "Compliant (%d spare)" % -gap
                ),
            }
        )
    if not rows:
        rows = [{"status": "No active subscription is tracked yet."}]
    return {
        "title": "Licence Compliance",
        "cols": ["contract", "plan", "seats", "used", "status"],
        "labels": {
            "contract": "Contract",
            "plan": "Subscription",
            "seats": "Licences Bought",
            "used": "In Use",
            "status": "Compliance",
        },
        "rows": rows,
        "notes": [
            "Covers the subscriptions tracked under each MSP contract; software installed "
            "on the client's own devices is not inventoried."
        ],
    }


def _security_posture_report(env, date_from=None, date_to=None, **params):
    """FR-RMS-044: each client's security posture as one periodic
    deliverable for the period: patching (updates detected in the period),
    monitoring coverage gaps raised in it, backup plans failing in it, and DR
    tests overdue at its end. A02 independent audit M05-N5: the pack ignored
    the period."""
    patches = scoped(env, "fix.msp.patch.update", [], "create_date", date_from, date_to)
    gaps_raised = scoped(
        env,
        "fix.msp.alert",
        [("coverage_gap", "=", True), ("state", "!=", "resolved")],
        "create_date",
        date_from,
        date_to,
    )
    jobs = scoped(env, "fix.msp.backup.job", [], "run_at", date_from, date_to, order="run_at desc")
    as_of = fields.Date.to_date(str(date_to)[:10]) if date_to else _dhaka_today()
    Plan = env["fix.msp.dr.plan"].sudo()
    plan_domain = scope_domain(env, "fix.msp.dr.plan")
    rows = []
    for msp in scoped(env, "fix.msp.contract", order="name"):
        mine = patches.filtered(lambda u, m=msp: u.msp_contract_id == m)
        tracked = len(mine)
        installed = len(mine.filtered(lambda u: u.state == "installed"))
        critical_open = len(
            mine.filtered(lambda u: u.severity in ("critical", "high") and u.state != "installed")
        )
        gaps = len(gaps_raised.filtered(lambda a, m=msp: a.msp_contract_id == m))
        failing = len(
            {
                (j.asset_id.id, j.plan_ref)
                for j in jobs
                if j.msp_contract_id == msp and j.consecutive_failures
            }
        )
        overdue = Plan.search_count(
            [*plan_domain, ("msp_contract_id", "=", msp.id), ("next_test_due", "<", as_of)]
        )
        rows.append(
            {
                "contract": msp.name,
                "assets": msp.enrolled_count,
                "patch_pct": round(100.0 * installed / tracked, 1) if tracked else None,
                "critical_open": critical_open,
                "coverage_gaps": gaps,
                "failing_backups": failing,
                "dr_overdue": overdue,
            }
        )
    if not rows:
        rows = [{"contract": "No MSP contract yet."}]
    return {
        "title": "Security Posture",
        "cols": [
            "contract",
            "assets",
            "patch_pct",
            "critical_open",
            "coverage_gaps",
            "failing_backups",
            "dr_overdue",
        ],
        "labels": {
            "contract": "Contract",
            "assets": "Monitored Assets",
            "patch_pct": "Patch Compliance %",
            "critical_open": "Critical / High Patches Open",
            "coverage_gaps": "Open Coverage Gaps",
            "failing_backups": "Backup Plans Failing",
            "dr_overdue": "DR Tests Overdue",
        },
        "rows": rows,
        "notes": [
            "A backup plan is failing while its latest jobs have failed since its last success. "
            "Patches, coverage gaps and backup runs are those of the period; DR tests are "
            "overdue at its end.",
            _period_note(date_from, date_to, "date detected / raised / run"),
        ],
    }


def _msp_billing_reconciliation_report(env, **params):
    """A02 ERP pass 2 (M05-S06, owner decision D8): the M05 contract's terms
    are the price master; per MSP contract, its monthly fee against what its
    M39 subscription bills a month. A difference, no subscription, more than
    one, or an amendment not billed automatically is flagged."""
    Sub = env.get("fix.subscription")
    Amendment = env["fix.msp.terms.amendment"].sudo()
    months = {"monthly": 1, "quarterly": 3, "annual": 12}
    rows = []
    for msp in scoped(env, "fix.msp.contract", order="name").with_context(lang="en_US"):
        subs = (
            Sub.sudo().search(
                [
                    ("contract_id", "=", msp.contract_id.id),
                    ("state", "not in", ("cancelled", "churned")),
                ]
            )
            if Sub is not None
            else []
        )
        fee = round((msp.per_device_monthly or 0.0) * (msp.device_count or 0), 2)
        billed = round(
            sum((s.recurring_amount or 0.0) / months.get(s.billing_cycle, 1) for s in subs), 2
        )
        open_rows = Amendment.search_count(
            [
                ("msp_contract_id", "=", msp.id),
                ("billing_state", "in", ("pending", "requested", "flagged")),
            ]
        )
        flags = []
        if len(subs) != 1:
            flags.append("%d live subscriptions" % len(subs))
        if abs(fee - billed) > 0.005:
            flags.append("difference")
        if open_rows:
            flags.append("%d amendment(s) not billed" % open_rows)
        if msp.lifecycle == "offboarded" and subs:
            flags.append("offboarded but still billed")
        rows.append(
            {
                "contract": msp.name,
                "client": msp.contract_id.customer_id.name or "-",
                "lifecycle": dict(msp._fields["lifecycle"].selection).get(msp.lifecycle, ""),
                "devices": msp.device_count,
                "msp_fee": fee,
                "subscriptions": len(subs),
                "m39_monthly": billed,
                "difference": round(billed - fee, 2),
                "flag": "; ".join(flags) or "OK",
            }
        )
    return {
        "title": "MSP Fee vs M39 Billing Reconciliation",
        "cols": [
            "contract",
            "client",
            "lifecycle",
            "devices",
            "msp_fee",
            "subscriptions",
            "m39_monthly",
            "difference",
            "flag",
        ],
        "labels": {
            "contract": "MSP Contract",
            "client": "Client",
            "lifecycle": "Lifecycle",
            "devices": "Covered Devices",
            "msp_fee": "MSP Monthly Fee (terms)",
            "subscriptions": "Live Subscriptions",
            "m39_monthly": "M39 Bills a Month",
            "difference": "Difference",
            "flag": "Flag",
        },
        "rows": rows,
        "notes": [
            "The MSP contract's terms are the price master (covered devices x per-device "
            "price); the subscription's recurring amount is converted to a month by its "
            "billing cycle. Every commercial amendment is sent to M39 as a price change."
        ],
    }


def _dhaka_stamp(stamp):
    if not stamp:
        return ""
    return pytz.utc.localize(stamp).astimezone(DHAKA).strftime("%Y-%m-%d %H:%M")


# A02 independent audit M05-N4: every M05 pack is role-gated (_gated)
REPORTS = {
    name: _gated(fn)
    for name, fn in {
        "msp_billing_reconciliation": _msp_billing_reconciliation_report,
        "sla_by_client": _sla_by_client_report,
        "remote_resolution": _remote_resolution_report,
        "estate_health": _estate_health_report,
        "patch_compliance": _patch_compliance_report,
        "alert_conversion": _alert_conversion_report,
        "sla_credit_register": _sla_credit_register_report,
        "backup_log": _backup_log_report,
        "cloud_cost": _cloud_cost_report,
        "licence_compliance": _licence_compliance_report,
        "security_posture": _security_posture_report,
    }.items()
}


class P03M05Controller(http.Controller):
    @http.route("/p03/msp/kpis", type="jsonrpc", auth="user", readonly=True)
    def msp_kpis(self, **kw):
        _require_internal(request.env)
        try:
            return read_scope.module_kpis(request.env, "M05", kpis)
        except Exception:
            _logger.exception("p03 msp_kpis failed")
            return {"error": "KPI computation failed"}
