# M65 translation review through the approval engine (owner decision 4,
# 30 Nov 2026: every approve button goes through the M63 engine).
#
# A translation was approved by one press of any language steward. It is now a
# routed request: Request Approval sends it to the MDM Domain Stewards (never
# the translator, the requester or the creator), the native-speaker review is
# decided from the reviewer's M63 inbox, and action_approve runs there in the
# reviewer's environment, so the second-person, machine-translation, stale-
# source and installed-language checks all still apply. No money: the engine's
# single-tier path (the coded `_approval_group`) decides who is asked.
from odoo import fields, models

from .fix_m65_capture import MIN_NOTE, PLATFORM_ADMIN_GROUP, STEWARD_GROUP, SYSTEM_GROUP


class FixTranslationEntryRouted(models.Model):
    _name = "fix.translation.entry"
    # the approvable mixin FIRST: it sits in front of the guard mixin the model
    # already carries (after it, Python finds no consistent method order)
    _inherit = ["fix.approvable.mixin", "fix.translation.entry"]

    _approval_domain = "translation_review"
    _approval_apply_method = "action_approve"
    _approval_group = STEWARD_GROUP
    _approval_routed = True

    def _approval_needed(self) -> bool:
        self.ensure_one()
        return self.state == "submitted"

    def _approval_excluded(self):
        """BRU-GLO-07: a second person reviews - never the translator."""
        return super()._approval_excluded() | self.sudo().translated_by_id

    def _approval_holders(self, group):
        """A language steward is an MDM Domain Steward or a platform
        administrator (_is_language_steward): both are asked."""
        users = super()._approval_holders(group)
        for xmlid in (PLATFORM_ADMIN_GROUP, SYSTEM_GROUP):
            extra = self.env.ref(xmlid, raise_if_not_found=False)
            if extra:
                users |= super()._approval_holders(extra)
        return users

    def _approval_apply(self):
        """The review note is the reviewer's own inbox comment (the engine
        hands it over: _approval_decision_comment) when it says what was
        checked (MIN_NOTE characters). Otherwise it records that the reviewer
        approved it in the inbox, with the request's justification (what the
        translator asked them to check) and any short comment they gave."""
        comment = self._approval_decision_comment()
        if len(comment) >= MIN_NOTE:
            return self.action_approve(note=comment[:250])
        req = self.sudo().approval_request_id
        note = "Native-speaker review approved by %s in the approval inbox (%s)%s%s" % (
            self.env.user.name,
            req.name or "M63",
            (": %s" % req.justification) if req.justification else "",
            (" - reviewer: %s" % comment) if comment else "",
        )
        return self.action_approve(note=note[:250])

    def action_approve(self, note=None):
        self._approval_assert_routed()
        return super().action_approve(note=note)

    def _approval_on_rejected(self, comment):
        for rec in self.sudo().filtered(lambda r: r.state == "submitted"):
            rec._guarded().write(
                {
                    "state": "rejected",
                    "reviewed_by_id": self.env.uid,
                    "reviewed_on": fields.Datetime.now(),
                    "review_note": ((comment or "").strip() or "Rejected in the inbox")[:250],
                }
            )
        return super()._approval_on_rejected(comment)


class FixApprovalMatrixTranslation(models.Model):
    _inherit = "fix.approval.matrix"

    decision_domain = fields.Selection(
        selection_add=[("translation_review", "Translation Review")],
        ondelete={"translation_review": "cascade"},
    )
