# A04 ERP audit, round 3 (30 Nov 2026), stream R3-1: M36 consumes the M11 /
# M37 price events (M11 spec 12.3, M37 spec 12.3).
#
#   pricing.book_activated    a price-book version came into force
#   pricing.price_changed     a released rate (or floor) moved
#   catalogue.item_activated  an item became sellable (it may now carry a
#                             released price)
#
# Nothing listened: a draft quotation priced from the rate card on Monday
# went out on Friday at Monday's price after the book had moved, and nothing
# told the author. A quotation is LOCKED once issued (its validity window
# holds the price, AUT-PRC-05); before that its prices are live. So each
# event re-checks every open (draft / internally approved, not yet issued)
# quotation holding an item it touches, against M11 now:
#   - a line priced from the rate card whose released price moved, or has no
#     released price any more;
#   - a typed line whose list price (the base its discount is measured from)
#     moved;
#   - a line below the M11 floor;
# and flags the quotation for re-price with the reason. A flagged quotation
# cannot be submitted, approved or issued (_readiness_problems) until it is
# re-priced (action_reprice takes the rate-card price again) or re-checked
# clean. The check is recomputed from the quotation as it stands, so a replay
# of the same event changes nothing (DI-05); a quotation that fails to
# re-check is logged and the delivery fails, so the relay retries it.
import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .fix_quote_scope import EDITABLE_STATES

_logger = logging.getLogger(__name__)

PRICE_EVENTS = ("pricing.book_activated", "pricing.price_changed", "catalogue.item_activated")


def price_event_products(env, event):
    """The product.product records an M11 / M37 price event touches, or None
    when it touches every item. Read from the event's own aggregate."""
    etype = event.get("event_type")
    payload = event.get("payload") or {}
    Product = env["product.product"].sudo().with_context(active_test=False)
    codes = set()
    if etype == "pricing.price_changed":
        if payload.get("product_code"):
            codes.add(payload["product_code"])
        target_model, target_id = payload.get("target_model"), payload.get("target_id")
        if target_model in env and target_id:
            target = env[target_model].sudo().with_context(active_test=False).browse(target_id)
            if target.exists() and "product_code" in target._fields and target.product_code:
                codes.add(target.product_code)
    elif etype == "pricing.book_activated":
        book_id = payload.get("book_id")
        if not book_id and event.get("aggregate") == "fix.price.version":
            version = env["fix.price.version"].sudo().browse(event.get("aggregate_id") or 0)
            book_id = version.exists().book_id.id
        if book_id and "fix.rate.card" in env:
            cards = (
                env["fix.rate.card"]
                .sudo()
                .with_context(active_test=False)
                .search([("version_id.book_id", "=", book_id)])
            )
            codes |= set(filter(None, cards.mapped("product_code")))
        if book_id and "fix.price.floor" in env:
            floors = (
                env["fix.price.floor"]
                .sudo()
                .with_context(active_test=False)
                .search([("book_id", "=", book_id)])
            )
            codes |= set(filter(None, floors.mapped("product_code")))
    elif etype == "pricing.promotion_activated":
        promo = env["fix.promotion"].sudo().browse(event.get("aggregate_id") or 0).exists()
        if not promo:
            return Product.browse()
        if "catalogue_item_ids" in promo._fields and promo.catalogue_item_ids:
            return Product.search(
                [("product_tmpl_id", "in", promo.catalogue_item_ids.product_tmpl_id.ids)]
            )
        return None
    elif etype == "catalogue.item_activated":
        tmpl_id = payload.get("product_tmpl_id")
        if not tmpl_id and "fix.catalogue.item" in env:
            item = env["fix.catalogue.item"].sudo().browse(event.get("aggregate_id") or 0)
            tmpl_id = item.exists().product_tmpl_id.id
        return Product.search([("product_tmpl_id", "=", tmpl_id)]) if tmpl_id else Product
    if not codes:
        return Product.browse()
    return Product.search([("default_code", "in", sorted(codes))])


class FixQuotationRepriceFlag(models.Model):
    _inherit = "fix.quotation"

    reprice_required = fields.Boolean(
        string="Re-price Required",
        readonly=True,
        copy=False,
        help="M11 prices moved since this open quotation was priced (a price-book "
        "activation, a released price change or an item activation): re-price it before "
        "it is submitted, approved or issued.",
    )
    reprice_reason = fields.Text(string="Why Re-price", readonly=True, copy=False)
    reprice_checked_at = fields.Datetime(string="Prices Re-checked", readonly=True, copy=False)

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {
            "reprice_required",
            "reprice_reason",
            "reprice_checked_at",
        }

    def _fix_price_problems(self):
        """Where this quotation's lines no longer agree with M11 today."""
        self.ensure_one()
        problems = []
        for line in self.sudo().line_ids.filtered(lambda r: r.product_id and not r.display_type):
            res = line._fix_price_result(line.product_id, self, line.quantity or 1.0)
            price = res["price"] if res else None
            listed = res.get("list_price") if res else None
            floor = (res.get("floor") or 0.0) if res else 0.0
            unit = line.unit_price or 0.0
            label = "Line '%s'" % line.description
            if line.price_source == "rate_card":
                if price is None:
                    problems.append("%s: M11 no longer has a released price for it." % label)
                elif abs(price - unit) > 0.005:
                    problems.append(
                        "%s: priced %.2f from the rate card; M11 now prices it %.2f."
                        % (label, unit, price)
                    )
            elif listed is not None and abs(listed - (line.list_price or 0.0)) > 0.005:
                problems.append(
                    "%s: its list price was %.2f; M11 now lists it at %.2f (the discount is "
                    "measured from it)." % (label, line.list_price or 0.0, listed)
                )
            if floor and unit < floor - 0.005:
                problems.append("%s: %.2f is below the M11 floor %.2f." % (label, unit, floor))
        return problems

    def _fix_price_recheck(self, source):
        """Flag (or clear) re-price on each quotation from its lines as they
        stand. Idempotent: the same prices give the same flag and reason."""
        now = fields.Datetime.now()
        for quote in self.sudo():
            if quote.state not in EDITABLE_STATES:
                continue
            problems = quote._fix_price_problems()
            flag, reason = bool(problems), "\n".join(problems) or False
            if (flag, reason) == (quote.reprice_required, quote.reprice_reason or False):
                continue
            quote._guarded().write(
                {"reprice_required": flag, "reprice_reason": reason, "reprice_checked_at": now}
            )
            if flag:
                quote.message_post(
                    body="Prices moved in M11 (%s): re-price before it goes further.\n%s"
                    % (source, reason)
                )
            else:
                quote.message_post(body="Prices re-checked (%s): in line with M11." % source)
        return True

    def _readiness_problems(self) -> list:
        problems = super()._readiness_problems()
        if self.reprice_required:
            problems.append(
                "M11 prices moved since this quotation was priced: re-price it (%s)."
                % (self.reprice_reason or "").replace("\n", " ")
            )
        return problems

    def action_recheck_prices(self):
        """Re-check the open quotation against M11 now (clears the flag once
        it agrees)."""
        self.check_access("write")
        self._fix_price_recheck("re-checked by %s" % self.env.user.name)
        return True

    def action_reprice(self):
        """Take the released M11 price again on every rate-card line of an
        open quotation, then re-check (a typed or below-floor line stays the
        author's to correct)."""
        self.check_access("write")
        for quote in self:
            if quote.state not in EDITABLE_STATES:
                raise UserError(
                    "Quotation %s is %s: an issued quotation's prices are locked for its "
                    "validity; revise it to re-price." % (quote.name, quote.state)
                )
            for line in quote.line_ids.filtered(
                lambda r: r.product_id and not r.display_type and r.price_source == "rate_card"
            ):
                res = line._fix_price_result(line.product_id, quote, line.quantity or 1.0)
                if res and res["price"] is not None and abs(res["price"] - line.unit_price) > 0.005:
                    line.write({"unit_price": False})
        self._fix_price_recheck("re-priced by %s" % self.env.user.name)
        return True


class FixQuotationPriceEventConsumers(models.AbstractModel):
    """M36 consumers of the M11 / M37 price events."""

    _name = "fix.a04.quotation.price.consumers"
    _description = "M36: re-check open quotations on M11 / M37 price events"

    def _fix_consume(self, event):
        if not self.env.su:
            raise AccessError("Price-event consumers run only from the event relay.")
        etype = event.get("event_type")
        if etype not in PRICE_EVENTS:
            raise UserError("M36 does not consume %s." % etype)
        products = price_event_products(self.env, event)
        domain = [
            ("quotation_id.state", "in", list(EDITABLE_STATES)),
            ("display_type", "=", False),
            ("product_id", "!=", False),
        ]
        if products is not None:
            if not products:
                return {"quotations": 0}
            domain.append(("product_id", "in", products.ids))
        if event.get("company_id"):
            domain.append(("company_id", "=", event["company_id"]))
        quotes = self.env["fix.quotation.line"].sudo().search(domain).quotation_id
        source = "%s %s" % (etype, event.get("event_id") or "")
        failed = []
        for quote in quotes:
            try:
                with self.env.cr.savepoint():
                    quote._fix_price_recheck(source.strip())
            except Exception as exc:  # one quotation must not hide the others
                _logger.warning("M36 price re-check of %s on %s failed: %s", quote.name, etype, exc)
                failed.append("%s: %s" % (quote.name, exc))
        if failed:
            raise UserError("M36 could not re-check %s" % "; ".join(failed))
        return {"quotations": len(quotes), "flagged": len(quotes.filtered("reprice_required"))}

    @api.model
    def consume_pricing_book_activated(self, event):
        return self._fix_consume(event)

    @api.model
    def consume_pricing_price_changed(self, event):
        return self._fix_consume(event)

    @api.model
    def consume_catalogue_item_activated(self, event):
        return self._fix_consume(event)
