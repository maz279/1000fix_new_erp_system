# The employee's work contact is a SYSTEM record (ERP readiness, cx party
# rules): hr creates it from the employee's work email and phone. The party
# master (cx stream) refuses a party whose phone is not a Bangladesh mobile, or
# repeats another party's phone - right for customers, wrong for an employee
# whose work phone is an office landline or a shared switchboard number. The
# work contact is therefore created and kept in step as the system, with the
# `fix_skip_party_dedup` context flag the party check honours.
from odoo import models

SKIP_PARTY_DEDUP = "fix_skip_party_dedup"


class HrEmployeeWorkContact(models.Model):
    _inherit = "hr.employee"

    def _create_work_contacts(self):
        return super(
            HrEmployeeWorkContact, self.sudo().with_context(**{SKIP_PARTY_DEDUP: True})
        )._create_work_contacts()

    def _inverse_work_contact_details(self):
        return super(
            HrEmployeeWorkContact, self.with_context(**{SKIP_PARTY_DEDUP: True})
        )._inverse_work_contact_details()
