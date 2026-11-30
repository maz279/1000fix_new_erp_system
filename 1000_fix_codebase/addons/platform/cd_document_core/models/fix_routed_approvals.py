# M24 approvals through the approval engine (owner decision 4, 30 Nov 2026:
# every approve button goes through the M63 engine).
#
# A disposal batch (FR-DMS-038, SOD-23) and a template version (FR-DMS-021,
# BRU-DMS-09) were approved by one press of whoever held the group. They are now
# routed requests: the request goes to the holders of the deciding group (minus
# the preparer, the requester and the last editor), the decision is taken from
# the approver's M63 inbox, and the record's own approve method runs there in
# the approver's environment, so its group, state and maker != checker checks
# still apply. Neither record carries money: the engine's single-tier path
# (the coded `_approval_group`) decides who is asked.
from odoo import fields, models

from .fix_document_capture import CONTROLLER_GROUP, DISPOSAL_APPROVER_GROUP


class FixDisposalBatchRouted(models.Model):
    _name = "fix.disposal.batch"
    # the approvable mixin FIRST: it sits in front of the guard mixin the model
    # already carries (after it, Python finds no consistent method order)
    _inherit = ["fix.approvable.mixin", "fix.disposal.batch"]

    _approval_domain = "disposal_batch"
    _approval_apply_method = "action_approve"
    _approval_group = DISPOSAL_APPROVER_GROUP
    _approval_routed = True

    def _approval_needed(self) -> bool:
        self.ensure_one()
        return self.state == "under_review"

    def _approval_excluded(self):
        """SOD-23: whoever prepared the batch never approves it."""
        return super()._approval_excluded() | self.sudo().prepared_by_id

    def action_submit(self):
        """Submitting a batch for review IS asking for its approval: the
        request is routed in the same step, so a batch never waits under
        review with nobody asked."""
        result = super().action_submit()
        for rec in self:
            if rec.state == "under_review" and rec.approval_state != "pending":
                rec.action_request_approval()
        return result

    def action_approve(self):
        self._approval_assert_routed()
        return super().action_approve()

    def _approval_on_rejected(self, comment):
        """A rejection in the inbox rejects the batch, with the reason."""
        for rec in self.sudo().filtered(lambda r: r.state == "under_review"):
            rec._guarded().write(
                {"state": "rejected", "outcome_note": (comment or "").strip() or "Rejected"}
            )
            rec.message_post(body="Rejected in the approval inbox: %s" % (comment or ""))
        return super()._approval_on_rejected(comment)


class FixDocumentTemplateRouted(models.Model):
    _name = "fix.document.template"
    # the approvable mixin FIRST: it sits in front of the guard mixin the model
    # already carries (after it, Python finds no consistent method order)
    _inherit = ["fix.approvable.mixin", "fix.document.template"]

    _approval_domain = "document_template"
    _approval_apply_method = "action_approve"
    _approval_group = CONTROLLER_GROUP
    _approval_routed = True

    def _approval_needed(self) -> bool:
        self.ensure_one()
        return self.state == "draft"

    def _approval_excluded(self):
        """BRU-DMS-09: the author and the last editor never approve the version."""
        return super()._approval_excluded() | self.sudo().last_edited_by_id

    def action_approve(self):
        self._approval_assert_routed()
        return super().action_approve()


class FixApprovalMatrixDocuments(models.Model):
    _inherit = "fix.approval.matrix"

    decision_domain = fields.Selection(
        selection_add=[
            ("disposal_batch", "Disposal Batch"),
            ("document_template", "Document Template Version"),
        ],
        ondelete={"disposal_batch": "cascade", "document_template": "cascade"},
    )
