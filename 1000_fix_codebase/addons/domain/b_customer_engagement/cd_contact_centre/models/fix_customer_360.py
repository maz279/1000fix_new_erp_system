# ERP readiness D9 (30 Nov 2026): the customer 360.
#
# The audit found the A03 records stranded: from a customer only the
# opportunities and consents were reachable, from a service order or an AR
# invoice nothing. Each module that owns an A03 record links it here:
#   cd_contact_centre  res.partner.conversation_ids        (this file)
#   cd_cx_feedback     complaints and surveys on the party, the service order
#                      and the AR invoice; conversations on the service order
#   cd_loyalty         loyalty accounts on the party, ledger lines on the
#                      service order, redemption receipts on the AR invoice
# The agent desk (conversation_detail) asks fix.conversation for the extra
# blocks through _fix_customer_360_extra, which each module extends, because
# this module cannot depend on the ones that load after it.
from odoo import api, fields, models


def readable(env, model):
    """True when the acting user may read `model` at all (ACL). Record
    rules still filter what a search returns."""
    return model in env and env[model].has_access("read")


class ResPartnerConversations(models.Model):
    _inherit = "res.partner"

    conversation_ids = fields.One2many(
        "fix.conversation", "customer_id", string="Contact-Centre Conversations"
    )


class FixConversation360(models.Model):
    _inherit = "fix.conversation"

    @api.model
    def _fix_customer_360_extra(self, partner) -> dict:
        """Extra customer-360 blocks for the agent desk, keyed by block name.
        Each module that owns an A03 record adds its own; a block the agent
        may not read is left out, never raised."""
        return {}
