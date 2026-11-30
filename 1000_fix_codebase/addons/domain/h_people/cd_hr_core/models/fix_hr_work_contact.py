# The employee's work contact is a SYSTEM record (ERP readiness, cx party
# rules): hr creates it from the employee's work email and phone. The party
# master (cd_party_master) refuses a party whose phone is not a Bangladesh
# mobile, or repeats another party's phone - right for customers, wrong for an
# employee whose work phone is an office landline or a shared switchboard
# number. The work contact is therefore created and kept in step as the
# system, under the party master's system-party context: the
# `fix_skip_party_dedup` key carrying an in-process token, which a JSON-RPC or
# P03 caller cannot forge (a plain `True` in the context is ignored).
from odoo import models


class HrEmployeeWorkContact(models.Model):
    _inherit = "hr.employee"

    def _fix_work_contact_ctx(self) -> dict:
        return self.env["res.partner"]._fix_system_party_context()

    def _create_work_contacts(self):
        return super(
            HrEmployeeWorkContact, self.sudo().with_context(**self._fix_work_contact_ctx())
        )._create_work_contacts()

    def _inverse_work_contact_details(self):
        return super(
            HrEmployeeWorkContact, self.with_context(**self._fix_work_contact_ctx())
        )._inverse_work_contact_details()
