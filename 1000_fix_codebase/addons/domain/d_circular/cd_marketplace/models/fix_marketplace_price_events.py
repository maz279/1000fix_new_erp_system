# A04 ERP audit, round 3 (30 Nov 2026), stream R3-1: M12 consumes the M11 /
# M37 price events (M11 spec 12.3, M37 spec 12.3).
#
#   pricing.book_activated       a price-book version came into force
#   pricing.price_changed        a released rate (or floor) moved
#   pricing.promotion_activated  a promotion started (M11 marketplace price moves)
#   catalogue.item_activated     an item became sellable
#
# Nothing listened, so a live listing kept a price under a floor M11 had
# raised since it was approved. Each event now re-checks the live listings
# (submitted / active / paused) whose seller stock names an item the event
# touches: the listing price against the highest M11 floor of its catalogue
# parts on the marketplace channel (fix.rate.card.price_for). A listing below
# the floor is flagged and, when active, paused (a customer-facing channel
# never sells under the floor); it is resumed or re-submitted only once its
# price clears the floor again. The check is recomputed from the listing as it
# stands, so a replay changes nothing; a listing that fails to re-check is
# logged and the delivery fails, so the relay retries it.
import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .fix_marketplace_listing import LIVE_STATES

_logger = logging.getLogger(__name__)

PRICE_EVENTS = (
    "pricing.book_activated",
    "pricing.price_changed",
    "pricing.promotion_activated",
    "catalogue.item_activated",
)
# fix.promotion.channel values that reach the marketplace (M11 maps the
# marketplace channel to 'portal').
MARKETPLACE_PROMOTION_CHANNELS = ("all", "portal")
PRICE_CHECK_STATES = [("ok", "Clears the M11 floor"), ("below_floor", "Below the M11 floor")]


def price_event_items(env, event):
    """The fix.catalogue.item records an M11 / M37 price event touches, or
    None when it touches every item. (The M36 twin, cd_quotation's
    price_event_products, answers the same question in products.)"""
    etype = event.get("event_type")
    payload = event.get("payload") or {}
    Item = env["fix.catalogue.item"].sudo().with_context(active_test=False)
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
        for model in ("fix.rate.card", "fix.price.floor"):
            if book_id and model in env:
                path = "version_id.book_id" if model == "fix.rate.card" else "book_id"
                rows = (
                    env[model].sudo().with_context(active_test=False).search([(path, "=", book_id)])
                )
                codes |= set(filter(None, rows.mapped("product_code")))
    elif etype == "pricing.promotion_activated":
        promo = env["fix.promotion"].sudo().browse(event.get("aggregate_id") or 0).exists()
        if not promo or promo.channel not in MARKETPLACE_PROMOTION_CHANNELS:
            return Item.browse()
        if "catalogue_item_ids" in promo._fields and promo.catalogue_item_ids:
            return promo.catalogue_item_ids
        return None
    elif etype == "catalogue.item_activated":
        return Item.browse(event.get("aggregate_id") or 0).exists()
    if not codes:
        return Item.browse()
    return Item.search([("product_tmpl_id.default_code", "in", sorted(codes))])


class FixMarketplaceListingPriceCheck(models.Model):
    _inherit = "fix.marketplace.listing"

    price_check_state = fields.Selection(
        PRICE_CHECK_STATES,
        string="M11 Price Check",
        readonly=True,
        copy=False,
        help="The listing price against the M11 marketplace floor of its catalogue parts, "
        "re-checked on every M11 / M37 price event.",
    )
    price_check_note = fields.Text(string="M11 Price Check Detail", readonly=True, copy=False)
    price_checked_at = fields.Datetime(string="Price Checked", readonly=True, copy=False)

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {
            "price_check_state",
            "price_check_note",
            "price_checked_at",
        }

    def _fix_price_assessment(self):
        """(state, note) of this listing against M11 now."""
        self.ensure_one()
        Card = self.env.get("fix.rate.card")
        if Card is None or not hasattr(Card, "price_for"):
            return "ok", "M11 price service not installed."
        rows, floor_max, worst = [], 0.0, None
        for part in self.sudo().stock_ids.part_id.sorted("id"):
            res = Card.sudo().price_for(
                part,
                channel="marketplace",
                company=self.company_id,
                currency=self.currency_id,
            )
            floor = res.get("floor") or 0.0
            price = res.get("price")
            code = part.product_tmpl_id.default_code or part.display_name
            rows.append(
                "%s: M11 marketplace price %s, floor %.2f%s"
                % (
                    code,
                    "%.2f" % price if price is not None else "none released",
                    floor,
                    " (promotion %s)" % ", ".join(res["promotions"])
                    if res.get("promotions")
                    else "",
                )
            )
            if floor > floor_max:
                floor_max, worst = floor, code
        if floor_max and (self.list_price or 0.0) < floor_max - 0.005:
            head = "Listing price %.2f is below the M11 floor %.2f of %s." % (
                self.list_price or 0.0,
                floor_max,
                worst,
            )
            return "below_floor", "\n".join([head, *rows])
        return "ok", "\n".join(rows) or "No catalogue part behind the listing."

    def _fix_price_check(self, source):
        """Re-check each listing; pause an active one that is below the
        floor. Idempotent: the same prices give the same state and note."""
        now = fields.Datetime.now()
        for listing in self.sudo():
            state, note = listing._fix_price_assessment()
            changed = (state, note) != (listing.price_check_state, listing.price_check_note or "")
            if changed:
                listing._guarded().write(
                    {"price_check_state": state, "price_check_note": note, "price_checked_at": now}
                )
            if state == "below_floor" and listing.state == "active":
                listing._guarded().write({"state": "paused"})
                listing.message_post(
                    body="Paused (%s): the listing is below the M11 marketplace floor. Withdraw "
                    "it, correct the price and submit it again.\n%s" % (source, note)
                )
            elif changed:
                listing.message_post(body="M11 price check (%s): %s" % (source, note))
        return True

    def _fix_assert_clears_floor(self, what):
        for rec in self.filtered(lambda r: r.price_check_state == "below_floor"):
            rec._fix_price_check("%s by %s" % (what, self.env.user.name))
            if rec.price_check_state == "below_floor":
                raise UserError(
                    "%s refused: listing %s is below the M11 marketplace floor.\n%s"
                    % (what, rec.name, rec.price_check_note)
                )

    def action_submit(self):
        self._fix_assert_clears_floor("Submitting")
        return super().action_submit()

    def action_resume(self):
        self._fix_assert_clears_floor("Resuming")
        return super().action_resume()


class FixMarketplacePriceEventConsumers(models.AbstractModel):
    """M12 consumers of the M11 / M37 price events."""

    _name = "fix.marketplace.price.consumers"
    _description = "M12: re-check live listings on M11 / M37 price events"

    def _fix_consume(self, event):
        if not self.env.su:
            raise AccessError("Price-event consumers run only from the event relay.")
        etype = event.get("event_type")
        if etype not in PRICE_EVENTS:
            raise UserError("M12 does not consume %s." % etype)
        items = price_event_items(self.env, event)
        domain = [("listing_id.state", "in", list(LIVE_STATES)), ("part_id", "!=", False)]
        if items is not None:
            if not items:
                return {"listings": 0}
            domain.append(("part_id", "in", items.ids))
        if event.get("company_id"):
            domain.append(("company_id", "=", event["company_id"]))
        listings = self.env["fix.seller.stock"].sudo().search(domain).listing_id
        source = ("%s %s" % (etype, event.get("event_id") or "")).strip()
        failed = []
        for listing in listings:
            try:
                with self.env.cr.savepoint():
                    listing._fix_price_check(source)
            except Exception as exc:  # one listing must not hide the others
                _logger.warning(
                    "M12 price re-check of %s on %s failed: %s", listing.name, etype, exc
                )
                failed.append("%s: %s" % (listing.name, exc))
        if failed:
            raise UserError("M12 could not re-check %s" % "; ".join(failed))
        below = listings.filtered(lambda r: r.price_check_state == "below_floor")
        return {"listings": len(listings), "below_floor": len(below)}

    @api.model
    def consume_pricing_book_activated(self, event):
        return self._fix_consume(event)

    @api.model
    def consume_pricing_price_changed(self, event):
        return self._fix_consume(event)

    @api.model
    def consume_pricing_promotion_activated(self, event):
        return self._fix_consume(event)

    @api.model
    def consume_catalogue_item_activated(self, event):
        return self._fix_consume(event)
