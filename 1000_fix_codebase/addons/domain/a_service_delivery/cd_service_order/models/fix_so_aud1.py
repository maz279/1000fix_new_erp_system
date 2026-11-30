# A02 independent audit, AUD1 (30 Nov 2026): M01 order-flow fixes.
#
# M01-N3   a warranty order delivered without its before/after photos could
#          never close (the photos freeze at delivery) and its OEM claim was
#          raised only at close; the photos are now a delivery condition and
#          the claim is raised at the handover (AUT-SRM-07).
# M01-N5   fix.service.order.operating_unit_id was never set, so the OU rule
#          let every user through; the order takes its branch's OU, and its
#          estimates, QC checklists and work orders take the order's.
#          Behind ORDER_OU_PARAM (OWNER switch, off until the branch staff hold
#          their branch's OU): on fix_real_a02aud 30 Nov, 206 of 342 users hold
#          one OU and NONE of the 126 QC inspectors holds the Shewrapara OU,
#          so scoping now would lock the floor out of its own orders.
#          _fix_backfill_operating_units stamps the existing orders when the
#          owner turns it on.
# M01-N7   an estimate part line without an item skipped the price floor (a
#          part at BDT 1 was accepted): a stock line names its item.
# M01-N10  the order had no cost or margin (FR-SRM-033/078): computed from
#          what was consumed against what is charged (net of VAT).
from odoo import api, fields, models
from odoo.addons.cd_catalogue.models.fix_commercial_line import STOCK_LINE_TYPES
from odoo.exceptions import UserError
from odoo.tools import SQL

# who sees what a repair cost and earned (FR-SRM-078 is a management view)
COST_GROUPS = (
    "cd_service_order.group_so_supervisor,"
    "cd_service_order.group_so_commercial_approver,"
    "base.group_system"
)


ORDER_OU_PARAM = "cd_service_order.order_ou_scoping"


def _ou_scoping_on(env) -> bool:
    raw = env["ir.config_parameter"].sudo().get_param(ORDER_OU_PARAM, "0")
    return str(raw or "").strip().lower() in ("1", "true", "yes")


def _order_ou(env, order_id):
    """The OU a child record of the order takes: the order's own."""
    return env["fix.service.order"].sudo().browse(order_id).operating_unit_id


class FixServiceOrderAud1(models.Model):
    _inherit = "fix.service.order"

    # ------------------------------------------------------------ M01-N10
    cost_parts_bdt = fields.Monetary(
        string="Parts Cost (BDT)",
        currency_field="currency_id",
        compute="_compute_cost_margin",
        groups=COST_GROUPS,
        help="Parts consumed on the order's work orders (and workshop jobs), at the cost "
        "they were issued at.",
    )
    cost_labour_bdt = fields.Monetary(
        string="Labour & Bench Cost (BDT)",
        currency_field="currency_id",
        compute="_compute_cost_margin",
        groups=COST_GROUPS,
        help="Workshop labour, consumables and other bench cost of the order's jobs.",
    )
    total_cost_bdt = fields.Monetary(
        string="Total Cost (BDT)",
        currency_field="currency_id",
        compute="_compute_cost_margin",
        groups=COST_GROUPS,
    )
    revenue_net_bdt = fields.Monetary(
        string="Net Revenue (BDT)",
        currency_field="currency_id",
        compute="_compute_cost_margin",
        groups=COST_GROUPS,
        help="What the customer is charged before VAT: the governing estimate after "
        "discount (0 on a zero-charge job).",
    )
    margin_bdt = fields.Monetary(
        string="Margin (BDT)",
        currency_field="currency_id",
        compute="_compute_cost_margin",
        groups=COST_GROUPS,
    )
    margin_pct = fields.Float(
        string="Margin %",
        compute="_compute_cost_margin",
        digits=(16, 2),
        groups=COST_GROUPS,
    )

    def _fix_cost_components(self) -> dict:
        """The order's cost, by component: {'parts': BDT, 'labour': BDT}.
        M01 counts the parts consumed on its work orders; the workshop adds
        its jobs' build-up (cd_workshop)."""
        self.ensure_one()
        parts = 0.0
        for wo in self.sudo().work_order_ids:
            for line in wo.parts_consumed_ids:
                parts += (line.quantity or 0.0) * (line.unit_cost or 0.0)
        return {"parts": parts, "labour": 0.0}

    def _fix_net_revenue(self) -> float:
        self.ensure_one()
        est = self.sudo()._fix_governing_estimate()
        if not est:
            return 0.0
        return max((est.grand_total or 0.0) - (est.vat_amount or 0.0), 0.0)

    def _compute_cost_margin(self):
        for order in self:
            parts = labour = revenue = 0.0
            if order.id:
                costs = order._fix_cost_components()
                parts = round(costs.get("parts", 0.0), 2)
                labour = round(costs.get("labour", 0.0), 2)
                revenue = round(order._fix_net_revenue(), 2)
            order.cost_parts_bdt = parts
            order.cost_labour_bdt = labour
            order.total_cost_bdt = parts + labour
            order.revenue_net_bdt = revenue
            order.margin_bdt = revenue - (parts + labour)
            order.margin_pct = (
                round((revenue - parts - labour) / revenue * 100.0, 2) if revenue else 0.0
            )

    # ------------------------------------------------------------ M01-N5
    @api.model_create_multi
    def create(self, vals_list):
        Branch = self.env["fix.branch"].sudo()
        scoping = _ou_scoping_on(self.env)
        for vals in vals_list:
            if scoping and vals.get("branch_id") and not vals.get("operating_unit_id"):
                ou = Branch.browse(vals["branch_id"]).operating_unit_id
                if ou:
                    vals["operating_unit_id"] = ou.id
        return super().create(vals_list)

    @api.model
    def _fix_backfill_operating_units(self) -> dict:
        """OWNER action when turning ORDER_OU_PARAM on: every order without an
        OU takes its branch's, and its estimates, QC checklists and work
        orders take the order's. Superuser only (it re-scopes every order)."""
        if not self.env.su:
            raise UserError("The OU backfill is run by the system administrator.")
        cr = self.env.cr
        cr.execute(
            """
            UPDATE fix_service_order o SET operating_unit_id = b.operating_unit_id
              FROM fix_branch b
             WHERE o.branch_id = b.id AND o.operating_unit_id IS NULL
               AND b.operating_unit_id IS NOT NULL
            """
        )
        counts = {"fix_service_order": cr.rowcount}
        for table in ("fix_estimate", "fix_qc_checklist", "fix_work_order"):
            cr.execute(
                SQL(
                    """
                    UPDATE %s t SET operating_unit_id = o.operating_unit_id
                      FROM fix_service_order o
                     WHERE t.order_id = o.id AND t.operating_unit_id IS NULL
                       AND o.operating_unit_id IS NOT NULL
                    """,
                    SQL.identifier(table),
                )
            )
            counts[table] = cr.rowcount
        self.env.invalidate_all()
        return counts

    # ------------------------------------------------------------ M01-N3
    def _check_delivery_evidence(self) -> None:
        """BRU-SRM-17: a warranty job is handed over only with its before and
        after photos on the order. The close gate asked for them, but they
        freeze at delivery, so an order delivered without them could never
        close and its OEM claim was never raised."""
        super()._check_delivery_evidence()
        if self.env.su or self.order_category != "warranty":
            return
        self._fix_adopt_intake_photo()
        missing = [
            label
            for label, att in (
                ("the intake photo", self.intake_photo_attachment_id),
                ("the after-repair photo", self.after_repair_photo_attachment_id),
            )
            if not self._fix_own_attachment(att, image=True)
        ]
        if missing:
            raise UserError(
                "Warranty order %s cannot be delivered without %s uploaded on the order "
                "(BRU-SRM-17: the OEM claim needs the device before and after)."
                % (self.name, " and ".join(missing))
            )

    def _on_state_change(self, new_state: str, old_state: str) -> None:
        super()._on_state_change(new_state, old_state)
        if new_state == "delivered":
            # AUT-SRM-07: the OEM claim is raised at the handover, not only
            # when the order closes (idempotent per order)
            self._fix_raise_warranty_claim()


class FixEstimateAud1(models.Model):
    _inherit = "fix.estimate"

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("order_id") and not vals.get("operating_unit_id"):
                ou = _order_ou(self.env, vals["order_id"])
                if ou:
                    vals["operating_unit_id"] = ou.id
        return super().create(vals_list)


class FixEstimateLineAud1(models.Model):
    _inherit = "fix.estimate.line"

    def _fix_check_price_floor(self) -> None:
        """M01-N7: the price floor is read from the line's item, so a stock
        line (part, accessory, goods) with no item skipped it. It names its
        item; a charge goes on a charge line type."""
        if not self.env.su:
            # the repair estimate of a service order (M01); a CRM / quotation
            # estimate without an order is M36's and keeps its own rules
            blind = self.filtered(
                lambda ln: ln.line_type in STOCK_LINE_TYPES
                and not ln.product_id
                and ln.estimate_id.order_id
            )
            if blind:
                line = blind[:1]
                raise UserError(
                    "Estimate line '%s' is a %s: choose its item so its price floor and stock "
                    "issue apply (a charge goes on a Service, Labour or other charge line)."
                    % (
                        line.description or "",
                        dict(line._fields["line_type"]._description_selection(self.env)).get(
                            line.line_type, line.line_type
                        ),
                    )
                )
        return super()._fix_check_price_floor()

    def write(self, vals):
        result = super().write(vals)
        if "line_type" in vals and "product_id" not in vals and "unit_price" not in vals:
            # a line re-typed to a stock line names its item too
            self._fix_check_price_floor()
        return result


class FixQcChecklistAud1(models.Model):
    _inherit = "fix.qc.checklist"

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("order_id") and not vals.get("operating_unit_id"):
                ou = _order_ou(self.env, vals["order_id"])
                if ou:
                    vals["operating_unit_id"] = ou.id
        return super().create(vals_list)


class FixWorkOrderAud1(models.Model):
    _inherit = "fix.work.order"

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("order_id") and not vals.get("operating_unit_id"):
                ou = _order_ou(self.env, vals["order_id"])
                if ou:
                    vals["operating_unit_id"] = ou.id
        return super().create(vals_list)
