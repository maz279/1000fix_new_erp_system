# Round-3 journeys D2 (P1 leak, owner decision 2): an employee's documents.
#
# ir.attachment grants access to a document when the caller may access the
# record it is attached to. Every internal user READS hr.employee (the public
# employee directory: name, department, work contacts), so every internal
# user also read - and downloaded through plain JSON-RPC - the documents
# attached to any colleague's employee record (contracts, NID scans, medical
# notes). The documents of an employee record (not its avatar / image
# fields) are now read by HR (hr.group_hr_user) and by the employee
# themselves only; the directory itself is unchanged.
from odoo import models
from odoo.exceptions import AccessError

HR_DOCUMENT_READERS = ("hr.group_hr_user",)


class IrAttachmentEmployeeDocuments(models.Model):
    _inherit = "ir.attachment"

    def _check_access(self, operation):
        res = super()._check_access(operation)
        if self.env.su or not self or self.env.is_system():
            return res
        user = self.env.user
        if any(user.has_group(g) for g in HR_DOCUMENT_READERS):
            return res
        forbidden = res[0] if res else self.browse()
        rest = (self - forbidden).sudo()
        docs = rest.filtered(
            lambda a: a.res_model == "hr.employee" and a.res_id and not a.res_field
        )
        if not docs:
            return res
        own = set(
            self.env["hr.employee"]
            .sudo()
            .with_context(active_test=False)
            .search([("user_id", "=", user.id), ("id", "in", docs.mapped("res_id"))])
            .ids
        )
        refused = docs.filtered(lambda a: a.res_id not in own)
        if not refused:
            return res
        forbidden = (forbidden | refused).with_env(self.env)

        def error_func():
            return AccessError(
                self.env._(
                    "An employee's documents are read by HR and by the employee only.\n\n"
                    "(Operation: %(operation)s, Records: %(records)s, User: %(user)s)",
                    operation=operation,
                    records=refused[:6].ids,
                    user=self.env.uid,
                )
            )

        return forbidden, (res[1] if res else error_func)
