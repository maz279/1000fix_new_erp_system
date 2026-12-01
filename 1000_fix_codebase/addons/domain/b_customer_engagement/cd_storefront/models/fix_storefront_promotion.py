# fix_storefront_promotion - M38 + M11: the storefront spends the promotions
# that price its orders (A04 ERP round 3, 30 Nov 2026).
#
# Round 2 left this open: when fix.rate.card.price_for applied a promotion by
# itself, the storefront order never consumed the promotion's budget or use
# count, so a promotion with a BDT 10,000 budget or a 100-use cap could give
# away without limit online. Now:
#   - placement consumes every promotion that priced the order - each one M11
#     applied by itself (its discount per unit x the units) and the checkout
#     voucher - one use per order per promotion, under the promotions' row
#     lock (fix.promotion._fix_lock_budget), so two orders cannot overspend;
#   - a promotion spent meanwhile refuses the order (and once spent, M11
#     prices without it); a line's units share what is left of the budget
#     (fix_promotion_qty), so a line never prices more than the budget holds;
#   - a cancelled order gives everything back; a refunded return gives back
#     the share of the units it returned, and the order's use once every
#     discounted unit is back (fix.promotion.release).
# Each spend is a row of fix.storefront.promotion.use, the ledger the release
# reads, so nothing is given back twice.
import logging

from odoo import api, fields, models
from odoo.addons.cd_rate_card.models.pricing_money import money
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class FixStorefrontPromotionUse(models.Model):
    """One order line's spend of one promotion (the voucher's spread over the
    goods it priced). Written by the server only."""

    _name = "fix.storefront.promotion.use"
    _description = "Storefront Promotion Spend"
    _order = "order_id, id"

    order_id = fields.Many2one(
        "fix.storefront.order", required=True, ondelete="cascade", index=True, readonly=True
    )
    order_line_id = fields.Many2one(
        "fix.storefront.order.line", ondelete="cascade", index=True, readonly=True
    )
    company_id = fields.Many2one(
        "res.company", related="order_id.company_id", store=True, index=True, readonly=True
    )
    currency_id = fields.Many2one(related="order_id.currency_id", readonly=True)
    promotion_id = fields.Many2one(
        "fix.promotion",
        string="Promotion (M11)",
        required=True,
        ondelete="restrict",
        index=True,
        readonly=True,
    )
    kind = fields.Selection(
        [("auto", "Applied by M11"), ("voucher", "Checkout Voucher")],
        required=True,
        readonly=True,
    )
    quantity = fields.Float(string="Units Priced", readonly=True)
    amount = fields.Monetary(
        string="Discount Given (excl. VAT)", currency_field="currency_id", readonly=True
    )
    released_qty = fields.Float(string="Units Given Back", readonly=True)
    released_amount = fields.Monetary(
        string="Budget Given Back", currency_field="currency_id", readonly=True
    )
    counts_use = fields.Boolean(
        string="Carries the Order's Use",
        readonly=True,
        help="One row per order and promotion carries the order's one use of it.",
    )
    use_released = fields.Boolean(string="Use Given Back", readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise UserError("A promotion spend is recorded by the storefront, not by hand.")
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            raise UserError("A promotion spend is recorded by the storefront, not by hand.")
        return super().write(vals)

    def unlink(self):
        if not self.env.su:
            raise UserError("A promotion spend is recorded by the storefront, not by hand.")
        return super().unlink()

    def _sf_left(self) -> float:
        self.ensure_one()
        return money(max((self.amount or 0.0) - (self.released_amount or 0.0), 0.0))


class FixStorefrontCartLinePromotion(models.Model):
    _inherit = "fix.storefront.cart.line"

    @api.model
    def _sf_promotion_uses(self, res, company, qty):
        """[(promotion id, VAT-exclusive discount per unit)] of the promotions
        price_for applied by itself in `res`. The discount actually given is
        split between them by what each gives on the list price; a floor
        clamp gives less than the promotions asked, and only that is spent."""
        codes = res.get("promotions") or []
        given = res.get("promotion_discount") or 0.0
        if not codes or given <= 0.005:
            return []
        list_price = res.get("list_price") or 0.0
        if res.get("floor_clamped"):
            given = min(given, max(list_price - (res.get("floor") or 0.0), 0.0))
        company = company or self.env.company
        promos = (
            self.env["fix.promotion"]
            .sudo()
            .with_context(fix_promotion_qty=qty or 1.0)
            .search([("code", "in", codes), ("company_id", "=", company.id)], order="id")
        )
        weights = {p.id: p.discount_on(list_price) for p in promos}
        total = sum(weights.values())
        if total <= 0.0 or given <= 0.005:
            return []
        out, left = [], money(given)
        for i, promo in enumerate(promos):
            share = left if i == len(promos) - 1 else money(given * weights[promo.id] / total)
            left = money(left - share)
            if share > 0.005:
                out.append((promo.id, share))
        return out


class FixStorefrontOrderPromotion(models.Model):
    _inherit = "fix.storefront.order"

    promotion_use_ids = fields.One2many(
        "fix.storefront.promotion.use", "order_id", string="Promotions Spent", readonly=True
    )

    # ------------------------------------------------------------ placement
    def _sf_consume_promotions(self, cart_lines, auto_uses, quote):
        """Spend every promotion that priced this (just placed) order.

        `cart_lines` are the cart's lines in placement order (one goods line
        of the order each); `auto_uses` maps a cart line id to the
        [(promotion id, discount per unit)] M11 applied by itself; `quote`
        carries the checkout voucher. All promotions are locked at once, in
        id order, then each is spent once for the whole order; a promotion
        whose budget or cap no longer covers the order refuses it."""
        self.ensure_one()
        order = self.sudo()
        goods = order.line_ids.filtered(lambda ln: ln.line_type == "product").sorted("id")
        by_cart = dict(zip(cart_lines.ids, goods, strict=False))
        rows = []
        for cart_line_id, uses in (auto_uses or {}).items():
            line = by_cart.get(cart_line_id)
            if not line:
                continue
            for promo_id, unit in uses:
                amount = money((unit or 0.0) * (line.quantity or 0.0))
                if amount > 0.005:
                    rows.append(
                        {
                            "order_id": order.id,
                            "order_line_id": line.id,
                            "promotion_id": promo_id,
                            "kind": "auto",
                            "quantity": line.quantity,
                            "amount": amount,
                        }
                    )
        disc = (quote or {}).get("discount")
        if disc:
            for cart_line_id, share in (disc.get("excl_shares") or {}).items():
                line = by_cart.get(cart_line_id)
                if line and share > 0.005:
                    rows.append(
                        {
                            "order_id": order.id,
                            "order_line_id": line.id,
                            "promotion_id": disc["promotion"].id,
                            "kind": "voucher",
                            "quantity": line.quantity,
                            "amount": money(share),
                        }
                    )
        if not rows:
            return self.env["fix.storefront.promotion.use"]
        Promo = self.env["fix.promotion"].sudo()
        promos = Promo.browse(sorted({r["promotion_id"] for r in rows}))
        promos._fix_lock_budget()
        for promo in promos:
            mine = [r for r in rows if r["promotion_id"] == promo.id]
            total = money(sum(r["amount"] for r in mine))
            try:
                promo.consume(total)
            except UserError as exc:
                raise UserError(
                    "Order not placed: promotion %s priced this cart at BDT %.2f off, but %s "
                    "Open the cart again: it is re-priced without it."
                    % (promo.code, total, _lower_first(exc))
                ) from None
            mine[0]["counts_use"] = True
        return self.env["fix.storefront.promotion.use"].sudo().create(rows)

    # ------------------------------------------------------------ release
    def _sf_release_promotions(self, units_by_line=None, why=""):
        """Give back what this order spent: everything when `units_by_line`
        is None (a cancelled order or a whole-order return); else the share of
        the units given in {order line id: units} (a line return). A
        promotion gets the order's use back once every unit it discounted on
        the order is back. Idempotent: the ledger records what was given."""
        Use = self.env["fix.storefront.promotion.use"].sudo()
        for order in self.sudo():
            rows = order.promotion_use_ids.filtered(lambda r: r._sf_left() > 0.0)
            gives = {}
            for row in rows:
                if units_by_line is None:
                    gives[row] = (row._sf_left(), row.quantity - row.released_qty)
                    continue
                units = units_by_line.get(row.order_line_id.id, 0.0)
                if units <= 0.0 or not row.quantity:
                    continue
                done = row.released_qty + units >= row.quantity - 1e-9
                give = (
                    row._sf_left()
                    if done
                    else min(money(row.amount * units / row.quantity), row._sf_left())
                )
                gives[row] = (give, units)
            if not gives:
                continue
            touched = Use.browse([r.id for r in gives])
            promos = touched.mapped("promotion_id").sorted("id")
            promos._fix_lock_budget()
            for row, (give, units) in gives.items():
                row.write(
                    {
                        "released_amount": money(row.released_amount + give),
                        "released_qty": min(row.released_qty + units, row.quantity),
                    }
                )
            for promo in promos:
                mine = touched.filtered(lambda r, p=promo: r.promotion_id == p)
                amount = money(sum(gives[r][0] for r in mine))
                all_rows = order.promotion_use_ids.filtered(lambda r, p=promo: r.promotion_id == p)
                carrier = all_rows.filtered(lambda r: r.counts_use and not r.use_released)
                uses = 1 if carrier and all(r._sf_left() <= 0.0 for r in all_rows) else 0
                promo.release(amount, uses=uses)
                if uses:
                    carrier.write({"use_released": True})
                _logger.info(
                    "storefront order %s gave back BDT %.2f and %d use(s) of promotion %s (%s)",
                    order.name,
                    amount,
                    uses,
                    promo.code,
                    why,
                )
        return True

    def action_cancel(self, reason=None):
        result = super().action_cancel(reason=reason)
        self.filtered(lambda o: o.sudo().state == "cancelled")._sf_release_promotions(
            why="order cancelled"
        )
        return result


class FixStorefrontRefundPromotion(models.AbstractModel):
    """A refunded return or RMA gives back the promotion spend of what it
    returned (fix.storefront.order._sf_release_promotions)."""

    _inherit = "fix.storefront.refund.mixin"

    promotion_released = fields.Boolean(
        string="Promotion Spend Given Back", readonly=True, copy=False
    )

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {"promotion_released"}

    def write(self, vals):
        result = super().write(vals)
        if vals.get("state") == "refunded":
            done = self.filtered(lambda r: r.state == "refunded" and not r.promotion_released)
            done._sf_release_promotions_on_refund()
        return result

    def _sf_release_promotions_on_refund(self):
        for rec in self:
            order = rec.sudo().order_id
            if not order:
                continue
            units = None
            if "line_ids" in rec._fields and rec.line_ids:
                units = {}
                for rl in rec.sudo().line_ids:
                    key = rl.order_line_id.id
                    units[key] = units.get(key, 0.0) + (rl.quantity or 0.0)
            order._sf_release_promotions(units, why="refund %s" % rec.name)
            rec.sudo()._guarded().write({"promotion_released": True})


def _lower_first(exc):
    text = str(getattr(exc, "args", [""])[0] or exc)
    return text[:1].lower() + text[1:] if text else "it is spent."
