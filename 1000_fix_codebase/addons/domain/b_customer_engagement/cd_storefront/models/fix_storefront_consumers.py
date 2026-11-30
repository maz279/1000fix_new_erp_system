# fix_storefront_consumers - M38 consumers of the M11 / M37 events
# (A04 ERP round 3, 30 Nov 2026).
#
# M11 spec §12.3 and M37 §12.3 name M38 a consumer of pricing.book_activated,
# pricing.promotion_activated, pricing.price_changed and
# catalogue.item_activated; nothing consumed them. Now (data:
# fix_storefront_event_consumers.xml, run by the cd_event_outbox relay):
#   - a pricing event re-prices the storefront's price cache - the M11 price
#     each open cart line holds (the price lock the customer sees) - from M11
#     now; a line M11 can no longer price is flagged on the cart (placement
#     refuses it anyway), never silently kept or deleted; and the catalogue
#     items the change touches are re-checked for the storefront;
#   - catalogue.item_activated checks the item against the storefront
#     (AUT-CAT-02: publish to complete channels; raise a task listing what is
#     incomplete): complete -> "ready to publish" and a task for the
#     publisher who approved it; incomplete -> the gaps, and a task for its
#     author. Publishing stays the Catalogue Publisher's act (BRU-CAT-05).
# Every consumer re-reads the records (the payload is a claim) and is
# idempotent: a replay finds the prices and the readiness already current and
# changes nothing. A failure on one record is logged and counted, and does not
# stop the others.
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

REFRESHABLE_CART_STATES = ("open", "checkout")
ACTIVITY_PREFIX = "Storefront: "


def _require_relay(env, what):
    if not env.su:
        raise UserError("%s runs only from the event relay." % what)


def _int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


class FixStorefrontCartLinePriceCache(models.Model):
    _inherit = "fix.storefront.cart.line"

    price_issue = fields.Char(
        string="Price Issue",
        readonly=True,
        copy=False,
        help="Set by the M11 price refresh when the line can no longer be sold at a released "
        "storefront price; checkout refuses the cart until it is resolved.",
    )
    price_refreshed_at = fields.Datetime(string="Price Refreshed", readonly=True, copy=False)


class FixCatalogueItemStorefront(models.Model):
    _inherit = "fix.catalogue.item"

    storefront_ready = fields.Boolean(
        string="Ready for the Storefront",
        readonly=True,
        copy=False,
        help="Set by the M38 check: the item is active, complete, for sale and has a released "
        "M11 storefront price - a publisher may publish it.",
    )
    storefront_gaps = fields.Text(string="Storefront Gaps", readonly=True, copy=False)
    storefront_checked_at = fields.Datetime(string="Storefront Checked", readonly=True, copy=False)

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {
            "storefront_ready",
            "storefront_gaps",
            "storefront_checked_at",
        }

    def _sf_storefront_gaps(self):
        """What keeps this item off the storefront (empty: publishable)."""
        self.ensure_one()
        item = self.sudo()
        gaps = []
        if not item.active:
            gaps.append("the item is archived")
        if item.state not in ("approved", "published"):
            gaps.append("the item is %s, not active" % item.state)
        product = item.product_tmpl_id
        if not product or not product.sale_ok:
            gaps.append("its product is not for sale")
        gaps.extend(item._completeness_problems())
        if product:
            try:
                self.env["fix.storefront.cart.line"]._sf_m11_price(
                    product, company=item.company_id or self.env.company
                )
            except UserError as exc:
                gaps.append("no released M11 storefront price (%s)" % exc.args[0])
        return gaps

    def _sf_refresh_storefront_readiness(self, approver=None):
        """Record whether each item may be published on the storefront and,
        when that changes for an item not yet published, raise the task
        (AUT-CAT-02). Returns the items whose readiness changed."""
        changed = self.browse()
        for item in self.sudo():
            gaps = item._sf_storefront_gaps()
            ready = not gaps
            text = "\n".join("- %s" % g for g in gaps) or False
            if (ready, text or False) == (item.storefront_ready, item.storefront_gaps or False):
                continue
            item._guarded().write(
                {
                    "storefront_ready": ready,
                    "storefront_gaps": text,
                    "storefront_checked_at": fields.Datetime.now(),
                }
            )
            changed |= item
            if item.is_published:
                continue
            item._sf_storefront_task(ready, gaps, approver)
        return changed

    def _sf_storefront_task(self, ready, gaps, approver=None):
        self.ensure_one()
        old = self.activity_ids.filtered(lambda a: (a.summary or "").startswith(ACTIVITY_PREFIX))
        old.sudo().unlink()
        if ready:
            user = approver or self.approved_by
            summary = ACTIVITY_PREFIX + "ready to publish"
            note = "%s is complete and priced for the storefront: publish it." % self.display_name
        else:
            user = self.submitted_by or self.create_uid
            summary = ACTIVITY_PREFIX + "not publishable yet"
            note = "%s cannot be published on the storefront: %s." % (
                self.display_name,
                "; ".join(gaps),
            )
        self.message_post(body=note)
        if user and user.active and not user.share:
            self.activity_schedule(
                "mail.mail_activity_data_todo", user_id=user.id, summary=summary, note=note
            )


class FixStorefrontEventConsumers(models.AbstractModel):
    """The M38 consumers of the M11 / M37 events (fix.event.consumer rows)."""

    _name = "fix.storefront.event.consumers"
    _description = "M38 Storefront Event Consumers"

    # ------------------------------------------------------------ helpers
    @api.model
    def _sf_refresh_cart_prices(self, company_id=None, codes=None):
        """Re-price the open cart lines (of `company_id`; of the product
        codes `codes` when given) from M11 now. Returns the counts."""
        CartLine = self.env["fix.storefront.cart.line"].sudo()
        domain = [
            ("cart_id.state", "in", REFRESHABLE_CART_STATES),
            ("graded_stock_id", "=", False),
        ]
        if company_id:
            domain.append(("cart_id.company_id", "=", company_id))
        lines = CartLine.search(domain)
        if codes is not None:
            codes = set(filter(None, codes))
            lines = lines.filtered(
                lambda ln: ln.product_id.sudo().product_variant_id.default_code in codes
            )
        out = {"checked": 0, "unchanged": 0, "repriced": 0, "flagged": 0, "failed": 0}
        now = fields.Datetime.now()
        for line in lines:
            if line.cart_id._sf_lines_frozen():
                continue  # an approved cart keeps the price it was approved at
            out["checked"] += 1
            try:
                with self.env.cr.savepoint():
                    out[self._sf_reprice_line(line, now)] += 1
            except Exception:
                out["failed"] += 1
                _logger.exception("M38 price refresh failed on cart line %s", line.id)
        return out

    @api.model
    def _sf_reprice_line(self, line, now):
        try:
            info = line._sf_price_info()
        except UserError as exc:
            issue = str(exc.args[0])[:500]
            if (line.price_issue or "") != issue:
                line.write({"price_issue": issue, "price_refreshed_at": now})
                line.cart_id.message_post(
                    body="%s can no longer be sold at a released price: %s"
                    % (line.product_id.display_name, issue)
                )
                return "flagged"
            return "unchanged"
        vals = dict(line._sf_price_vals(info), price_issue=False)
        changed = {k: v for k, v in vals.items() if line._sf_value_differs(k, v)}
        if not changed:
            return "unchanged"
        old = line.unit_price
        line.write(dict(changed, price_refreshed_at=now))
        if "unit_price" in changed:
            line.cart_id.message_post(
                body="M11 price of %s changed: BDT %.2f -> BDT %.2f per unit (VAT incl.)."
                % (line.product_id.display_name, old, line.unit_price)
            )
        return "repriced"

    @api.model
    def _sf_items_for(self, company_id=None, codes=None):
        """Active catalogue items not yet published (of these codes)."""
        domain = [("state", "=", "approved"), ("is_published", "=", False)]
        if company_id:
            domain.append(("company_id", "in", [company_id, False]))
        if codes is not None:
            codes = list(filter(None, codes))
            if not codes:
                return self.env["fix.catalogue.item"]
            domain.append(("product_tmpl_id.product_variant_ids.default_code", "in", codes))
        return self.env["fix.catalogue.item"].sudo().search(domain)

    @api.model
    def _sf_after_price_event(self, event, codes=None):
        company_id = _int(event.get("company_id")) or None
        result = self._sf_refresh_cart_prices(company_id, codes)
        items = self._sf_items_for(company_id, codes)
        try:
            result["items_changed"] = len(items._sf_refresh_storefront_readiness())
        except Exception:
            result["items_failed"] = len(items)
            _logger.exception(
                "M38 storefront readiness refresh failed (%s)", event.get("event_type")
            )
        if result.get("failed") or result.get("items_failed"):
            _logger.warning("M38 consumer %s: %s", event.get("event_type"), result)
        return result

    # ------------------------------------------------------------ consumers
    @api.model
    def consume_pricing_book_activated(self, event: dict) -> dict:
        """A price book version went live: every open cart line of the
        company is re-priced, and unpublished items re-checked."""
        _require_relay(self.env, "The storefront price-book consumer")
        return self._sf_after_price_event(event)

    @api.model
    def consume_pricing_promotion_activated(self, event: dict) -> dict:
        """A promotion went live: open carts of its company are re-priced (it
        applies by itself, unless it is a checkout voucher)."""
        _require_relay(self.env, "The storefront promotion consumer")
        promo = self.env["fix.promotion"].sudo().browse(_int(event.get("aggregate_id"))).exists()
        if promo and "storefront_voucher" in promo._fields and promo.storefront_voucher:
            return {"skipped": "checkout voucher %s is never applied by itself" % promo.code}
        codes = None
        if promo and "catalogue_item_ids" in promo._fields and promo.catalogue_item_ids:
            codes = promo._item_codes()
        result = self._sf_refresh_cart_prices(_int(event.get("company_id")) or None, codes)
        if result.get("failed"):
            _logger.warning("M38 consumer pricing.promotion_activated: %s", result)
        return result

    @api.model
    def consume_pricing_price_changed(self, event: dict) -> dict:
        """A rate card or floor changed: the cart lines of that product are
        re-priced and its catalogue item re-checked."""
        _require_relay(self.env, "The storefront price-change consumer")
        payload = event.get("payload") or {}
        code = (payload.get("product_code") or "").strip()
        if not code:
            target = payload.get("target_model")
            rec = (
                self.env[target].sudo().browse(_int(payload.get("target_id"))).exists()
                if target in self.env
                else None
            )
            code = (rec.product_code or "").strip() if rec and "product_code" in rec._fields else ""
        if not code:
            return {"skipped": "the change names no product code"}
        return self._sf_after_price_event(event, codes={code})

    @api.model
    def consume_catalogue_item_activated(self, event: dict) -> dict:
        """An item was approved (activated): checked against the storefront;
        ready -> a task for its approver to publish it, incomplete -> its gaps
        and a task for its author (AUT-CAT-02)."""
        _require_relay(self.env, "The storefront catalogue consumer")
        item = (
            self.env["fix.catalogue.item"].sudo().browse(_int(event.get("aggregate_id"))).exists()
        )
        if not item:
            return {"skipped": "no such catalogue item"}
        payload = event.get("payload") or {}
        approver = self.env["res.users"].sudo().browse(_int(payload.get("approved_by_id"))).exists()
        changed = item._sf_refresh_storefront_readiness(approver=approver or None)
        return {
            "item_id": item.id,
            "ready": item.storefront_ready,
            "changed": bool(changed),
            "gaps": item.storefront_gaps or "",
        }
