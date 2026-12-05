# ERP readiness round 7 (PLAT5-5, joins PPL5-2): the stock rule
# hr.ir_rule_res_partner_bank_internal_users lets an internal user read only
# bank accounts of partners who are not employees - so an employee could not
# read their own salary account (record rule refusal on read()). The own-
# record rule (security/fix_partner_bank_own_rule.xml, base.group_user, OR'ed
# with the stock rule) opens exactly the user's own accounts; the vendor rule
# is not edited and every other employee's account stays refused.
from odoo import api, models


class ResUsersOwnBankHolders(models.Model):
    _inherit = "res.users"

    @api.private
    def fix_own_bank_holder_ids(self) -> list:
        """The partners whose bank accounts are this user's own: their partner
        and their employees' work contacts (read as a system step)."""
        user = self.sudo()
        own = {user.partner_id.id}
        if "employee_ids" in user._fields:
            own |= set(
                user.with_context(active_test=False).employee_ids.mapped("work_contact_id").ids
            )
        return sorted(i for i in own if i)
