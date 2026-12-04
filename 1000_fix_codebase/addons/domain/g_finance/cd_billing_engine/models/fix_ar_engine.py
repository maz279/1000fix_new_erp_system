# cd_billing_engine — M20 AR engine depth (CD-M20-02, 2026-10-25).
#
# Closes the three structural breaks found by the M20 audit:
#   1. the billable-event queue (FR-ARB-001/002/043/044) — closed service
#      orders were never invoiced because nothing consumed
#      service_order.closed (21 events stranded in the outbox);
#   2. receipts + matching + allocation (FR-ARB-019..028) — payments were
#      completely disconnected from AR (no receipt model, no open-item
#      accounting, an evidence-free paid flip);
#   3. credit control, disputes, ageing snapshots, payment links — the
#      registry screens had no data surface at all.
#
# GL postings go through M19's hardened post_with_dimensions (source="ar"
# and "receipt"). Accounts resolve per company from ir.config_parameter
# overrides or the chart; a company without the accounts/posts journal
# SKIPS posting with an honest gl_note — invoicing is never blocked by GL
# configuration (the settlement module refuses; AR must not).
from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from libs.py.fix_events import publish

from .fix_finance_approval import GROUP_ACCOUNTANT, GROUP_ADMINISTRATOR, float_param, require_role

_logger = logging.getLogger(__name__)

# Account roles for AR postings: default code + label. Overridable per
# system parameter cd_billing_engine.account_code.<role> (settlement pattern).
AR_ACCOUNTS = {
    "ar": ("121000", "Trade Receivables control"),
    "revenue": ("400000", "Sales Revenue"),
    "vat_output": ("211000", "VAT Output (Mushak 6.3)"),
    "writeoff_expense": ("630000", "Bad-Debt / Write-off Expense"),
    "cash": ("101401", "Cash"),
    "bank": ("101402", "Bank"),
    # R1 (CIH capability report, 2026-11-09): a cheque received is staged in
    # the cheque-in-hand account until the bank clears it — the legacy chart's
    # 16556556 — settled to bank by treasury when the statement clears it.
    "cheque_in_hand": ("16556556", "Cheque In Hand (staged until the bank clears)"),
    "channel_mfs": ("251000", "MFS/Card Channel Clearing (two-stage; M50 settles)"),
    # VAT the customer deducted at source (Mushak 6.6 received): a claim
    # against the VAT payable, adjusted in the Mushak 9.1 return.
    "vds_receivable": ("132000", "VDS Receivable (Mushak 6.6 received, claimed in 9.1)"),
    # Income tax a customer deducted at source (ITA 2023 s.89/s.90) and
    # certified: an advance income tax credit of the company. No default
    # code: finance names the chart account (fix_tds_certificate.py refuses
    # to settle until it is set).
    "ait_receivable": (None, "Advance Income Tax (AIT) receivable — TDS by customers"),
    # IFRS 15 contract liability for subscription / AMC billing.
    "deferred_revenue": ("212000", "Contract Liability (Deferred Revenue)"),
    # A02 audit B2: a transit-damage payout recovered from the liable courier
    # (cd_settlement_ext hand-back). MD-035 4-90-10-010 "Other income" is
    # Odoo 450000, the account rentals use for damage recovery income.
    "claim_recovery": ("450000", "Damage Claim Recovery Income (liable courier)"),
    # A08 M20-5/-6: the IFRS 9 loss allowance and its expense. No default
    # code: the chart has no account that is certainly the allowance, so a
    # write-off without a posted ECL run or this parameter expenses in full.
    "ecl_provision": (None, "Expected Credit Loss Allowance (IFRS 9)"),
    "ecl_expense": (None, "Impairment Loss on Receivables (IFRS 9)"),
    # G2 (owner decision 12 Nov 2026): cash a courier collected on delivery is
    # owed by the courier until M50's rider COD settlement remits it. No
    # default code: the account is the one treasury's settlement credits
    # (cd_cash_position.account_code.cod_clearing), read when this role's own
    # parameter is unset, so both sides of the clearing are one account.
    "cod_clearing": (None, "COD Clearing (courier cash awaiting the M50 settlement)"),
    # A02 independent audit M01-N8 / M04-N12: parts, accessories and goods on a
    # service invoice are parts sales, as the same part sold at the counter is
    # (cd_front_desk_finance.account_code.parts_revenue: 400102 "Parts Sales
    # Income" on fix_real). No default code of its own: unset, they stay on
    # the service revenue account (the behaviour before this role). The ERP
    # readiness wave's service audit D7 asked for the same split; its
    # post-migration names 400102 here only when neither parameter is set.
    "parts_revenue": (None, "Parts Sales Income (stock lines of an invoice)"),
}

# Roles that fall back to another module's parameter for the SAME account
# (no module dependency: a parameter is read, never a model).
AR_ROLE_FALLBACK_PARAMS = {
    "cod_clearing": "cd_cash_position.account_code.cod_clearing",
    "parts_revenue": "cd_front_desk_finance.account_code.parts_revenue",
}

# Invoice line types that are stock sold (the parts revenue role).
PARTS_LINE_TYPES = ("part", "accessory", "goods")

# The eight capture tenders (FR-ARB-019) and the GL role each clears into.
# Two-stage model: MFS/card money lands in a CHANNEL CLEARING account and is
# settled to bank by M50 later — never booked straight to bank here.
RECEIPT_METHODS = [
    ("cash", "Cash"),
    ("cheque", "Cheque"),
    ("bank_transfer", "Bank Transfer / BEFTN"),
    ("bkash", "bKash"),
    ("nagad", "Nagad"),
    ("card", "Card (POS / SSLCommerz)"),
    ("mobile_wallet", "Other Mobile Wallet"),
    ("adjustment", "Internal Adjustment"),
    # G2: collected at the door by the courier against the proof of delivery
    ("cod", "Cash on Delivery (courier)"),
]
METHOD_ROLE = {
    "cash": "cash",
    # R1 (CIH capability report, 2026-11-09): cheques are money IN HAND until
    # the bank clears them — staged in cheque_in_hand (legacy 16556556), the
    # same two-stage model bKash/card receipts already use. Treasury settles
    # to bank when the imported statement clears the cheque.
    "cheque": "cheque_in_hand",
    "bank_transfer": "bank",
    "bkash": "channel_mfs",
    "nagad": "channel_mfs",
    "card": "channel_mfs",
    "mobile_wallet": "channel_mfs",
    # an internal adjustment offsets documents, it moves no money: the
    # account must be picked explicitly (no default is invented).
    "adjustment": None,
    # G2: two-stage like the MFS channels. Dr COD clearing / Cr AR when the
    # courier delivers; M50's rider settlement then credits the clearing
    # against the cash or bank the rider remits. AR is closed once, here.
    "cod": "cod_clearing",
}

# Hours a payment link stays valid (FR-ARB-015); 48 h is the engine's
# original default.
PARAM_LINK_HOURS = "cd_billing_engine.payment_link_hours"
# BRU-ARB-22 / FR-ARB-024: a receipt unapplied longer than this is escalated.
# 7 days is the spec's own measure ("Unapplied receipts older than 7 days").
PARAM_UNAPPLIED_DAYS = "cd_billing_engine.unapplied_escalation_days"
DEFAULT_UNAPPLIED_DAYS = 7.0
DEFAULT_LINK_HOURS = 48.0
_HOLD_TOKEN = object()

NID_CASH_THRESHOLD_PARAM = "cd_billing_engine.nid_cash_threshold"
# Legacy override, read only where no M51 row is in force: the threshold is
# M51 master data (fix.tax.parameter nid_cash_threshold, seeded at BDT 50,000).
# G9 (owner decision 12 Nov 2026): the receipt methods the high-value cash rule
# covers. Cash on delivery is cash a courier collects at the door: the same
# rule, the same threshold.
NID_CASH_METHODS = ("cash", "cod")


def _ar_account(env, company, role):
    """The company's GL account for an AR role, or None (honest skip).

    Unlike settlement's refusing helper, AR issuance must never be blocked
    by GL configuration: a missing account means the posting is skipped and
    the reason recorded on the document (gl_note)."""
    default_code, _label = AR_ACCOUNTS[role]
    params = env["ir.config_parameter"].sudo()
    code = (
        params.get_param(f"cd_billing_engine.account_code.{role}")
        or (
            params.get_param(AR_ROLE_FALLBACK_PARAMS[role])
            if role in AR_ROLE_FALLBACK_PARAMS
            else None
        )
        or default_code
    )
    if not code:
        return env["account.account"]
    return (
        env["account.account"]
        .with_company(company)
        .search([("code", "=", code), ("company_ids", "in", company.id)], limit=1)
    )


AGE_SLOTS = ("current", "d1_30", "d31_60", "d61_90", "d90_plus")


def age_slot(days_past_due):
    """The ageing bucket for a number of days past due (<= 0 is current)."""
    if days_past_due <= 0:
        return "current"
    if days_past_due <= 30:
        return "d1_30"
    if days_past_due <= 60:
        return "d31_60"
    if days_past_due <= 90:
        return "d61_90"
    return "d90_plus"


def takeon_ar_opening(env, company, as_of=None):
    """The legacy take-on still open on the company's AR control, per
    customer (commercial partner id; 0 = a line with no party): the
    amount_residual of the take-on journal's lines on the account M20 posts
    invoices to. The opening balance is part of the customer's balance, so
    every ageing, statement and sub-ledger figure counts it; it is aged from
    the take-on date (the lines' due date). Read as superuser — callers gate
    who sees it."""
    from odoo.addons.cd_gl_ext.models.fix_ledger_takeon import open_takeon_balances

    return open_takeon_balances(env, company, _ar_account(env, company, "ar"), as_of=as_of)


def takeon_label(on):
    from odoo.addons.cd_gl_ext.models.fix_ledger_takeon import OPENING_LABEL

    return OPENING_LABEL % on


# ERP readiness D11: a take-on balance whose lines carry no original document
# or due date (fix_real's 1,102 AR take-on lines are all due on the take-on
# date, 8 Nov 2026) is not aged as if it fell due that day: it sits in its
# own bucket until the legacy dates are loaded.
TAKEON_BUCKET = "takeon"
AGE_BUCKETS = ("current", "d1_30", "d31_60", "d61_90", "d90_plus")


def takeon_ar_items(env, company, as_of=None):
    """D11: the AR take-on still open, per customer and due date. A line
    whose due date is BEFORE the take-on date carries its legacy due date and
    is aged from it; a line due on (or after) the take-on date carries none
    and goes to TAKEON_BUCKET. Returns [{customer_id, residual, due, bucket_date}]
    where bucket_date is None for the dedicated take-on bucket."""
    from odoo.addons.cd_gl_ext.models.fix_ledger_takeon import TAKEON_JOURNAL_CODE

    account = _ar_account(env, company, "ar")
    if not account:
        return []
    domain = [
        ("company_id", "=", company.id),
        ("account_id", "=", account.id),
        ("parent_state", "=", "posted"),
        ("journal_id.code", "=", TAKEON_JOURNAL_CODE),
    ]
    if as_of:
        domain.append(("date", "<=", as_of))
        groups = _takeon_groups_as_of(env, domain, as_of)
    else:
        groups = (
            env["account.move.line"]
            .sudo()
            ._read_group(
                domain, ["partner_id", "date:day", "date_maturity:day"], ["amount_residual:sum"]
            )
        )
    out = []
    for partner, posted_on, due, residual in groups:
        if abs(residual or 0.0) <= 0.005:
            continue
        key = (partner.commercial_partner_id or partner).id if partner else 0
        legacy_due = due if (due and posted_on and due < posted_on) else None
        out.append(
            {"customer_id": key, "residual": residual, "due": due, "bucket_date": legacy_due}
        )
    return out


def _takeon_groups_as_of(env, domain, as_of):
    """Round-2 N2: the take-on lines grouped like the _read_group above, each
    at its residual as of `as_of`: a partial reconciliation dated after it
    has not yet settled the line."""
    sums = {}
    for line in env["account.move.line"].sudo().search(domain):
        residual = line.balance
        residual -= sum(p.amount for p in line.matched_credit_ids if p.max_date <= as_of)
        residual += sum(p.amount for p in line.matched_debit_ids if p.max_date <= as_of)
        key = (line.partner_id, line.date, line.date_maturity)
        sums[key] = sums.get(key, 0.0) + residual
    return [(partner, on, due, residual) for (partner, on, due), residual in sums.items()]


def ar_open_items(env, company, as_of=None):
    """ERP readiness D3/D11: every open item of the AR sub-ledger as of
    `as_of`, signed as the AR control (+ owed by the customer, - owed to him):

    - issued (or paid / credited) invoices at their RAW residual: a credit
      note issued on an invoice already paid leaves a negative residual, the
      customer's credit balance, which the AR control carries;
    - confirmed receipts posted to the AR control and not yet applied
      (overpayments and advances), negative;
    - the legacy take-on still open.

    Each item: {customer_id, kind, ref, amount, age_from (date or None),
    terms_days}. age_from None means the dedicated take-on bucket."""
    items = []
    inv_domain = [
        ("company_id", "=", company.id),
        ("state", "not in", ("draft", "cancelled")),
    ]
    if as_of:
        # round 4 (fin3 ASOF-CANCEL): an invoice cancelled AFTER as_of was
        # still open on it
        inv_domain = [
            ("company_id", "=", company.id),
            ("state", "!=", "draft"),
            "|",
            ("state", "!=", "cancelled"),
            ("cancelled_date", ">", as_of),
            ("invoice_date", "<=", as_of),
        ]
    for inv in env["fix.ar.invoice"].sudo().search(inv_domain):
        # round-2 N2: as of a past day, at the residual of that day
        amount = round(inv._raw_residual_as_of(as_of), 2)
        if abs(amount) <= 0.005:
            continue
        items.append(
            {
                "customer_id": inv.customer_id.commercial_partner_id.id or inv.customer_id.id,
                "kind": "invoice" if amount > 0 else "credit",
                "ref": inv.name,
                "amount": amount,
                "age_from": inv.invoice_date,
                "terms_days": inv._payment_terms_days() if amount > 0 else 0,
            }
        )
    ar = _ar_account(env, company, "ar")
    rcp_domain = [
        ("company_id", "=", company.id),
        ("state", "=", "confirmed"),
        ("posted_move_id", "!=", False),
    ]
    if as_of:
        # round-2 N2: a receipt applied AFTER as_of was still unapplied then;
        # round 4: a receipt reversed AFTER as_of was still live then
        rcp_domain = [
            ("company_id", "=", company.id),
            ("posted_move_id", "!=", False),
            "|",
            ("state", "=", "confirmed"),
            "&",
            ("state", "=", "reversed"),
            ("reversed_date", ">", as_of),
            ("receipt_date", "<=", as_of),
        ]
    else:
        rcp_domain.append(("unapplied_amount", ">", 0.005))
    for rcp in env["fix.ar.receipt"].sudo().search(rcp_domain):
        unapplied = round(rcp._unapplied_as_of(as_of), 2)
        if unapplied <= 0.005:
            continue
        if ar and ar not in rcp.posted_move_id.line_ids.mapped("account_id"):
            continue  # posted elsewhere (not the AR control): not this ledger's
        items.append(
            {
                "customer_id": rcp.customer_id.commercial_partner_id.id or rcp.customer_id.id,
                "kind": "unapplied",
                "ref": rcp.name,
                "amount": -unapplied,
                "age_from": rcp.receipt_date,
                "terms_days": 0,
            }
        )
    for opening in takeon_ar_items(env, company, as_of=as_of):
        items.append(
            {
                "customer_id": opening["customer_id"],
                "kind": "takeon",
                "ref": "take-on",
                "amount": round(opening["residual"], 2),
                "age_from": opening["bucket_date"],
                "terms_days": 0,
            }
        )
    return items


def ar_item_bucket(item, on):
    """The ageing bucket of one ar_open_items() item as of `on`."""
    if item["age_from"] is None:
        return TAKEON_BUCKET
    return age_slot((on - item["age_from"]).days - (item.get("terms_days") or 0))


def ar_ageing_by_customer(env, company, on):
    """{customer_id: {bucket: amount}} over AGE_BUCKETS + TAKEON_BUCKET."""
    out = {}
    for item in ar_open_items(env, company, as_of=on):
        slot = out.setdefault(
            item["customer_id"], dict.fromkeys((*AGE_BUCKETS, TAKEON_BUCKET), 0.0)
        )
        slot[ar_item_bucket(item, on)] += item["amount"]
    return out


def _ar_journal(env, company):
    """The company's general journal for AR postings, or None (skip)."""
    return env["account.journal"].search(
        [("type", "=", "general"), ("company_id", "=", company.id)], limit=1
    )


# C11 (owner decision 12 Nov 2026, D-12): invoice issue and its reversals
# post on the company's Sales journal (fix_real: INV), not on the first
# general journal (MISC). The parameter names the journal by code; a company
# without that code takes its first sale journal, and one without any sale
# journal keeps the general fallback. Receipts and write-offs stay on
# _ar_journal.
PARAM_INVOICE_JOURNAL = "cd_billing_engine.journal_code.invoice"


# ERP readiness (service audit D3): credit notes post on their OWN journal and
# sequence. On the invoice journal they took INV/... entry numbers, so the AR
# invoice numbers and the GL entry numbers drifted apart after the first one.
PARAM_CREDIT_NOTE_JOURNAL = "cd_billing_engine.journal_code.credit_note"
DEFAULT_CREDIT_NOTE_JOURNAL = "CRN"


def _ar_credit_note_journal(env, company):
    """The journal credit notes post on: the parameter's code, else the
    company's 'CRN' sale journal, created on first use (a journal is posting
    configuration: its own gapless sequence, nothing else)."""
    Journal = env["account.journal"].sudo()
    code = (
        env["ir.config_parameter"].sudo().get_param(PARAM_CREDIT_NOTE_JOURNAL) or ""
    ).strip() or DEFAULT_CREDIT_NOTE_JOURNAL
    journal = Journal.search([("code", "=", code), ("company_id", "=", company.id)], limit=1)
    if journal:
        return journal
    invoice_journal = _ar_invoice_journal(env, company)
    vals = {
        "name": "Customer Credit Notes (Mushak 6.7)",
        "code": code,
        "type": "sale" if invoice_journal and invoice_journal.type == "sale" else "general",
        "company_id": company.id,
    }
    if invoice_journal and invoice_journal.default_account_id:
        vals["default_account_id"] = invoice_journal.default_account_id.id
    _logger.info("Created the credit-note journal %s for %s", code, company.name)
    return Journal.create(vals)


def _ar_invoice_journal(env, company):
    """The journal invoice issue, credit notes and cancellations post on."""
    Journal = env["account.journal"]
    code = (env["ir.config_parameter"].sudo().get_param(PARAM_INVOICE_JOURNAL) or "").strip()
    if code:
        named = Journal.search([("code", "=", code), ("company_id", "=", company.id)], limit=1)
        if named:
            return named
    sales = Journal.search(
        [("type", "=", "sale"), ("company_id", "=", company.id)], order="sequence, id", limit=1
    )
    return sales or _ar_journal(env, company)


def _dhaka_today():
    """The Asia/Dhaka business day (X5-10: GL dates are Dhaka days)."""
    import pytz

    return pytz.utc.localize(fields.Datetime.now()).astimezone(pytz.timezone("Asia/Dhaka")).date()


def _post_ar_move(env, company, entry_date, ref, lines, dimension_by_line, source, journal=None):
    """Post through M19's hardened engine; returns (move|None, note).

    `lines`: [(account_id, name, debit, credit, partner_id|False)] — must be
    balanced by the caller. `journal`: the journal to post on (C11: the
    invoice family passes _ar_invoice_journal); the general journal when
    omitted."""
    from odoo.addons.cd_gl_ext.models.fix_gl_ext import post_with_dimensions

    journal = journal or _ar_journal(env, company)
    if not journal:
        return None, "GL not posted: no general journal for %s" % company.name
    # A05 FIN-26: a line of 0.00 / 0.00 (the VAT output of a 0% or exempt
    # invoice, its credit-note and cancellation mirrors) is not written: the
    # ledger carries no zero-value VAT line. The dimensions follow the lines
    # that remain.
    kept = [
        (idx, line)
        for idx, line in enumerate(lines)
        if round(line[2] or 0.0, 2) or round(line[3] or 0.0, 2)
    ]
    if len(kept) != len(lines):
        dimension_by_line = {
            new: (dimension_by_line or {}).get(old)
            for new, (old, _line) in enumerate(kept)
            if (dimension_by_line or {}).get(old) is not None
        }
        lines = [line for _idx, line in kept]
    if not lines:
        return None, "GL not posted: nothing to post"
    missing = [line[0] for line in lines if not line[0]]
    if missing:
        return None, "GL not posted: account role unconfigured for %s" % company.name
    move_vals = {
        "journal_id": journal.id,
        "company_id": company.id,
        "date": entry_date,
        "ref": ref,
        "line_ids": [
            (
                0,
                0,
                {
                    "account_id": account_id,
                    "name": name,
                    "debit": debit,
                    "credit": credit,
                    "partner_id": partner_id or False,
                },
            )
            for account_id, name, debit, credit, partner_id in lines
        ],
    }
    Move = env["account.move"]
    if hasattr(Move, "_fix_post_via_m19"):
        move = Move._fix_post_via_m19(move_vals, source, dimension_by_line=dimension_by_line)
    else:
        move, _dims = post_with_dimensions(env, move_vals, dimension_by_line, source=source)
    return move, None


# ---------------------------------------------------------------------------
# A1 — the billable-event queue (FR-ARB-001/002/043/044)
# ---------------------------------------------------------------------------
class FixBillableEvent(models.Model):
    """One revenue event awaiting invoicing (FR-ARB-001: a single typed
    queue from every revenue module). Intake is idempotent on event_id;
    failures are recorded and AGED — never silently expired (FR-ARB-044)."""

    _name = "fix.billable.event"
    _description = "Billable Event"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "first_seen_at desc, id desc"

    company_id = fields.Many2one(
        "res.company", required=True, index=True, default=lambda self: self.env.company
    )
    operating_unit_id = fields.Many2one("operating.unit", string="Operating Unit", index=True)
    event_id = fields.Char(
        string="Event ID", required=True, index=True, copy=False, help="The outbox event UUID"
    )
    source_type = fields.Selection(
        [
            ("service_order", "Closed Service Order"),
            ("subscription", "Subscription Renewal"),
            ("brand_claim", "Brand Claim"),
        ],
        required=True,
        default="service_order",
    )
    source_model = fields.Char(required=True)
    source_id = fields.Integer(required=True, index=True)
    customer_id = fields.Many2one("res.partner", string="Customer", index=True)
    state = fields.Selection(
        [
            ("new", "New"),
            ("invoiced", "Invoiced"),
            ("failed", "Failed"),
            ("skipped", "Skipped (not billable)"),
        ],
        default="new",
        required=True,
        tracking=True,
    )
    attempts = fields.Integer(default=0)
    last_error = fields.Text()
    first_seen_at = fields.Datetime(default=fields.Datetime.now, required=True)
    invoiced_at = fields.Datetime(readonly=True)
    invoice_id = fields.Many2one("fix.ar.invoice", string="Invoice", readonly=True)
    age_days = fields.Integer(compute="_compute_age", string="Age (days)")

    _event_unique = models.Constraint("UNIQUE (event_id)", "One queue row per event")

    @api.depends("first_seen_at")
    def _compute_age(self):
        now = fields.Datetime.now()
        for rec in self:
            rec.age_days = (now - rec.first_seen_at).days if rec.first_seen_at else 0

    @api.model
    def consume_order_closed(self, event: dict) -> FixBillableEvent | None:
        """Idempotent intake of one service_order.closed event (the
        cd_cx_feedback consumer pattern). Creates the queue row only; the
        invoice is generated by the process step, never at intake."""
        event_id = event.get("event_id") or ""
        if self.search([("event_id", "=", event_id)], limit=1):
            return None
        order_id = event.get("aggregate_id")
        order = self.env["fix.service.order"].sudo().browse(order_id).exists()
        if not order:
            return None
        return self.create(
            {
                "event_id": event_id,
                "source_type": "service_order",
                "source_model": "fix.service.order",
                "source_id": order_id,
                "customer_id": order.customer_id.id,
                "company_id": order.company_id.id or self.env.company.id,
                "operating_unit_id": (
                    order.operating_unit_id or order.branch_id.operating_unit_id
                ).id,
            }
        )

    @api.model
    def _cron_intake(self):
        """Hourly: drain service_order.closed events from the outbox into the
        queue (idempotent). AR consumes the TABLE — invoice generation must
        not depend on bus delivery (the 21 stranded events were all
        'published')."""
        events = (
            self.env["fix.event.outbox"]
            .sudo()
            .search([("event_type", "=", "service_order.closed")], order="create_date asc")
        )
        taken = 0
        for outbox_row in events:
            import json as _json

            try:
                payload = _json.loads(outbox_row.payload or "{}")
            except ValueError:
                payload = {}
            row = self.consume_order_closed(
                {
                    "event_id": outbox_row.event_id,
                    "aggregate_id": outbox_row.aggregate_id,
                    "payload": payload,
                }
            )
            if row:
                taken += 1
        if taken:
            _logger.info("AR billable-event intake: %d new events queued", taken)

    def action_generate_invoice(self):
        """Generate the invoice for this queue row now (the stranded-event
        recovery path and the screen's per-row action)."""
        for rec in self:
            if rec.state == "invoiced":
                continue
            rec.attempts += 1
            try:
                if rec.source_type != "service_order":
                    raise UserError("Only service-order events generate invoices in this phase")
                order = self.env["fix.service.order"].sudo().browse(rec.source_id).exists()
                if not order:
                    rec.write({"state": "skipped", "last_error": "Source order deleted"})
                    continue
                invoice = (
                    self.env["fix.ar.invoice"]
                    .sudo()
                    .with_company(rec.company_id)
                    .from_closed_service_order(order, rec.first_seen_at or fields.Datetime.now())
                )
                rec.write(
                    {
                        "state": "invoiced",
                        "invoice_id": invoice.id,
                        "invoiced_at": fields.Datetime.now(),
                    }
                )
            except UserError as exc:
                rec.write({"state": "failed", "last_error": str(exc)[:2000]})
                _logger.warning("Billable event %s failed: %s", rec.event_id, exc)

    @api.model
    def action_process_all_due(self):
        """The screen's 'Process All Due' — one button, fully self-contained:
        intakes unconsumed outbox events first (the stranded-event recovery
        path), then processes every new row + failed rows under the retry
        ceiling. One poisoned event never stops the batch."""
        self._cron_intake()
        due = self.search([("state", "in", ["new", "failed"]), ("attempts", "<", 3)])
        due.action_generate_invoice()
        return {
            "processed": len(due),
            "invoiced": len(due.filtered(lambda r: r.state == "invoiced")),
        }

    def _cron_process_due(self):
        self.action_process_all_due()


# ---------------------------------------------------------------------------
# A4 — receipts, matching & allocation (FR-ARB-019..028)
# ---------------------------------------------------------------------------
class FixArReceipt(models.Model):
    """A captured customer receipt. Confirming posts Dr channel-account /
    Cr AR control through M19 (two-stage: MFS/card money sits in channel
    clearing until M50 settles — never booked straight to bank)."""

    _name = "fix.ar.receipt"
    _description = "AR Receipt"
    _inherit = ["mail.thread", "mail.activity.mixin", "fix.guarded.mixin"]
    _order = "receipt_date desc, id desc"

    company_id = fields.Many2one(
        "res.company", required=True, index=True, default=lambda self: self.env.company
    )
    operating_unit_id = fields.Many2one("operating.unit", string="Operating Unit", index=True)
    branch_id = fields.Many2one("fix.branch", string="Branch", index=True)
    customer_id = fields.Many2one(
        "res.partner", string="Customer", required=True, index=True, ondelete="restrict"
    )
    currency_id = fields.Many2one(
        "res.currency", required=True, default=lambda self: self.env.ref("base.BDT")
    )
    name = fields.Char(default="New", copy=False, readonly=True, index=True)
    amount = fields.Monetary(currency_field="currency_id", required=True)
    method = fields.Selection(RECEIPT_METHODS, required=True, default="cash")
    # Quote-to-cash P1: the receipt takes the ONE customer payment-method list
    # (fix.payment.method — Rocket, Upay, RTGS... included). The method's
    # receipt_method is the tender this receipt books as, so `method` stays
    # the GL role key (METHOD_ROLE) and is set from it; a receipt whose two
    # disagree is refused, and On Account (no tender) is never a receipt.
    payment_method_id = fields.Many2one(
        "fix.payment.method",
        string="Payment Method",
        index=True,
        ondelete="restrict",
        domain="[('receipt_method', '!=', False)]",
        help="How the customer paid, from the one payment-method list; sets the tender "
        "(Booked As) the receipt posts with.",
    )
    # ERP readiness D5: the bank account a bank transfer landed in
    bank_journal_id = fields.Many2one(
        "account.journal",
        string="Received Into (Bank)",
        domain="[('type', '=', 'bank'), ('company_id', '=', company_id)]",
        index=True,
        help="The company bank account the customer's transfer was credited to. The receipt "
        "debits that bank's own account, so the bank statement credit matches it.",
    )
    reference = fields.Char(
        string="Reference (trx id / cheque no)",
        index=True,
        help="bKash/Nagad TrxID, cheque number, bank reference — the match key",
    )
    receipt_date = fields.Date(default=lambda self: _dhaka_today(), required=True)
    nid_captured = fields.Char(
        string="Customer NID (cash > BDT 50,000)",
        help="FR-ARB-026: high-value cash, at the counter or collected on delivery (G9), must "
        "record the NID (rule owned by M51)",
    )
    account_id = fields.Many2one(
        "account.account",
        string="Cleared Into Account",
        readonly=True,
        help="The channel clearing / cash / bank account this receipt posted to",
    )
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("confirmed", "Confirmed"),
            ("reversed", "Reversed"),
            # round 6 (FIN4 NEW-FIN4-2): a draft receipt captured in error
            ("discarded", "Discarded"),
        ],
        default="draft",
        required=True,
        tracking=True,
    )
    discard_reason = fields.Char(string="Discard Reason", readonly=True, copy=False)
    allocation_ids = fields.One2many("fix.ar.allocation", "receipt_id", string="Allocations")
    allocated_amount = fields.Monetary(compute="_compute_allocation", store=True)
    unapplied_amount = fields.Monetary(compute="_compute_allocation", store=True)
    unapplied_escalated_at = fields.Datetime(
        string="Unapplied Escalated On",
        readonly=True,
        copy=False,
        help="When this receipt was escalated to the Accounting Administrators for sitting "
        "unapplied past the configured age (BRU-ARB-22). The job only flags it; the receipt "
        "is never netted against another balance.",
    )
    posted_move_id = fields.Many2one("account.move", readonly=True, copy=False)
    gl_note = fields.Char(readonly=True, copy=False)
    reversal_reason = fields.Char(readonly=True)
    # ERP readiness round 4 (fin3 ASOF-CANCEL): the day the reversal posted.
    # An as-of view of a day before it still holds the receipt unapplied.
    reversed_date = fields.Date(string="Reversed On", readonly=True, copy=False, index=True)

    RECEIPT_GUARDED = {
        "state",
        "discard_reason",
        "account_id",
        "posted_move_id",
        "gl_note",
        "reversal_reason",
        "reversed_date",
    }
    # Frozen once the receipt is confirmed: its GL entry carries them
    # (A08 M20-4: the amount was raised to 11,500 after a 1,000 posting).
    RECEIPT_LOCKED = (
        "amount",
        "method",
        "payment_method_id",
        "customer_id",
        "currency_id",
        "receipt_date",
        "company_id",
        "reference",
        "nid_captured",
        "name",
        "bank_journal_id",
    )

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | self.RECEIPT_GUARDED

    def _fix_form_locked_fields(self) -> set:
        locked = super()._fix_form_locked_fields()
        if self and any(r.state != "draft" for r in self):
            locked |= set(self.RECEIPT_LOCKED)
        return locked

    def write(self, vals):
        if not self._fix_guard_open():
            touched = set(self.RECEIPT_LOCKED) & set(vals)
            if touched and self.filtered(lambda r: r.state != "draft"):
                raise UserError(
                    "A confirmed receipt is frozen with its GL posting (%s); reverse it and "
                    "capture a new one." % ", ".join(sorted(touched))
                )
        self._apply_payment_method(vals)
        return super().write(vals)

    def _apply_payment_method(self, vals):
        """A chosen payment method decides the tender: `method` is taken from
        its receipt_method unless the caller also gave one (then the
        constraint compares the two)."""
        if vals.get("payment_method_id") and "method" not in vals:
            pm = self.env["fix.payment.method"].browse(vals["payment_method_id"])
            if pm.receipt_method:
                vals["method"] = pm.receipt_method

    @api.onchange("payment_method_id")
    def _onchange_payment_method_id(self):
        if self.payment_method_id.receipt_method:
            self.method = self.payment_method_id.receipt_method

    @api.constrains("payment_method_id", "method")
    def _check_payment_method(self):
        for rec in self:
            pm = rec.payment_method_id
            if not pm:
                continue
            if not pm.receipt_method:
                raise ValidationError(
                    "%s is not a way money is received (it has no receipt tender): a receipt "
                    "records money actually paid — choose how the customer paid." % pm.name
                )
            if rec.method != pm.receipt_method:
                labels = dict(RECEIPT_METHODS)
                raise ValidationError(
                    "Receipt %s: payment method %s is booked as %s, but the receipt says %s. "
                    "Choose the payment method and let it set the tender."
                    % (
                        rec.name,
                        pm.name,
                        labels.get(pm.receipt_method, pm.receipt_method),
                        labels.get(rec.method, rec.method),
                    )
                )

    def _unapplied_as_of(self, as_of) -> float:
        """Round-2 N2: what this receipt had unapplied at the end of `as_of`:
        an allocation that took effect after it is not counted."""
        self.ensure_one()
        if not as_of:
            return self.unapplied_amount
        if self.state == "reversed" and not self._fix_live_on(as_of):
            return 0.0
        applied = sum(a.amount for a in self.allocation_ids if a._fix_effective_date() <= as_of)
        return self.amount - applied

    def _fix_live_on(self, as_of) -> bool:
        """Round 4: a receipt reversed AFTER `as_of` was live on it."""
        self.ensure_one()
        if self.state == "confirmed":
            return True
        return self.state == "reversed" and bool(self.reversed_date) and self.reversed_date > as_of

    @api.depends("amount", "allocation_ids.amount", "state")
    def _compute_allocation(self):
        for rec in self:
            if rec.state == "reversed":
                rec.allocated_amount = 0.0
                rec.unapplied_amount = 0.0
            else:
                allocated = sum(rec.allocation_ids.mapped("amount"))
                rec.allocated_amount = allocated
                rec.unapplied_amount = rec.amount - allocated

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._apply_payment_method(vals)
            if vals.get("name", "New") == "New":
                vals["name"] = (
                    self.env["ir.sequence"].sudo().next_by_code("fix.ar.receipt")
                    or "RCP/%s/New" % _dhaka_today().year
                )
        return super().create(vals_list)

    # --- hooks a bridge extends (A02 ERP audit, 19 Nov 2026) -------------
    def _fix_debit_account(self, role):
        """The account the receipt's money lands on: the method's role.
        The front-desk bridge debits the DRAWER account for cash a counter
        took for a service order (the account the M50 deposit credits).

        ERP readiness D5: a bank transfer lands in ONE bank account, so it
        debits the receiving bank journal's own account, never the generic
        'bank' role (fix_real: 100105, on no journal, so treasury could not
        match the statement credit to it and the cash position missed it).
        With one bank journal it is that journal; with several the receipt
        names it; with none (a company without bank journals) the role
        stands."""
        self.ensure_one()
        if role == "bank":
            journal = self._fix_receiving_bank_journal()
            if journal:
                return journal.default_account_id
        return _ar_account(self.env, self.company_id, role)

    def _fix_receiving_bank_journal(self):
        """The bank journal a bank transfer landed in (D5), or empty when the
        company keeps no bank journal. Refused when it has several and the
        receipt names none."""
        self.ensure_one()
        if self.bank_journal_id:
            if self.bank_journal_id.company_id != self.company_id:
                raise UserError("The receiving bank account belongs to another company.")
            if not self.bank_journal_id.default_account_id:
                raise UserError(
                    "Bank journal %s has no account to post to." % self.bank_journal_id.name
                )
            return self.bank_journal_id
        banks = (
            self.env["account.journal"]
            .sudo()
            .search([("company_id", "=", self.company_id.id), ("type", "=", "bank")])
            .filtered("default_account_id")
        )
        if len(banks) == 1:
            return banks
        if banks:
            raise UserError(
                "Receipt %s is a bank transfer: name the bank account it landed in (%s)."
                % (self.name, ", ".join(banks.mapped("name")))
            )
        return banks

    def _fix_nid_evidenced_elsewhere(self) -> bool:
        """True when the statutory NID for this cash was already taken by
        another control (the M04 high-value cash ID check, which keeps the
        number in the resident store and only its last 4 digits)."""
        return False

    def _nid_threshold(self):
        """FR-TAX-044 / BRU-TAX-18: the high-value cash threshold is M51
        statutory master data (fix.tax.parameter "nid_cash_threshold"),
        effective-dated and signed off by the adviser and the CFO; M20 only
        applies it (M51 capture audit 2026-11-17). The legacy system parameter
        is read only where no M51 row is in force; with neither, the receipt is
        refused rather than defaulted (BRU-TAX-01/03)."""
        Param = self.env["fix.tax.parameter"]
        company = (self[:1].company_id if self else False) or self.env.company
        day = (self[:1].receipt_date if self else False) or fields.Date.context_today(self)
        row = Param._company_first(
            [("key", "=", "nid_cash_threshold"), *Param._window_domain(day)], company
        )
        if row:
            row._fix_signoff_check()
            value = row.value
        else:
            raw = self.env["ir.config_parameter"].sudo().get_param(NID_CASH_THRESHOLD_PARAM)
            try:
                value = float(raw)
            except (TypeError, ValueError):
                raise UserError(
                    "No high-value cash NID threshold is in force for %s on %s: maintain it "
                    "under M51 Statutory Parameters (High-value cash receipt)."
                    % (company.name, day)
                ) from None
        return int(value) if float(value).is_integer() else value

    def action_discard_draft(self, reason=None):
        """Round 6 (FIN4 NEW-FIN4-2): a DRAFT receipt captured in error (a
        duplicate, the wrong customer) could not be got rid of - there was no
        cancel and no group may delete. The AR accountant discards a draft,
        unposted, unallocated receipt with a reason; it stays on record as
        Discarded (the vendor-bill discard of round 3, mirrored). A confirmed
        receipt is reversed through its own path."""
        text = (reason or "").strip()
        if not text:
            raise UserError("Say why the draft receipt is discarded (for example: a duplicate).")
        require_role(self.env, GROUP_ACCOUNTANT, "Discarding a draft receipt")
        self.check_access("read")
        user = self.env.user
        for rec in self:
            if rec.state != "draft" or rec.posted_move_id or rec.allocation_ids:
                raise UserError(
                    "Receipt %s is %s: only a draft, unposted, unallocated receipt is "
                    "discarded; reverse a confirmed one." % (rec.name or rec.id, rec.state)
                )
            rec.sudo()._guarded().write({"state": "discarded", "discard_reason": text[:250]})
            rec.sudo().message_post(
                body="Draft receipt discarded by %s: %s" % (user.name, text),
                author_id=user.partner_id.id,
            )
        return True

    def action_confirm(self):
        # a Billing clerk captures the draft; an Accountant confirms the posting
        require_role(self.env, GROUP_ACCOUNTANT, "Confirming a receipt")
        for rec in self:
            if rec.state != "draft":
                raise UserError("Only draft receipts can be confirmed")
            if rec.amount <= 0:
                raise UserError("Receipt amount must be positive")
            threshold = rec._nid_threshold()
            if (
                rec.method in NID_CASH_METHODS
                and rec.amount > threshold
                and not rec._fix_nid_evidenced_elsewhere()
            ):
                nid = (rec.nid_captured or "").strip()
                if not nid:
                    raise UserError(
                        "%s above BDT %s requires the customer NID (FR-ARB-026)"
                        % ("Cash on delivery" if rec.method == "cod" else "Cash", threshold)
                    )
                # BRU-ARB-07: a National ID is 10 (smart card), 13 or 17 digits
                if not (nid.isdigit() and len(nid) in (10, 13, 17)):
                    raise UserError(
                        "Customer NID %r is not a National ID (10, 13 or 17 digits) — "
                        "FR-ARB-026" % nid
                    )
            role = METHOD_ROLE.get(rec.method)
            account = rec._fix_debit_account(role) if role else None
            if not account:
                if role:
                    where = "cd_billing_engine.account_code.%s" % role
                    if role in AR_ROLE_FALLBACK_PARAMS:
                        where += " (or %s)" % AR_ROLE_FALLBACK_PARAMS[role]
                    raise UserError(
                        "Confirm refused: no GL account for method '%s' (role '%s') — "
                        "configure the chart or %s. "
                        "Refusing rather than posting untracked money" % (rec.method, role, where)
                    )
                raise UserError(
                    "Confirm refused: internal adjustments need an explicit clearing account"
                )
            # The chart may require the branch dimension on the cash/channel
            # account (COA-03). Resolve a real branch before posting: the
            # receipt's own, else the branch of the customer's latest issued
            # invoice in THIS company — never a branch from another company.
            if not rec.branch_id:
                invoice_branch = (
                    rec.env["fix.ar.invoice"]
                    .search(
                        [
                            ("customer_id", "=", rec.customer_id.id),
                            ("company_id", "=", rec.company_id.id),
                            ("branch_id", "!=", False),
                        ],
                        order="invoice_date desc, id desc",
                        limit=1,
                    )
                    .branch_id
                )
                if invoice_branch:
                    rec.write({"branch_id": invoice_branch.id})
            ar = _ar_account(rec.env, rec.company_id, "ar")
            note = None
            move = None
            # D5 (round-2 journeys): a bank transfer posts on the RECEIVING bank
            # journal, not the general one, so the bank's own book, statement
            # and reconciliation carry it; other methods keep the AR journal
            bank_journal = None
            if role == "bank":
                landed = rec._fix_receiving_bank_journal()
                if landed and landed.default_account_id == account:
                    bank_journal = landed
            if ar:
                try:
                    move, note = _post_ar_move(
                        rec.env,
                        rec.company_id,
                        rec.receipt_date,
                        "RCT %s — %s (%s)" % (rec.name, rec.customer_id.name, rec.method),
                        [
                            (account.id, "Receipt via %s" % rec.method, rec.amount, 0.0, False),
                            (ar.id, "AR applied", 0.0, rec.amount, rec.customer_id.id),
                        ],
                        {
                            0: rec.env["fix.ar.invoice"]._ar_posting_dims(rec.branch_id.id),
                            1: rec.env["fix.ar.invoice"]._ar_posting_dims(rec.branch_id.id),
                        },
                        source="receipt",
                        journal=bank_journal,
                    )
                except UserError as exc:
                    msg = str(exc)
                    if "branch" in msg.lower() and "dimension" in msg.lower():
                        raise UserError(
                            "Set the Branch on receipt %s before confirming — the GL account "
                            "'%s' requires the branch dimension (COA-03)."
                            % (rec.name, account.display_name)
                        ) from exc
                    raise
            else:
                note = "GL not posted: AR control account unconfigured"
            rec._guarded().write(
                {
                    "state": "confirmed",
                    "account_id": account.id,
                    "posted_move_id": move.id if move else False,
                    "gl_note": note or False,
                }
            )
            publish(
                rec.env,
                "receipt.captured",
                "fix.ar.receipt",
                rec.id,
                {
                    "receipt": rec.name,
                    "customer_id": rec.customer_id.id,
                    "amount": rec.amount,
                    "method": rec.method,
                },
            )

    def action_reverse(self, reason):
        """FR-ARB-027: reversal with reason — only receipts with nothing
        applied (un-allocate first); posts the mirror move."""
        require_role(self.env, GROUP_ACCOUNTANT, "Reversing a receipt")
        for rec in self:
            if rec.state != "confirmed":
                raise UserError("Only confirmed receipts can be reversed")
            if rec.unapplied_amount < rec.amount - 0.005:
                raise UserError("Receipt has allocations — remove them before reversing")
            if not (reason or "").strip():
                raise UserError("A reversal reason is required (FR-ARB-027)")
            note, mirror = None, None
            if rec.posted_move_id:
                ar = _ar_account(rec.env, rec.company_id, "ar")
                if ar:
                    mirror, note = _post_ar_move(
                        rec.env,
                        rec.company_id,
                        # X5-10: the Dhaka business day, not UTC "today"
                        _dhaka_today(),
                        "REVERSAL: RCT %s — %s" % (rec.name, reason),
                        [
                            (
                                rec.account_id.id,
                                "Reversal of %s" % rec.name,
                                0.0,
                                rec.amount,
                                False,
                            ),
                            (ar.id, "AR reinstated", rec.amount, 0.0, rec.customer_id.id),
                        ],
                        {
                            0: rec.env["fix.ar.invoice"]._ar_posting_dims(rec.branch_id.id),
                            1: rec.env["fix.ar.invoice"]._ar_posting_dims(rec.branch_id.id),
                        },
                        source="receipt",
                        # the mirror sits on the journal the receipt posted on
                        journal=rec.posted_move_id.journal_id or None,
                    )
            rec._guarded().write(
                {
                    "state": "reversed",
                    "reversal_reason": reason[:500],
                    "reversed_date": mirror.date if mirror else _dhaka_today(),
                    "gl_note": note or rec.gl_note,
                }
            )

    @api.model
    def action_auto_match(self):
        """FR-ARB-021: scored proposals for the allocation console — never
        auto-committed. Scores: reference hit 0.99, exact amount 0.95,
        ±2% tolerance 0.75; everything else stays in the exception queue."""
        Invoice = self.env["fix.ar.invoice"]
        proposals = []
        receipts = self.search([("state", "=", "confirmed")]).filtered(
            lambda r: r.unapplied_amount > 0.005
        )
        for receipt in receipts:
            open_invoices = Invoice.search(
                [("customer_id", "=", receipt.customer_id.id), ("state", "=", "issued")],
                order="invoice_date asc",
            ).filtered(lambda inv: inv.amount_residual > 0.005)
            for inv in open_invoices:
                score = 0.0
                ref = (receipt.reference or "").strip()
                if ref and (ref in (inv.name or "") or ref in (inv.mushak_id.mushak_no or "")):
                    score = 0.99
                elif abs(receipt.unapplied_amount - inv.amount_residual) < 0.005:
                    score = 0.95
                elif (
                    inv.amount_residual
                    and (abs(receipt.unapplied_amount - inv.amount_residual) / inv.amount_residual)
                    <= 0.02
                ):
                    score = 0.75
                if score:
                    proposals.append(
                        {
                            "receipt_id": receipt.id,
                            "receipt": receipt.name,
                            "invoice_id": inv.id,
                            "invoice": inv.name,
                            "customer": receipt.customer_id.name,
                            "amount": min(receipt.unapplied_amount, inv.amount_residual),
                            "score": score,
                        }
                    )
        proposals.sort(key=lambda p: -p["score"])
        return proposals


class FixArReceiptUnapplied(models.Model):
    """BRU-ARB-22 / AUT-ARB-20: unapplied receipts are aged and escalated."""

    _inherit = "fix.ar.receipt"

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {"unapplied_escalated_at"}

    @api.model
    def _cron_escalate_unapplied(self):
        """Daily: flag each confirmed receipt with money unapplied past the
        configured age, once, with a to-do for the Accounting Administrators.
        Moves no money and posts nothing. Returns how many were escalated."""
        days = float_param(self.env, PARAM_UNAPPLIED_DAYS, DEFAULT_UNAPPLIED_DAYS)
        cutoff = fields.Date.context_today(self) - timedelta(days=int(days))
        rows = self.sudo().search(
            [
                ("state", "=", "confirmed"),
                ("unapplied_amount", ">", 0.005),
                ("receipt_date", "<=", cutoff),
                ("unapplied_escalated_at", "=", False),
            ]
        )
        group = self.env.ref(GROUP_ADMINISTRATOR, raise_if_not_found=False)
        holders = group.sudo().all_user_ids.filtered("active") if group else self.env["res.users"]
        for receipt in rows:
            receipt._guarded().write({"unapplied_escalated_at": fields.Datetime.now()})
            body = (
                "Receipt %s: BDT %.2f of %s from %s is still unapplied after %s day(s) "
                "(BRU-ARB-22): apply it to the customer's open invoices or refund it. It is not "
                "netted against other balances."
                % (
                    receipt.name,
                    receipt.unapplied_amount,
                    receipt.method,
                    receipt.customer_id.display_name,
                    (fields.Date.context_today(self) - receipt.receipt_date).days,
                )
            )
            receipt.message_post(body=body)
            for user in holders.filtered(lambda u, r=receipt: r.company_id in u.company_ids)[:1]:
                receipt.activity_schedule(
                    "mail.mail_activity_data_todo",
                    summary="Unapplied receipt %s" % receipt.name,
                    note=body,
                    user_id=user.id,
                )
        return len(rows)


class FixArAllocation(models.Model):
    """Open-item accounting: applying (part of) a receipt to a specific
    invoice (FR-ARB-022/023/025). Full application flips the invoice to
    paid WITH evidence — the path action_register_paid never had."""

    _name = "fix.ar.allocation"
    _description = "AR Receipt Allocation"
    _order = "allocated_at desc, id desc"
    _rec_name = "receipt_id"

    company_id = fields.Many2one(
        "res.company", required=True, index=True, default=lambda self: self.env.company
    )
    operating_unit_id = fields.Many2one("operating.unit", string="Operating Unit", index=True)
    receipt_id = fields.Many2one("fix.ar.receipt", required=True, ondelete="restrict", index=True)
    invoice_id = fields.Many2one("fix.ar.invoice", required=True, ondelete="restrict", index=True)
    currency_id = fields.Many2one(related="invoice_id.currency_id")
    amount = fields.Monetary(currency_field="currency_id", required=True)
    allocated_at = fields.Datetime(default=fields.Datetime.now, required=True)
    allocated_by = fields.Many2one("res.users", default=lambda self: self.env.user)

    def _fix_effective_date(self):
        """Round-2 N2: the day this application took effect in the sub-ledger:
        the Dhaka day it was made, never before its receipt or its invoice.
        The invoice residual and the receipt's unapplied amount both read it,
        so a past AR proof splits the same money the same way on both sides."""
        self.ensure_one()
        from .fix_billing_engine import dhaka_date

        days = [dhaka_date(self.allocated_at), self.receipt_id.receipt_date]
        days.append(self.invoice_id.invoice_date)
        return max(d for d in days if d)

    @api.model
    def _fix_check_totals(self, receipts, invoices):
        """A08 M20-4: checked on the RESULT, after every row of the call is in
        place (a per-row check let one 11,500 receipt pay two 11,500 invoices
        in one create, and a write raised an allocation past its receipt)."""
        for receipt in receipts:
            allocated = sum(receipt.allocation_ids.mapped("amount"))
            if allocated > receipt.amount + 0.005:
                raise UserError(
                    "Receipt %s of %.2f would be allocated %.2f: an allocation never exceeds "
                    "what the receipt has unapplied." % (receipt.name, receipt.amount, allocated)
                )
        for invoice in invoices:
            if invoice._raw_residual() < -0.005:
                raise UserError(
                    "Invoice %s would be over-settled by %.2f: an allocation never exceeds the "
                    "invoice residual." % (invoice.name, -invoice._raw_residual())
                )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            receipt = self.env["fix.ar.receipt"].browse(vals.get("receipt_id"))
            invoice = self.env["fix.ar.invoice"].browse(vals.get("invoice_id"))
            if receipt.state != "confirmed":
                raise UserError("Only confirmed receipts can be allocated")
            if invoice.state != "issued":
                raise UserError(
                    "Payments are rejected against %s invoices (FR-ARB-025)"
                    % (invoice.state or "non-issued")
                )
            # one customer = one commercial partner: a company's receipt pays
            # the invoice raised on its contact person (A02 ERP review)
            if (
                receipt.customer_id.commercial_partner_id
                != invoice.customer_id.commercial_partner_id
            ):
                raise UserError(
                    "Cross-customer allocation refused — receipt %s vs invoice %s"
                    % (receipt.name, invoice.name)
                )
            if vals.get("amount", 0) <= 0:
                raise UserError("Allocation amount must be positive")
            if vals.get("amount", 0) > receipt.unapplied_amount + 0.005:
                raise UserError(
                    "Allocation %s exceeds receipt %s unapplied %s"
                    % (vals.get("amount"), receipt.name, receipt.unapplied_amount)
                )
            if vals.get("amount", 0) > invoice.amount_residual + 0.005:
                raise UserError(
                    "Allocation %s exceeds invoice %s residual %s"
                    % (vals.get("amount"), invoice.name, invoice.amount_residual)
                )
            vals["company_id"] = vals.get("company_id") or receipt.company_id.id
            vals["operating_unit_id"] = (
                vals.get("operating_unit_id") or receipt.operating_unit_id.id
            )
            if not self.env.su:
                vals["allocated_by"] = self.env.uid
        allocations = super().create(vals_list)
        allocations.invalidate_recordset()
        self._fix_check_totals(allocations.receipt_id, allocations.invoice_id)
        allocations._fix_flip_paid()
        return allocations

    def _fix_flip_paid(self):
        # the evidence-bearing paid transition: fully applied => paid
        for invoice in self.invoice_id:
            if invoice.state == "issued" and invoice.amount_residual <= 0.005:
                receipt_refs = ", ".join(invoice.allocation_ids.mapped("receipt_id.name"))
                invoice._guarded().write({"state": "paid", "paid_date": _dhaka_today()})
                publish(
                    invoice.env,
                    "invoice.paid",
                    "fix.ar.invoice",
                    invoice.id,
                    {
                        "invoice": invoice.name,
                        "mushak_no": invoice.mushak_id.mushak_no,
                        "total_payable": invoice.total_payable,
                        "evidence": "receipts %s" % receipt_refs,
                    },
                )

    def write(self, vals):
        if not self.env.su:
            if {"receipt_id", "invoice_id", "company_id", "allocated_by", "allocated_at"} & set(
                vals
            ):
                raise UserError(
                    "An allocation applies one receipt to one invoice; remove it and allocate "
                    "again rather than re-pointing it."
                )
            if "amount" in vals and (vals.get("amount") or 0.0) <= 0:
                raise UserError("Allocation amount must be positive")
        receipts_before = self.receipt_id
        invoices_before = self.invoice_id
        result = super().write(vals)
        if "amount" in vals:
            self.invalidate_recordset()
            self._fix_check_totals(receipts_before | self.receipt_id, invoices_before)
            paid_short = self.invoice_id.filtered(
                lambda i: i.state == "paid" and i.amount_residual > 0.005
            )
            if paid_short:
                raise UserError(
                    "Invoice %s is paid on this allocation; reduce it only by reversing the "
                    "payment, not by editing the evidence." % ", ".join(paid_short.mapped("name"))
                )
            self._fix_flip_paid()
        return result

    def unlink(self):
        for rec in self:
            if rec.invoice_id.state == "paid":
                raise UserError(
                    "Invoice %s is paid on this allocation — reverse via credit note "
                    "or write-off, not by deleting evidence" % rec.invoice_id.name
                )
        return super().unlink()


# ---------------------------------------------------------------------------
# A5 — credit control (FR-ARB-030/031)
# ---------------------------------------------------------------------------
class ResPartner(models.Model):
    """M20-F1 (A08 audit, Nov 2026): the stored credit exposure must follow
    the AR lifecycle, so the partner carries the invoice inverse the
    @api.depends path of fix.credit.profile._compute_exposure needs — an
    issue, a receipt allocation, a credit note or a write-off moves the
    customer's exposure the moment it moves the invoice."""

    _inherit = "res.partner"

    fix_ar_invoice_ids = fields.One2many("fix.ar.invoice", "customer_id", string="AR Invoices")


class FixCreditProfile(models.Model):
    """Per-customer credit terms, limits and holds (FR-ARB-030). A hold
    blocks new invoice generation for the customer; blocking M01/M08 order
    intake is a cross-module change labelled porting phase."""

    _name = "fix.credit.profile"
    _description = "Customer Credit Profile"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    company_id = fields.Many2one(
        "res.company", required=True, index=True, default=lambda self: self.env.company
    )
    customer_id = fields.Many2one(
        "res.partner", string="Customer", required=True, index=True, ondelete="restrict"
    )
    currency_id = fields.Many2one(
        "res.currency", required=True, default=lambda self: self.env.ref("base.BDT")
    )
    credit_limit = fields.Monetary(currency_field="currency_id", default=0.0)
    payment_terms_days = fields.Integer(
        default=30, required=True, help="Days from invoice to due date (kills hardcoded net-30)"
    )
    credit_hold = fields.Boolean(tracking=True)
    hold_reason = fields.Char(tracking=True)
    hold_by = fields.Many2one("res.users", string="Hold Changed By", readonly=True, copy=False)
    hold_date = fields.Datetime(string="Hold Changed On", readonly=True, copy=False)
    exposure = fields.Monetary(
        compute="_compute_exposure",
        store=True,
        currency_field="currency_id",
        help="Open issued residuals of the commercial partner and its contacts, plus the "
        "legacy take-on still open on the AR control (an opening balance is owed like an "
        "invoice — the same basis the ageing snapshot carries). Confirmed-but-unapplied "
        "receipts never net here (receipts already reduced AR at confirm).",
    )
    over_limit = fields.Boolean(compute="_compute_exposure", store=True)

    _customer_unique = models.Constraint(
        "UNIQUE (customer_id, company_id)", "One credit profile per customer per company"
    )

    @api.depends(
        "credit_limit",
        "customer_id",
        # M20-F1: the stored exposure follows the AR lifecycle — the invoice
        # inverse on the partner (and on the commercial partner's contacts,
        # which the exposure also counts) trips the recompute on issue, on
        # receipt allocation, and on every settlement that moves the residual
        # (credit note, VDS/TDS, write-off) or the state.
        "customer_id.fix_ar_invoice_ids.state",
        "customer_id.fix_ar_invoice_ids.amount_residual",
        "customer_id.child_ids.fix_ar_invoice_ids.state",
        "customer_id.child_ids.fix_ar_invoice_ids.amount_residual",
    )
    def _compute_exposure(self):
        Invoice = self.env["fix.ar.invoice"].sudo()
        takeon_by_company = {}
        for rec in self:
            commercial = rec.customer_id.commercial_partner_id or rec.customer_id
            open_residuals = Invoice.search(
                [
                    ("customer_id", "child_of", commercial.id),
                    ("state", "=", "issued"),
                    ("company_id", "=", rec.company_id.id),
                ]
            )
            invoices_open = sum(open_residuals.mapped("amount_residual"))
            # The legacy take-on still open on the AR control is part of the
            # customer's balance (the estate rule the ageing snapshot already
            # applies). It is GL data read as superuser by open_takeon_balances;
            # the exposure is a stored control measure, so it is complete for
            # every reader — never shaped by who happened to trigger the
            # recompute. The take-on still moves only the GL, so the stored
            # figure refreshes on the next AR event or profile change; the
            # invoicing gate reads it live (fix_billing_engine
            # _credit_exposure_now) and never trusts this cache.
            if rec.company_id.id not in takeon_by_company:
                takeon_by_company[rec.company_id.id] = takeon_ar_opening(self.env, rec.company_id)
            opening = takeon_by_company[rec.company_id.id].get(commercial.id)
            takeon_open = (
                opening["residual"] if opening and abs(opening["residual"]) > 0.005 else 0.0
            )
            rec.exposure = round(invoices_open + takeon_open, 2)
            rec.over_limit = bool(rec.credit_limit) and rec.exposure > rec.credit_limit + 0.005

    HOLD_STAMPS = ("hold_by", "hold_date", "hold_placed_by_id")

    hold_placed_by_id = fields.Many2one(
        "res.users", string="Hold Placed By", readonly=True, copy=False
    )

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                if set(self.HOLD_STAMPS) & {k for k, v in vals.items() if v}:
                    raise UserError("Hold stamps are set by placing or releasing the hold.")
                if vals.get("credit_hold"):
                    vals["hold_placed_by_id"] = self.env.uid
                    vals["hold_by"] = self.env.uid
                    vals["hold_date"] = fields.Datetime.now()
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su and self.env.context.get("fix_credit_hold_toggle") is not _HOLD_TOKEN:
            if set(self.HOLD_STAMPS) & set(vals):
                raise UserError("Hold stamps are set by placing or releasing the hold.")
            if "credit_hold" in vals:
                if not vals["credit_hold"] and self.filtered("credit_hold"):
                    raise UserError(
                        "A credit hold is released only by an Accounting Administrator through "
                        "Release Hold (BRU-ARB-14), never by editing the profile."
                    )
                if vals["credit_hold"] and self.filtered(lambda r: not r.credit_hold):
                    vals = dict(
                        vals,
                        hold_placed_by_id=self.env.uid,
                        hold_by=self.env.uid,
                        hold_date=fields.Datetime.now(),
                    )
        return super().write(vals)

    def action_toggle_hold(self, reason=None):
        """Place or release a credit hold (FR-ARB-031). Placing one records
        the reason (the given one, the one already typed on the profile, or
        an explicit manual-hold note naming the user); both directions are
        stamped with who and when and logged in the chatter.

        A08 M20-12 (BRU-ARB-14): RELEASING needs a role senior to the one that
        raises the commitment — the Accounting Administrator — and never the
        person who placed the hold."""
        now = fields.Datetime.now()
        for rec in self:
            rec = rec.with_context(fix_credit_hold_toggle=_HOLD_TOKEN)
            if rec.credit_hold:
                if not self.env.su:
                    require_role(self.env, GROUP_ADMINISTRATOR, "Releasing a credit hold")
                    if rec.hold_placed_by_id == self.env.user:
                        raise UserError(
                            "Segregation of duties: you placed the hold on %s; another "
                            "Accounting Administrator releases it." % rec.customer_id.name
                        )
                rec.write(
                    {
                        "credit_hold": False,
                        "hold_reason": False,
                        "hold_by": self.env.user.id,
                        "hold_date": now,
                    }
                )
                rec.message_post(body="Credit hold released by %s" % self.env.user.name)
            else:
                why = (reason or rec.hold_reason or "").strip() or (
                    "Manual hold placed by %s" % self.env.user.name
                )
                require_role(self.env, GROUP_ACCOUNTANT, "Placing a credit hold")
                rec.write(
                    {
                        "credit_hold": True,
                        "hold_reason": why,
                        "hold_by": self.env.user.id,
                        "hold_date": now,
                        "hold_placed_by_id": self.env.user.id,
                    }
                )
                rec.message_post(body="Credit hold placed: %s" % why)


# ---------------------------------------------------------------------------
# A6 — disputes (FR-ARB-036)
# ---------------------------------------------------------------------------
DISPUTE_OUTCOMES = [
    ("upheld_credit", "Upheld — credit note issued"),
    ("partially_upheld", "Partially upheld"),
    ("rejected", "Rejected — invoice stands"),
    ("withdrawn", "Withdrawn by the customer"),
    ("payment_plan", "Settled by payment plan"),
]


class FixArDispute(models.Model):
    """A disputed amount on an invoice. An OPEN dispute suspends dunning for
    the disputed amount only — the undisputed remainder keeps dunning
    (FR-ARB-036)."""

    _name = "fix.ar.dispute"
    _description = "AR Dispute"
    _inherit = ["mail.thread", "mail.activity.mixin", "fix.guarded.mixin"]
    _order = "create_date desc"

    company_id = fields.Many2one(
        "res.company", required=True, index=True, default=lambda self: self.env.company
    )
    operating_unit_id = fields.Many2one("operating.unit", string="Operating Unit", index=True)
    invoice_id = fields.Many2one("fix.ar.invoice", required=True, ondelete="cascade", index=True)
    name = fields.Char(compute="_compute_name", string="Dispute")
    currency_id = fields.Many2one(related="invoice_id.currency_id")
    amount_disputed = fields.Monetary(currency_field="currency_id", required=True)
    reason = fields.Char(required=True)
    state = fields.Selection(
        [("open", "Open"), ("resolved", "Resolved")], default="open", required=True, tracking=True
    )
    resolution_note = fields.Char()
    outcome_code = fields.Selection(
        DISPUTE_OUTCOMES,
        string="Outcome",
        readonly=True,
        copy=False,
        help="BRU-ARB-17: a dispute closes with an outcome code.",
    )
    resolved_by = fields.Many2one("res.users", readonly=True)
    resolved_at = fields.Datetime(readonly=True)

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {
            "state",
            "outcome_code",
            "resolved_by",
            "resolved_at",
            "resolution_note",
        }

    def _fix_form_locked_fields(self) -> set:
        locked = super()._fix_form_locked_fields()
        if self and any(r.state != "open" for r in self):
            locked |= {"invoice_id", "amount_disputed", "reason"}
        return locked

    @api.model
    def _fix_check_cap(self, invoices):
        """A08 M20-10: the open disputes of an invoice never exceed what is
        still open on it (23,000 was disputed on an 11,500 invoice)."""
        for invoice in invoices:
            disputed = sum(
                self.search([("invoice_id", "=", invoice.id), ("state", "=", "open")]).mapped(
                    "amount_disputed"
                )
            )
            if disputed > invoice.amount_residual + 0.005:
                raise UserError(
                    "Open disputes on invoice %s would total %.2f, above its open amount %.2f."
                    % (invoice.name, disputed, invoice.amount_residual)
                )

    def write(self, vals):
        if not self._fix_guard_open():
            touched = {"invoice_id", "amount_disputed", "reason"} & set(vals)
            if touched and self.filtered(lambda r: r.state != "open"):
                raise UserError("A resolved dispute is closed evidence and is not edited.")
            if "amount_disputed" in vals and (vals.get("amount_disputed") or 0.0) <= 0:
                raise UserError("Disputed amount must be positive")
        before = self.invoice_id
        result = super().write(vals)
        if {"amount_disputed", "invoice_id"} & set(vals):
            self._fix_check_cap(before | self.invoice_id)
        return result

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            invoice = self.env["fix.ar.invoice"].browse(vals.get("invoice_id"))
            if invoice.state not in ("issued", "paid"):
                raise UserError("Disputes apply to issued/paid invoices only")
            if vals.get("amount_disputed", 0) <= 0:
                raise UserError("Disputed amount must be positive")
            if vals.get("amount_disputed", 0) > invoice.total_payable + 0.005:
                raise UserError("Disputed amount exceeds the invoice total")
            vals["company_id"] = vals.get("company_id") or invoice.company_id.id
            vals["operating_unit_id"] = (
                vals.get("operating_unit_id") or invoice.operating_unit_id.id
            )
        disputes = super().create(vals_list)
        self._fix_check_cap(disputes.invoice_id)
        return disputes

    def action_resolve(self, note="", outcome_code=None):
        """BRU-ARB-17: close with an outcome code and a note, decided by an
        accountant other than the one who raised the dispute."""
        require_role(self.env, GROUP_ACCOUNTANT, "Resolving a dispute")
        if outcome_code not in dict(DISPUTE_OUTCOMES):
            raise UserError(
                "A dispute closes with an outcome code (BRU-ARB-17): one of %s"
                % ", ".join(dict(DISPUTE_OUTCOMES))
            )
        if not (note or "").strip():
            raise UserError("Record the resolution (what was decided and why)")
        for rec in self:
            if rec.state != "open":
                continue
            if not self.env.su and rec.create_uid == self.env.user:
                raise UserError(
                    "Segregation of duties: you raised dispute %s; another person resolves it."
                    % rec.display_name
                )
            rec._guarded().write(
                {
                    "state": "resolved",
                    "outcome_code": outcome_code,
                    "resolution_note": (note or "")[:500],
                    "resolved_by": rec.env.user.id,
                    "resolved_at": fields.Datetime.now(),
                }
            )

    @api.depends("invoice_id.name")
    def _compute_name(self):
        for rec in self:
            rec.name = "Dispute #%s / %s" % (rec.id or "new", rec.invoice_id.name or "")

    # One button per outcome (BRU-ARB-17): the code is chosen, never typed.
    def action_resolve_upheld_credit(self, note=""):
        return self.action_resolve(note, outcome_code="upheld_credit")

    def action_resolve_partially_upheld(self, note=""):
        return self.action_resolve(note, outcome_code="partially_upheld")

    def action_resolve_rejected(self, note=""):
        return self.action_resolve(note, outcome_code="rejected")

    def action_resolve_withdrawn(self, note=""):
        return self.action_resolve(note, outcome_code="withdrawn")

    def action_resolve_payment_plan(self, note=""):
        return self.action_resolve(note, outcome_code="payment_plan")


# ---------------------------------------------------------------------------
# A7 — ageing snapshots (FR-ARB-029, the D365 point-in-time pattern)
# ---------------------------------------------------------------------------
class FixArAgingSnapshot(models.Model):
    """An immutable point-in-time AR ageing capture (FR-ARB-029). After
    capture the snapshot refuses writes/deletes — it is audit evidence, like
    M19's posting log."""

    _name = "fix.ar.aging.snapshot"
    _description = "AR Ageing Snapshot"
    _order = "as_of_date desc, id desc"

    company_id = fields.Many2one(
        "res.company", required=True, index=True, default=lambda self: self.env.company
    )
    as_of_date = fields.Date(required=True, default=lambda self: _dhaka_today())
    state = fields.Selection(
        [("draft", "Draft"), ("captured", "Captured")], default="draft", required=True
    )
    captured_at = fields.Datetime(readonly=True)
    captured_by = fields.Many2one("res.users", readonly=True)
    line_ids = fields.One2many("fix.ar.aging.line", "snapshot_id", string="Customer Buckets")
    total_open = fields.Monetary(
        compute="_compute_totals", currency_field="currency_id", store=True
    )
    currency_id = fields.Many2one(
        "res.currency", required=True, default=lambda self: self.env.ref("base.BDT")
    )

    BUCKETS = ["current", "d1_30", "d31_60", "d61_90", "d90_plus", "takeon"]

    @api.depends(
        "line_ids.current",
        "line_ids.d1_30",
        "line_ids.d31_60",
        "line_ids.d61_90",
        "line_ids.d90_plus",
        "line_ids.takeon",
    )
    def _compute_totals(self):
        for rec in self:
            rec.total_open = sum(
                sum(getattr(line, b) for b in self.BUCKETS) for line in rec.line_ids
            )

    @api.model
    def _cron_monthly_snapshot(self):
        """Month-end AR ageing evidence (FR-ARB-029): one captured snapshot
        per company, as of the last day of the previous Asia/Dhaka month.

        The monthly ir.cron (cd_billing_engine.ir_cron_ar_aging_snapshot, a
        noupdate record already live on fix_real / fix_dev) called this
        method, which no longer existed: every run failed and no month-end
        ageing was ever kept (found by the A07 wiring check, 21 Nov 2026).
        A month already captured is not captured twice."""
        today = fields.Date.context_today(self.with_context(tz="Asia/Dhaka"))
        as_of = today.replace(day=1) - timedelta(days=1)
        made = self.browse()
        for company in self.env["res.company"].sudo().search([]):
            Snap = self.sudo().with_company(company)
            if Snap.search_count(
                [
                    ("company_id", "=", company.id),
                    ("as_of_date", "=", as_of),
                    ("state", "=", "captured"),
                ]
            ):
                continue
            snap = Snap.create({"company_id": company.id, "as_of_date": as_of})
            snap.action_capture(as_of=as_of)
            made |= snap
        return made

    def action_capture(self, as_of=None):
        """Capture per-customer buckets of the whole AR sub-ledger as of
        `as_of` (backdated ageing supported, the D365 pattern): open invoices
        aged from the invoice date after terms, credit balances and unapplied
        receipts (negative), and the legacy take-on aged from its legacy due
        date, or in the Take-on bucket where it carries none (D11)."""
        for rec in self:
            if rec.state == "captured":
                raise UserError("Snapshot already captured — take a new one instead")
            on = fields.Date.to_date(as_of or rec.as_of_date or _dhaka_today())
            rec.write({"as_of_date": on})
            # ERP readiness D3/D11: the whole AR sub-ledger (invoices at
            # their raw residual, unapplied receipts, take-on by due date or
            # in its own bucket), so the snapshot total equals the AR control.
            per_customer = {
                cid: amounts
                for cid, amounts in ar_ageing_by_customer(self.env, rec.company_id, on).items()
                if cid and any(abs(v) > 0.005 for v in amounts.values())
            }
            rec.line_ids = [
                (
                    0,
                    0,
                    dict({"customer_id": customer_id}, **amounts),
                )
                for customer_id, amounts in per_customer.items()
            ]
            rec.write(
                {
                    "state": "captured",
                    "captured_at": fields.Datetime.now(),
                    "captured_by": rec.env.user.id,
                }
            )

    def write(self, vals):
        for rec in self:
            if (
                rec.state == "captured"
                and not rec.env.context.get("force_edit")
                and any(k not in ("captured_at",) for k in vals)
            ):
                raise UserError(
                    "Captured ageing snapshots are immutable audit evidence (FR-ARB-029)"
                )
        return super().write(vals)

    def unlink(self):
        for rec in self:
            if rec.state == "captured" and not rec.env.context.get("force_edit"):
                raise UserError(
                    "Captured ageing snapshots are immutable audit evidence (FR-ARB-029)"
                )
        return super().unlink()


class FixArAgingLine(models.Model):
    _name = "fix.ar.aging.line"
    _description = "AR Ageing Snapshot Line"
    _order = "snapshot_id desc, id desc"

    snapshot_id = fields.Many2one("fix.ar.aging.snapshot", required=True, ondelete="cascade")
    company_id = fields.Many2one(
        "res.company", required=True, index=True, default=lambda self: self.env.company
    )
    customer_id = fields.Many2one("res.partner", required=True, ondelete="restrict")
    currency_id = fields.Many2one(
        "res.currency", required=True, default=lambda self: self.env.ref("base.BDT")
    )
    current = fields.Monetary(currency_field="currency_id", default=0.0)
    d1_30 = fields.Monetary(currency_field="currency_id", default=0.0)
    d31_60 = fields.Monetary(currency_field="currency_id", default=0.0)
    d61_90 = fields.Monetary(currency_field="currency_id", default=0.0)
    d90_plus = fields.Monetary(currency_field="currency_id", default=0.0)
    # ERP readiness D11: take-on balances carried with no legacy due date
    takeon = fields.Monetary(
        string="Take-on (age unknown)", currency_field="currency_id", default=0.0
    )


# ---------------------------------------------------------------------------
# A8 — payment links (FR-ARB-015; gateway integration is porting phase)
# ---------------------------------------------------------------------------
class FixArPaymentLink(models.Model):
    """A single-use payment link token for an invoice. Generation only —
    the bKash/Nagad/SSLCommerz checkout URL is porting phase (never
    fabricated)."""

    _name = "fix.ar.payment.link"
    _description = "AR Payment Link"
    _inherit = ["fix.guarded.mixin"]
    _order = "create_date desc"

    company_id = fields.Many2one(
        "res.company", required=True, index=True, default=lambda self: self.env.company
    )
    invoice_id = fields.Many2one("fix.ar.invoice", required=True, ondelete="cascade", index=True)
    currency_id = fields.Many2one(related="invoice_id.currency_id")
    amount = fields.Monetary(
        currency_field="currency_id",
        readonly=True,
        help="What the link collects: the invoice residual when the link is made "
        "(A08 M20-14: it asked the invoice total).",
    )
    token = fields.Char(
        default=lambda self: uuid.uuid4().hex, required=True, copy=False, index=True
    )
    expires_at = fields.Datetime(
        required=True,
        default=lambda self: fields.Datetime.now() + timedelta(hours=self._link_hours()),
    )
    state = fields.Selection(
        [("new", "New"), ("used", "Used"), ("expired", "Expired")],
        default="new",
        required=True,
    )
    used_at = fields.Datetime(readonly=True)
    gateway_note = fields.Char(
        default="Token only — bKash/Nagad/SSLCommerz checkout is porting phase"
    )

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {"amount", "state", "used_at"}

    @api.model
    def _link_hours(self) -> float:
        return float_param(self.env, PARAM_LINK_HOURS, DEFAULT_LINK_HOURS)

    @api.model_create_multi
    def create(self, vals_list):
        now = fields.Datetime.now()
        limit = now + timedelta(hours=self._link_hours())
        for vals in vals_list:
            invoice = self.env["fix.ar.invoice"].browse(vals.get("invoice_id"))
            if invoice.state != "issued":
                raise UserError("Payment links attach to issued invoices only")
            if invoice.amount_residual <= 0.005:
                raise UserError("Invoice %s has nothing outstanding to collect" % invoice.name)
            expires = (
                fields.Datetime.to_datetime(vals["expires_at"]) if vals.get("expires_at") else limit
            )
            if expires <= now or expires > limit + timedelta(minutes=1):
                raise UserError(
                    "A payment link expires within %g hours of issue (%s)."
                    % (self._link_hours(), PARAM_LINK_HOURS)
                )
            existing = self.search(
                [("invoice_id", "=", invoice.id), ("state", "=", "new")], limit=1
            )
            if existing:
                raise UserError(
                    "Invoice %s already has an active link (%s)" % (invoice.name, existing.token)
                )
            vals["company_id"] = vals.get("company_id") or invoice.company_id.id
            vals["expires_at"] = expires
        links = super().create(vals_list)
        for link in links:
            link._guarded().write({"amount": link.invoice_id.amount_residual})
        return links

    def write(self, vals):
        if not self._fix_guard_open() and {"invoice_id", "expires_at", "token"} & set(vals):
            raise UserError("A payment link is fixed when made; let it expire and make a new one.")
        return super().write(vals)

    @api.model
    def _cron_expire(self):
        """Expire every new link past its expiry (FR-ARB-015)."""
        due = self.sudo().search(
            [("state", "=", "new"), ("expires_at", "<", fields.Datetime.now())]
        )
        due._guarded().write({"state": "expired"})
        return len(due)

    def is_expired(self) -> bool:
        self.ensure_one()
        return (
            self.state == "new"
            and bool(self.expires_at)
            and self.expires_at < fields.Datetime.now()
        )


# ---------------------------------------------------------------------------
# A8 — computed surfaces: customer statement + revenue leakage (pure functions)
# ---------------------------------------------------------------------------
def compute_customer_statement(env, customer_id, date_from: date, date_to: date) -> dict:
    """An honest open-item statement: opening balance, invoices, credit
    notes and receipts in the window, closing balance. Receipts reduce AR at
    confirm (not at allocation) — that is when the GL moves.

    The customer's legacy take-on (journal MIG on the AR control) is the
    statement's starting point: taken on before the window it is in the
    opening balance; inside the window it is the first line, "Opening
    balance (take-on <date>)". It counts at the amount taken on — receipts
    against it are already the statement's own receipt lines."""
    Invoice = env["fix.ar.invoice"]
    Receipt = env["fix.ar.receipt"]
    CreditNote = env["fix.credit.note"]

    def _invoices(before=None, window=None):
        domain = [
            ("customer_id", "=", customer_id),
            ("state", "in", ["issued", "paid", "credited"]),
        ]
        if before:
            domain.append(("invoice_date", "<", before))
        if window:
            domain += [("invoice_date", ">=", window[0]), ("invoice_date", "<=", window[1])]
        return Invoice.search(domain)

    def _receipts(before=None, window=None):
        domain = [("customer_id", "=", customer_id), ("state", "=", "confirmed")]
        if before:
            domain.append(("receipt_date", "<", before))
        if window:
            domain += [("receipt_date", ">=", window[0]), ("receipt_date", "<=", window[1])]
        return Receipt.search(domain)

    def _credits(before=None, window=None):
        issued = CreditNote.search(
            [("invoice_id.customer_id", "=", customer_id), ("state", "=", "issued")]
        ).filtered(lambda n: n.issued_at)
        result = []
        for note in issued:
            on = note.issued_at.date()
            if (before and on < before) or (window and window[0] <= on <= window[1]):
                result.append(note)
        return result

    from odoo.addons.cd_gl_ext.models.fix_ledger_takeon import TAKEON_JOURNAL_CODE

    takeon_before = 0.0
    takeon_rows = []
    for company in env.companies:
        ar = _ar_account(env, company, "ar")
        if not ar:
            continue
        for line in (
            env["account.move.line"]
            .sudo()
            .search(
                [
                    ("company_id", "=", company.id),
                    ("account_id", "=", ar.id),
                    ("partner_id", "=", customer_id),
                    ("parent_state", "=", "posted"),
                    ("journal_id.code", "=", TAKEON_JOURNAL_CODE),
                    ("date", "<=", date_to),
                ],
                order="date, id",
            )
        ):
            if line.date < date_from:
                takeon_before += line.balance
            else:
                takeon_rows.append(
                    {
                        "date": str(line.date),
                        "kind": "takeon",
                        "ref": line.move_id.name,
                        "detail": takeon_label(line.date),
                        "charge": line.balance,
                    }
                )

    opening = (
        takeon_before
        + sum(i.total_payable for i in _invoices(before=date_from))
        - sum(r.amount for r in _receipts(before=date_from))
        - sum(n.amount for n in _credits(before=date_from))
    )

    # the take-on lines first: on its date the opening balance precedes the day's documents
    rows = list(takeon_rows)
    for inv in _invoices(window=(date_from, date_to)):
        rows.append(
            {
                "date": str(inv.invoice_date),
                "kind": "invoice",
                "ref": inv.name,
                "detail": "Mushak %s" % (inv.mushak_id.mushak_no or "—"),
                "charge": inv.total_payable,
            }
        )
    for note in _credits(window=(date_from, date_to)):
        rows.append(
            {
                "date": str(note.issued_at.date()),
                "kind": "credit",
                "ref": "CN %s" % note.id,
                "detail": note.reason_code,
                "charge": -note.amount,
            }
        )
    for rec in _receipts(window=(date_from, date_to)):
        rows.append(
            {
                "date": str(rec.receipt_date),
                "kind": "receipt",
                "ref": rec.name,
                "detail": rec.method,
                "charge": -rec.amount,
            }
        )
    rows.sort(key=lambda r: r["date"])
    closing = opening + sum(r["charge"] for r in rows)
    return {
        "customer_id": customer_id,
        "date_from": str(date_from),
        "date_to": str(date_to),
        "opening": round(opening, 2),
        "rows": rows,
        "closing": round(closing, 2),
        "basis": "invoices at issue, credit notes at issue, receipts at confirm (GL basis)",
    }


def compute_leakage(env, company_id=None) -> dict:
    """FR-ARB-043/044: delivered-but-unbilled work and aged billable events —
    the two places revenue silently dies. A08 M20-F4: the basis is every
    billable stream, not only closed service orders — due subscription cycles,
    due contract periods and approved-not-invoiced warranty claims are
    reconciled on the same footing (FR-ARB-001/002)."""
    # Local import: fix_billable_streams extends fix.billable.event, which is
    # defined in this module, so it must load after this file.
    from .fix_billable_streams import (
        due_contract_periods,
        due_subscription_periods,
        recoverable_claims,
    )

    Invoice = env["fix.ar.invoice"]
    domain = [("state", "=", "closed")]
    if company_id:
        domain.append(("company_id", "=", company_id))
    closed_orders = env["fix.service.order"].sudo().search(domain)
    invoiced_sources = set(
        Invoice.sudo().search([("source_model", "=", "fix.service.order")]).mapped("source_id")
    )
    unbilled = []
    today = _dhaka_today()
    for order in closed_orders:
        if order.id in invoiced_sources:
            continue
        marker = getattr(order, "closed_date", None) or order.write_date
        age_days = (
            (today - (marker.date() if isinstance(marker, datetime) else marker)).days
            if marker
            else 0
        )
        unbilled.append(
            {
                "order_id": order.id,
                "order": order.name,
                "customer": order.customer_id.name,
                "age_days": age_days,
                "escalation": "60+ days"
                if age_days > 60
                else "30+ days"
                if age_days > 30
                else "recent",
            }
        )
    unbilled.sort(key=lambda r: -r["age_days"])

    # A08 M20-F4: the other revenue streams' delivered-but-unbilled basis.
    # The same candidate scans the queue intake uses, so a period or claim is
    # either queued/invoiced or visible here — never silently absent.
    unbilled_periods = []
    for cand in due_subscription_periods(env) + due_contract_periods(env):
        if company_id and cand["company"].id != company_id:
            continue
        marker = cand["period_start"]
        age_days = (today - marker).days if marker else 0
        unbilled_periods.append(
            {
                "stream": cand["source_type"],
                "source_model": cand["source_model"],
                "source_id": cand["source_id"],
                "company_id": cand["company"].id,
                "operating_unit_id": cand["operating_unit"].id or False,
                "customer_id": cand["customer"].id or False,
                "reference": cand["record"].display_name,
                "customer": cand["customer"].name or "",
                "period_start": str(cand["period_start"]),
                "period_end": str(cand["period_end"] or ""),
                "amount": cand["amount"],
                "age_days": age_days,
                "escalation": "60+ days"
                if age_days > 60
                else "30+ days"
                if age_days > 30
                else "recent",
            }
        )
    unbilled_periods.sort(key=lambda r: -r["age_days"])

    unbilled_claims = []
    for cand in recoverable_claims(env):
        if company_id and cand["company"].id != company_id:
            continue
        marker = cand["period_start"]
        marker = marker.date() if isinstance(marker, datetime) else marker
        age_days = (today - marker).days if marker else 0
        unbilled_claims.append(
            {
                "claim_id": cand["source_id"],
                "claim": cand["record"].claim_no,
                "company_id": cand["company"].id,
                "operating_unit_id": cand["operating_unit"].id or False,
                "customer_id": cand["customer"].id or False,
                "customer": cand["customer"].name or "",
                "amount": cand["amount"],
                "decided_on": str(marker or ""),
                "age_days": age_days,
                "escalation": "60+ days"
                if age_days > 60
                else "30+ days"
                if age_days > 30
                else "recent",
            }
        )
    unbilled_claims.sort(key=lambda r: -r["age_days"])

    events_domain = [("state", "in", ["failed", "skipped"])]
    if company_id:
        events_domain.append(("company_id", "=", company_id))
    failed_events = []
    for ev in env["fix.billable.event"].sudo().search(events_domain):
        failed_events.append(
            {
                "event_id": ev.event_id[:13] + "…",
                "source": "%s/%s" % (ev.source_model, ev.source_id),
                "state": ev.state,
                "attempts": ev.attempts,
                "age_days": ev.age_days,
                "error": (ev.last_error or "")[:120],
            }
        )
    failed_events.sort(key=lambda r: -r["age_days"])
    return {
        "unbilled_closed_orders": unbilled,
        "unbilled_periods": unbilled_periods,
        "unbilled_claims": unbilled_claims,
        "failed_events": failed_events,
        "basis": "closed service orders without an invoice + due subscription/contract "
        "periods without an invoice + recoverable warranty claims not fully invoiced "
        "+ billable events failed/skipped (never silently expired)",
    }
