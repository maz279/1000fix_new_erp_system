# A04 ERP audit, round 3 (30 Nov 2026), stream R3-1: FR-SUB-025 / BRU-SUB-09.
#
# Late usage: a reading that arrives after the billing that should have
# carried it. The cycle charge sweeps every open reading whose period starts
# on or before its end (fix_subscription_ops._fix_bill_usage), so a reading
# whose period had ENDED before such a charge was billed missed it: its
# rating period is closed. The same holds when the reading's period lies in
# an accounting period M19 has closed (the company Global Lock Date).
#
# Before this, such a reading was swept into the next charge with nothing to
# say why, and it was rated ON ITS OWN against the tariff: the included
# allowance was given a second time, so usage over the allowance in the
# closed period was LOST (100 + 30 late on a 50 allowance billed 50, not 80).
# Usage whose subscription had no further cycle (term ended) sat open for
# ever, never billed and never queued.
#
# Now a late reading is:
# - marked late, naming the charge whose billing closed its period, and
#   rated INCREMENTALLY on top of what was already rated for that period and
#   metric (late_base_qty): the allowance is given once, nothing is billed
#   twice and nothing is lost;
# - rated into the next open period (the next planned schedule period, else
#   the next cycle), billed on that period's charge with an explanatory line
#   in the charge composition and on the invoice line;
# - an exception (FR-SUB-030) when there is no open period to rate it into,
#   re-rated once one exists (action_rerate) - never dropped.
# The closed period's charge and invoice are never touched.
from odoo import api, fields, models

from .fix_a04_r2_subscription import _dhaka_date
from .fix_m39_capture import DEAD_STATES
from .fix_subscription import BILLABLE_STATES

LATE_FIELDS = {
    "late",
    "late_closed_charge_id",
    "late_lock_date",
    "late_base_qty",
    "rated_period_start",
    "rated_period_end",
    "late_note",
}


class FixSubscriptionUsageLate(models.Model):
    _inherit = "fix.subscription.usage"

    late = fields.Boolean(
        string="Late (Closed Period)",
        readonly=True,
        copy=False,
        help="FR-SUB-025: the reading arrived after its rating period was closed by a "
        "billing (or an M19 period close); it is rated into the next open period.",
    )
    late_closed_charge_id = fields.Many2one(
        "fix.subscription.charge",
        string="Missed Billing",
        readonly=True,
        copy=False,
        ondelete="set null",
        help="The cycle charge whose billing closed this reading's period.",
    )
    late_lock_date = fields.Date(
        string="Ledger Locked To",
        readonly=True,
        copy=False,
        help="The company Global Lock Date that closed this reading's accounting period.",
    )
    late_base_qty = fields.Float(
        string="Already Rated In Period",
        readonly=True,
        copy=False,
        help="The quantity of the same metric already rated for the closed period: a late "
        "reading is rated on top of it, so the allowance is given once.",
    )
    rated_period_start = fields.Date(string="Rated Into (From)", readonly=True, copy=False)
    rated_period_end = fields.Date(string="Rated Into (To)", readonly=True, copy=False)
    late_note = fields.Char(string="Late Usage Explanation", readonly=True, copy=False)

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | LATE_FIELDS

    # ---- rating ---------------------------------------------------------------
    def _fix_rate_total(self, quantity):
        """(billable quantity, amount) of a period total `quantity` on this
        reading's tariff (its line, else its commitment and overage rate)."""
        self.ensure_one()
        if self.line_id:
            return self.line_id._rate_usage(quantity)
        over = max(0.0, (quantity or 0.0) - (self.committed or 0.0))
        return over, round(over * (self.overage_rate or 0.0), 2)

    @api.depends("late", "late_base_qty")
    def _compute_overage(self):
        late = self.filtered("late")
        for rec in late:
            base = rec.late_base_qty or 0.0
            qty_before, amount_before = rec._fix_rate_total(base)
            qty_after, amount_after = rec._fix_rate_total(base + (rec.quantity or 0.0))
            rec.overage_quantity = max(0.0, qty_after - qty_before)
            rec.overage_charge = round(max(0.0, amount_after - amount_before), 2)
        return super(FixSubscriptionUsageLate, self - late)._compute_overage()

    # ---- closed period ----------------------------------------------------------
    def _fix_closing_charge(self):
        """The first cycle charge that swept this reading's period (it starts
        on or before the charge's end) but was billed after the period had
        ended: the billing this reading missed."""
        self.ensure_one()
        sub = self.subscription_id.sudo()
        missed = sub.charge_ids.filtered(
            lambda c, r=self: c.id != r.charge_id.id
            and c.period_end >= r.period_start
            and c.create_date
            and _dhaka_date(r.env, c.create_date) > r.period_end
        )
        return missed.sorted(lambda c: (c.create_date, c.id))[:1]

    def _fix_lock_date(self):
        self.ensure_one()
        lock = self.subscription_id.sudo().company_id.fiscalyear_lock_date
        return lock if lock and self.period_end <= lock else False

    def _fix_open_period(self):
        """(start, end) of the next period this subscription still bills, or
        (False, False) when it bills nothing more (ended, cancelled, term
        over)."""
        self.ensure_one()
        sub = self.subscription_id.sudo()
        if sub.state in DEAD_STATES:
            return False, False
        schedule = sub._active_schedule() if sub.state in BILLABLE_STATES else False
        period = (
            schedule
            and schedule.period_ids.filtered(lambda p: p.state == "planned").sorted("period_start")[
                :1
            ]
        )
        if period:
            return period.period_start, period.period_end
        start = sub.next_invoice_date
        if not start or not sub.billing_cycle:
            return False, False
        end, _amount = sub._fix_cycle_window(start)
        return (start, end) if end else (False, False)

    def _fix_base_qty(self, charge):
        """What was already rated for this reading's period and metric: the
        readings billed on the charge that closed it, plus earlier late
        readings for the same closed period."""
        self.ensure_one()
        if not charge:
            return 0.0
        metric = (self.metric or "").strip().lower()
        siblings = self.sudo().search(
            [
                ("subscription_id", "=", self.subscription_id.id),
                ("id", "!=", self.id),
                ("state", "in", ("open", "billed")),
                ("period_start", "<=", self.period_end),
                ("period_end", ">=", self.period_start),
                "|",
                ("charge_id", "=", charge.id),
                ("late_closed_charge_id", "=", charge.id),
            ]
        )
        rated = siblings.filtered(
            lambda u, s=self: (u.metric or "").strip().lower() == metric
            and (u.charge_id == charge or u.id < s.id)
        )
        return round(sum(rated.mapped("quantity")), 4)

    def _fix_explain(self):
        self.ensure_one()
        charge = self.late_closed_charge_id
        if charge:
            why = "its rating closed when the cycle %s to %s was billed on %s" % (
                charge.period_start,
                charge.period_end,
                _dhaka_date(self.env, charge.create_date),
            )
        else:
            why = "its accounting period is closed (ledger locked to %s)" % self.late_lock_date
        where = (
            "rated into %s to %s" % (self.rated_period_start, self.rated_period_end)
            if self.rated_period_start
            else "no open billing period to rate it into"
        )
        return "Late usage: %s %s for %s to %s arrived after %s; %s." % (
            self.quantity,
            self.metric,
            self.period_start,
            self.period_end,
            why,
            where,
        )

    def _fix_mark_late(self):
        """Mark the readings whose rating period is closed (at intake)."""
        for rec in self.sudo():
            if rec.state == "billed" or rec.late:
                continue
            charge = rec._fix_closing_charge()
            lock = rec._fix_lock_date()
            if not charge and not lock:
                continue
            start, end = rec._fix_open_period()
            rec._guarded().write(
                {
                    "late": True,
                    "late_closed_charge_id": charge.id or False,
                    "late_lock_date": lock or False,
                    "late_base_qty": rec._fix_base_qty(charge),
                    "rated_period_start": start or False,
                    "rated_period_end": end or False,
                }
            )
            rec._guarded().write({"late_note": rec._fix_explain()})

    def _fix_refresh_rated_period(self):
        """A late reading not yet billed follows the next open period (a
        renewal or a new schedule gives it one)."""
        for rec in self.sudo().filtered(lambda r: r.late and r.state != "billed"):
            start, end = rec._fix_open_period()
            if (start or False, end or False) != (rec.rated_period_start, rec.rated_period_end):
                rec._guarded().write(
                    {"rated_period_start": start or False, "rated_period_end": end or False}
                )
                rec._guarded().write({"late_note": rec._fix_explain()})

    # ---- the exception queue (FR-SUB-030) ----------------------------------------
    def _exception_cause(self):
        cause = super()._exception_cause()
        if cause:
            return cause
        if self.late and not self.rated_period_start:
            return (
                "Late usage for a closed period, and the subscription has no open billing "
                "period to rate it into (FR-SUB-025): renew it, or settle it on a final bill."
            )
        return False

    def _sort_exceptions(self):
        self._fix_refresh_rated_period()
        return super()._sort_exceptions()

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        late = records.browse(records.ids)
        late._fix_mark_late()
        late.filtered("late")._sort_exceptions()
        return records


class FixSubscriptionChargeLateUsage(models.Model):
    _inherit = "fix.subscription.charge"

    def _fix_bill_usage(self):
        result = super()._fix_bill_usage()
        for charge in self:
            for usage in charge.sudo().usage_ids.filtered("late"):
                usage._guarded().write(
                    {
                        "rated_period_start": charge.period_start,
                        "rated_period_end": charge.period_end,
                    }
                )
                usage._guarded().write({"late_note": usage._fix_explain()})
        return result

    def _fix_bill_components(self):
        result = super()._fix_bill_components()
        for charge in self.sudo():
            late = charge.usage_ids.filtered("late")
            if not late:
                continue
            rows = [
                "Late usage re-rated into this period (FR-SUB-025): %+.2f"
                % round(sum(late.mapped("overage_charge")), 2)
            ]
            rows += ["  %s %+.2f" % (u.late_note, u.overage_charge) for u in late.sorted("id")]
            charge._guarded().write(
                {"composition": "\n".join(filter(None, [charge.composition, *rows]))}
            )
        return result
