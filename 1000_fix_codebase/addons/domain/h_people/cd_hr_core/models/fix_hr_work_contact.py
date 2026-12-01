# The employee's work contact is a SYSTEM record (ERP readiness, cx party
# rules): hr creates it from the employee's work email and phone. The party
# master (cd_party_master) refuses a party whose phone is not a Bangladesh
# mobile, or repeats another party's phone - right for customers, wrong for an
# employee whose work phone is an office landline or a shared switchboard
# number. The work contact is therefore created and kept in step as the
# system, under the party master's system-party context: the
# `fix_skip_party_dedup` key carrying an in-process token, which a JSON-RPC or
# P03 caller cannot forge (a plain `True` in the context is ignored).
#
# ERP readiness round 2 (N2): that bypass was applied to WHATEVER partner the
# employee's work_contact_id pointed at, and Odoo writes the work contact as
# superuser when the employee has no user. An HR officer pointed an employee
# at a customer and rewrote the customer's phone and e-mail through the
# employee form, past the party ACL, the D6 phone rule and the D1 duplicate
# check. Now:
# - the system-party context (and Odoo's sudo) apply only to the employee's
#   OWN internal work contact: the one hr created for it (stamped
#   fix_internal_work_contact), or the partner of the employee's own internal
#   user, and never to a customer / vendor / organisation;
# - work_contact_id cannot be pointed at any other party (refused);
# - a legacy link to another party is kept in step under the caller's own
#   rights, so the party ACL and the party checks decide.
from odoo import api, models
from odoo.exceptions import AccessError, UserError


class HrEmployeeWorkContact(models.Model):
    _inherit = "hr.employee"

    def _fix_work_contact_ctx(self) -> dict:
        return self.env["res.partner"]._fix_system_party_context()

    # ------------------------------------------------------------------ N2
    def _fix_owns_work_contact(self) -> bool:
        """True when this employee's work contact is its own internal one."""
        self.ensure_one()
        partner = self.sudo().work_contact_id
        if not partner or partner._fix_is_trading_party():
            return False
        if partner.fix_internal_work_contact:
            return True
        user = self.sudo().user_id
        return bool(user) and not user.share and partner == user.partner_id

    @api.model
    def _fix_check_work_contact_target(self, partner_id, user=None):
        """Refuse pointing an employee's work contact at a party that is not
        an internal work contact (a customer, a vendor, any other contact).
        The employee's own user's partner (Odoo's user link) is allowed.
        Superuser code (data loads, the hr create path) decides itself."""
        if self.env.su or not partner_id:
            return
        partner = self.env["res.partner"].sudo().browse(partner_id).exists()
        if not partner:
            return
        if user and partner == user.sudo().partner_id:
            return
        if partner.fix_internal_work_contact and not partner._fix_is_trading_party():
            return
        raise UserError(
            "%s is not an employee work contact. An employee's work contact is its own "
            "internal contact, created from the work phone and e-mail: it cannot be "
            "pointed at a customer, a vendor or any other party." % partner.display_name
        )

    @api.model_create_multi
    def create(self, vals_list):
        Users = self.env["res.users"]
        for vals in vals_list:
            if vals.get("work_contact_id"):
                self._fix_check_work_contact_target(
                    vals["work_contact_id"], Users.browse(vals.get("user_id") or [])
                )
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("work_contact_id") and not self.env.su:
            for employee in self:
                user = (
                    self.env["res.users"].browse(vals["user_id"])
                    if vals.get("user_id")
                    else employee.user_id
                )
                employee._fix_check_work_contact_target(vals["work_contact_id"], user)
        return super().write(vals)

    def _create_work_contacts(self):
        result = super(
            HrEmployeeWorkContact, self.sudo().with_context(**self._fix_work_contact_ctx())
        )._create_work_contacts()
        # the contacts hr just created are this path's own internal parties
        self.sudo().work_contact_id._guarded().write({"fix_internal_work_contact": True})
        return result

    def _inverse_work_contact_details(self):
        own = self.filtered(lambda e: not e.work_contact_id or e._fix_owns_work_contact())
        if own:
            super(
                HrEmployeeWorkContact, own.with_context(**self._fix_work_contact_ctx())
            )._inverse_work_contact_details()
        for employee in self - own:
            # Not the employee's own contact: no sudo, no system-party context.
            partner = employee.work_contact_id
            if len(partner.sudo().employee_ids) > 1:
                continue  # Odoo's rule: a shared contact is not rewritten
            try:
                partner.write({"email": employee.work_email, "phone": employee.work_phone})
            except AccessError:
                raise UserError(
                    "%s's work contact is %s, a party that is not the employee's own work "
                    "contact, and you may not change that party. Change the party itself, or "
                    "clear the employee's work contact so HR creates its own."
                    % (employee.name, partner.display_name)
                ) from None
        return None


class ResPartnerStaffContact(models.Model):
    _inherit = "res.partner"

    def _fix_internal_work_contacts(self):
        """N3: an employee's own internal user's partner is internal too (the
        work contact of an employee with a user), unless it trades."""
        internal = super()._fix_internal_work_contacts()
        for partner in self - internal:
            sudo = partner.sudo().with_context(active_test=False)
            if (
                sudo.employee_ids
                and any(not u.share for u in sudo.user_ids)
                and not partner._fix_is_trading_party()
            ):
                internal |= partner
        return internal
