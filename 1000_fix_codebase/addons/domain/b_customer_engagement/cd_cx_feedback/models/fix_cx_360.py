# ERP readiness D9 (30 Nov 2026): complaints, surveys and conversations on the
# customer, the service order and the AR invoice (see cd_contact_centre
# fix_customer_360.py for the whole map). Read-only lookups: each record still
# belongs to its own register and its own access rules.
from odoo import api, fields, models
from odoo.addons.cd_contact_centre.models.fix_customer_360 import readable


class ResPartnerCx360(models.Model):
    _inherit = "res.partner"

    complaint_ids = fields.One2many("fix.complaint", "customer_id", string="Complaints")
    survey_ids = fields.One2many("fix.survey", "customer_id", string="Surveys")


class FixConversationOrder(models.Model):
    _inherit = "fix.conversation"

    service_order_id = fields.Many2one(
        "fix.service.order",
        string="Service Order",
        index=True,
        ondelete="set null",
        help="The repair this contact was about (D9). Set by the agent, or by a "
        "complaint raised from the conversation and linked to an order.",
    )

    @api.model
    def _fix_customer_360_extra(self, partner) -> dict:
        extra = super()._fix_customer_360_extra(partner)
        env = self.env
        if readable(env, "fix.complaint"):
            extra["complaints"] = [
                {
                    "ref": c.name,
                    "state": c.state,
                    "severity": c.severity or "",
                    "service_order": c.service_order_id.name or "",
                }
                for c in env["fix.complaint"].search(
                    [("customer_id", "=", partner.id)], order="id desc", limit=10
                )
            ]
        if readable(env, "fix.survey"):
            extra["surveys"] = [
                {
                    "service_order": s.service_order_id.name or "",
                    "state": s.state,
                    "rating": s.rating or "",
                    "nps": s.nps_score,
                }
                for s in env["fix.survey"].search(
                    [("customer_id", "=", partner.id)], order="id desc", limit=10
                )
            ]
        return extra


class FixComplaintConversationLink(models.Model):
    _inherit = "fix.complaint"

    def write(self, vals):
        result = super().write(vals)
        if vals.get("service_order_id"):
            # the conversation a complaint came from was about this order too.
            # Round-3 journeys CX3-2: read as the system once the caller's
            # write on the complaint went through (its role check): the CX
            # officer works complaints, not the contact centre's conversations
            convs = self.sudo().mapped("conversation_id").filtered(lambda c: not c.service_order_id)
            if convs:
                convs.sudo().write({"service_order_id": vals["service_order_id"]})
        return result


class FixServiceOrderCx360(models.Model):
    _inherit = "fix.service.order"

    complaint_ids = fields.One2many("fix.complaint", "service_order_id", string="Complaints")
    survey_ids = fields.One2many("fix.survey", "service_order_id", string="Surveys")
    conversation_ids = fields.One2many(
        "fix.conversation", "service_order_id", string="Contact-Centre Conversations"
    )


class FixArInvoiceCx360(models.Model):
    _inherit = "fix.ar.invoice"

    complaint_ids = fields.Many2many(
        "fix.complaint",
        compute="_compute_cx_360",
        string="Complaints on the Billed Order",
    )
    survey_ids = fields.Many2many(
        "fix.survey", compute="_compute_cx_360", string="Surveys on the Billed Order"
    )

    def _cx_source_order(self):
        self.ensure_one()
        if self.source_model == "fix.service.order" and self.source_id:
            return self.env["fix.service.order"].browse(self.source_id).exists()
        return self.env["fix.service.order"]

    def _compute_cx_360(self):
        for inv in self:
            order = inv._cx_source_order()
            inv.complaint_ids = order.complaint_ids if order else False
            inv.survey_ids = order.survey_ids if order else False
