# A04 ERP audit, round 3 (30 Nov 2026), stream R3-1: M25 consumes the M11
# pricing events it reports on (M11 spec 12.2 "M25 BID: the pricing fact
# stream", 12.3: pricing.book_activated -> M25; pricing.promotion_activated
# -> M25 for reporting).
#
# Nothing in M25 heard a price book come into force or a promotion start, so
# no report could say which prices were in force when, or line a revenue move
# up with the promotion behind it. Each event now lands as ONE append-only
# pricing fact (keyed by the event id, so a replay adds nothing), in the
# event's company, and the M25 snapshot engine (fix.bi.sync.config) carries
# the month's counts in every measured snapshot: price_books_activated_mtd,
# promotions_activated_mtd.
import json

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

FACT_EVENTS = [
    ("pricing.book_activated", "Price-book version in force"),
    ("pricing.promotion_activated", "Promotion started"),
]


def _dhaka_today(env):
    return fields.Date.context_today(env["res.users"].with_context(tz="Asia/Dhaka"))


class FixBiPricingFact(models.Model):
    """M25: one M11 pricing event, as a reporting fact."""

    _name = "fix.bi.pricing.fact"
    _description = "BI Pricing Fact (M11 events)"
    _order = "fact_date desc, id desc"
    _rec_name = "reference"

    _event_unique = models.Constraint(
        "UNIQUE (event_id)", "A pricing event is recorded as a fact once"
    )

    event_id = fields.Char(required=True, index=True, readonly=True)
    event_type = fields.Selection(FACT_EVENTS, required=True, index=True, readonly=True)
    company_id = fields.Many2one("res.company", required=True, index=True, readonly=True)
    fact_date = fields.Date(
        required=True,
        index=True,
        readonly=True,
        help="The business day the prices took effect (the version's effective date; the "
        "day the promotion started, Asia/Dhaka).",
    )
    recorded_at = fields.Datetime(default=fields.Datetime.now, required=True, readonly=True)
    source_model = fields.Char(readonly=True)
    source_id = fields.Integer(readonly=True)
    reference = fields.Char(readonly=True, help="The price book code / the promotion code.")
    version = fields.Char(readonly=True)
    items_affected = fields.Integer(
        readonly=True,
        help="Rate cards in the version / items the promotion names (0 = every item).",
    )
    discount_type = fields.Char(readonly=True)
    discount_value = fields.Float(readonly=True)
    channel = fields.Char(readonly=True)
    valid_until = fields.Date(readonly=True)
    approved_by_id = fields.Many2one("res.users", readonly=True, ondelete="set null")
    payload_json = fields.Text(readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError("Pricing facts are recorded from the M11 events only.")
        return super().create(vals_list)

    def write(self, vals):
        raise UserError("A pricing fact is append-only: a recorded event is never rewritten.")

    def unlink(self):
        raise UserError("A pricing fact is append-only: a recorded event is never deleted.")

    # ---- the consumers --------------------------------------------------------
    def _fix_record(self, event, expected):
        if not self.env.su:
            raise AccessError("Pricing facts are recorded by the event relay only.")
        if event.get("event_type") != expected:
            raise UserError(
                "This consumer records %s, not %s." % (expected, event.get("event_type"))
            )
        key = (event.get("event_id") or "").strip()
        if not key:
            raise UserError("A pricing fact needs the event id (it is the fact's key).")
        existing = self.sudo().search([("event_id", "=", key)], limit=1)
        if existing:
            return existing, False
        company = event.get("company_id") or self.env.company.id
        payload = event.get("payload") or {}
        vals = {
            "event_id": key,
            "event_type": expected,
            "company_id": company,
            "source_model": event.get("aggregate") or False,
            "source_id": int(event.get("aggregate_id") or 0),
            "approved_by_id": payload.get("approved_by_id") or False,
            "payload_json": json.dumps(payload, default=str, sort_keys=True),
        }
        return vals, True

    @api.model
    def consume_pricing_book_activated(self, event):
        vals, new = self._fix_record(event, "pricing.book_activated")
        if not new:
            return {"duplicate": True, "id": vals.id}
        payload = event.get("payload") or {}
        cards = 0
        if "fix.rate.card" in self.env and vals["source_id"]:
            cards = (
                self.env["fix.rate.card"]
                .sudo()
                .with_context(active_test=False)
                .search_count([("version_id", "=", vals["source_id"])])
            )
        vals.update(
            {
                "fact_date": fields.Date.to_date(payload.get("effective_from"))
                or _dhaka_today(self.env),
                "reference": payload.get("book_code") or False,
                "version": str(payload.get("version") or ""),
                "items_affected": cards,
            }
        )
        fact = self.sudo().create(vals)
        return {"id": fact.id}

    @api.model
    def consume_pricing_promotion_activated(self, event):
        vals, new = self._fix_record(event, "pricing.promotion_activated")
        if not new:
            return {"duplicate": True, "id": vals.id}
        payload = event.get("payload") or {}
        items = 0
        if "fix.promotion" in self.env and vals["source_id"]:
            promo = self.env["fix.promotion"].sudo().browse(vals["source_id"]).exists()
            if promo and "catalogue_item_ids" in promo._fields:
                items = len(promo.catalogue_item_ids)
        vals.update(
            {
                "fact_date": _dhaka_today(self.env),
                "reference": payload.get("code") or False,
                "discount_type": payload.get("discount_type") or False,
                "discount_value": float(payload.get("value") or 0.0),
                "channel": payload.get("channel") or False,
                "valid_until": fields.Date.to_date(payload.get("valid_until")) or False,
                "items_affected": items,
            }
        )
        fact = self.sudo().create(vals)
        return {"id": fact.id}

    # ---- the KPI read (the snapshot engine) ---------------------------------------
    @api.model
    def _fix_snapshot_metrics(self, company, month_start):
        facts = self.sudo().search(
            [
                ("company_id", "=", company.id),
                ("fact_date", ">=", month_start),
                ("fact_date", "<=", _dhaka_today(self.env)),
            ]
        )
        return {
            "price_books_activated_mtd": len(
                facts.filtered(lambda f: f.event_type == "pricing.book_activated")
            ),
            "promotions_activated_mtd": len(
                facts.filtered(lambda f: f.event_type == "pricing.promotion_activated")
            ),
        }


class FixBiSyncConfigPricing(models.Model):
    _inherit = "fix.bi.sync.config"

    def _compute_snapshot_metrics(self):
        metrics = super()._compute_snapshot_metrics()
        month_start = _dhaka_today(self.env).replace(day=1)
        metrics.update(
            self.env["fix.bi.pricing.fact"]._fix_snapshot_metrics(self.company_id, month_start)
        )
        return metrics
