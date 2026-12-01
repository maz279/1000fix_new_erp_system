# ERP readiness int5 (2 Dec 2026, owner decision 2 - decided): a requester reads
# the purchase orders raised from their OWN requisitions, read only, through the
# requisition link - not the PO register. The global rules in
# security/fix_requisition_rules.xml ask this helper whether the caller works
# the register through a role; anyone else is held to their own requisitions.
from odoo import models


class ResUsers(models.Model):
    _inherit = "res.users"

    def fix_works_register(self, model_name):
        """True when this user holds a role (a group outside the internal-user
        baseline) carrying a read ACL on `model_name`, is an administrator, or
        is not an internal user (portal users are scoped by their own rules).
        Derived from the access rows, never from a list kept here."""
        self.ensure_one()
        user = self.sudo()
        if not user._is_internal() or user.has_group("base.group_system"):
            return True
        baseline = set(self.env.ref("base.group_user").sudo().all_implied_ids.ids)
        groups = sorted(set(user.all_group_ids.ids) - baseline)
        if not groups:
            return False
        self.env.cr.execute(
            """
            SELECT 1
              FROM ir_model_access a
              JOIN ir_model m ON m.id = a.model_id
             WHERE a.active AND a.perm_read
               AND a.group_id = ANY(%s)
               AND m.model = %s
             LIMIT 1
            """,
            (groups, model_name),
        )
        return bool(self.env.cr.fetchone())
