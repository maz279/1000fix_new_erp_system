# M29 approvals through the approval engine (owner decision 4, 30 Nov 2026:
# every approve button goes through the M63 engine).
#
# cd_rbac_ext cannot depend on cd_workflow_engine (the engine depends on
# cd_rbac_ext), so the routing of its three approvals lives here, next to the
# other workspace extensions of the M29 models (fix_jml_event_permissions.py):
#
#   fix.access.request      Access Approver or the requester's manager decides
#   fix.privileged.session  an Access Approver decides (never the holder)
#   fix.sod.mitigation      an SoD Exception Approver (CFO / CTO) decides
#
# Each is now a routed request: Request Approval sends it to the holders of the
# deciding group (minus the requester, the creator and the beneficiary), the
# decision is taken from the approver's M63 inbox, and the record's own approve
# method runs there in the approver's environment, so every check it made
# before (authority, never the requester or the beneficiary, the window, the
# state) still applies. None of them carries money: the engine's single-tier
# path (the coded `_approval_group`) decides who is asked. A rejection in the
# inbox rejects the record with the inbox comment as its reason.
from odoo import fields, models

ACCESS_APPROVER = "cd_rbac_ext.group_access_approver"
SOD_EXCEPTION_APPROVER = "cd_rbac_ext.group_fix_sod_exception_approver"


def _as_authority(records):
    """A delegate decides on the absent approver's authority (M63
    substitution): the record's own authority check runs as the principal."""
    task = records._approval_task()
    if task and task.on_behalf_of_id and not records.env.su:
        return records.with_user(task.on_behalf_of_id)
    return records


class FixAccessRequestRouted(models.Model):
    _name = "fix.access.request"
    # the approvable mixin FIRST: it sits in front of the guard mixin the model
    # already carries (after it, Python finds no consistent method order)
    _inherit = ["fix.approvable.mixin", "fix.access.request"]

    _approval_domain = "access_request"
    _approval_apply_method = "action_approve"
    _approval_group = ACCESS_APPROVER
    _approval_routed = True

    def _approval_needed(self) -> bool:
        self.ensure_one()
        return self.state == "submitted"

    def _approval_excluded(self):
        """The beneficiary never decides their own access (X1)."""
        rec = self.sudo()
        return super()._approval_excluded() | rec.user_id | rec.requested_by_id

    def _approval_holders(self, group):
        """Access Approvers, and the requester's people managers, who may
        decide an access request too (X1)."""
        users = super()._approval_holders(group)
        managers = self._requester_managers(self.sudo().requested_by_id).filtered(
            lambda u: u.active and not u.share
        )
        return users | (managers - self._approval_excluded())

    def _assert_decider(self, rec):
        authority = _as_authority(rec)
        if authority is rec:
            return super()._assert_decider(rec)
        return super(FixAccessRequestRouted, authority)._assert_decider(rec)

    def action_approve(self):
        self._approval_assert_routed()
        return super().action_approve()

    def _approval_on_rejected(self, comment):
        for rec in self.filtered(lambda r: r.state == "submitted"):
            rec._guarded().write(
                {
                    "state": "rejected",
                    "approver_id": self.env.user.id,
                    "decided_on": fields.Datetime.now(),
                    "decision_note": (comment or "").strip()[:250] or False,
                }
            )
            rec._fix_audit_decision("access_rejected", rec, comment)
        return super()._approval_on_rejected(comment)


class FixPrivilegedSessionRouted(models.Model):
    _name = "fix.privileged.session"
    # the approvable mixin FIRST: it sits in front of the guard mixin the model
    # already carries (after it, Python finds no consistent method order)
    _inherit = ["fix.approvable.mixin", "fix.privileged.session"]

    _approval_domain = "privileged_session"
    _approval_apply_method = "action_approve"
    _approval_group = ACCESS_APPROVER
    _approval_routed = True

    def _approval_needed(self) -> bool:
        self.ensure_one()
        return self.state == "requested"

    def _approval_excluded(self):
        """Nobody approves their own privileged session."""
        return super()._approval_excluded() | self.sudo().user_id

    def _fix_assert_approver(self):
        authority = _as_authority(self)
        if authority is self:
            return super()._fix_assert_approver()
        return super(FixPrivilegedSessionRouted, authority)._fix_assert_approver()

    def action_approve(self):
        self._approval_assert_routed()
        return super().action_approve()

    def _approval_on_rejected(self, comment):
        for rec in self.sudo().filtered(lambda r: r.state == "requested"):
            rec._guarded().write(
                {
                    "state": "rejected",
                    "approver_id": self.env.uid,
                    "decided_on": fields.Datetime.now(),
                    "decision_note": (comment or "").strip()[:250] or False,
                }
            )
            self.env["fix.security.audit"].log_event(
                "session_rejected",
                "fix.privileged.session,%d" % rec.id,
                "privileged session %s refused by %s in the approval inbox: %s"
                % (rec.name, self.env.user.name, comment or ""),
            )
        return super()._approval_on_rejected(comment)


class FixSodMitigationRouted(models.Model):
    _name = "fix.sod.mitigation"
    # the approvable mixin FIRST: it sits in front of the guard mixin the model
    # already carries (after it, Python finds no consistent method order)
    _inherit = ["fix.approvable.mixin", "fix.sod.mitigation"]

    _approval_domain = "sod_exception"
    _approval_apply_method = "action_approve"
    _approval_group = SOD_EXCEPTION_APPROVER
    _approval_routed = True

    def _approval_needed(self) -> bool:
        self.ensure_one()
        return self.state == "draft"

    def _approval_excluded(self):
        """FR-SEC-024: neither the grantee nor the requester approves."""
        rec = self.sudo()
        return super()._approval_excluded() | rec.user_id | rec.requested_by_id

    def _fix_assert_approver(self):
        authority = _as_authority(self)
        if authority is self:
            return super()._fix_assert_approver()
        return super(FixSodMitigationRouted, authority)._fix_assert_approver()

    def action_approve(self):
        self._approval_assert_routed()
        return super().action_approve()

    def _approval_on_rejected(self, comment):
        for rec in self.sudo().filtered(lambda r: r.state == "draft"):
            rec._guarded().write(
                {
                    "state": "rejected",
                    "approved_by_id": self.env.uid,
                    "decided_on": fields.Datetime.now(),
                }
            )
            rec.message_post(body="Rejected in the approval inbox: %s" % (comment or ""))
        return super()._approval_on_rejected(comment)


class FixApprovalMatrixM29(models.Model):
    _inherit = "fix.approval.matrix"

    decision_domain = fields.Selection(
        selection_add=[
            ("access_request", "Access Request"),
            ("privileged_session", "Privileged Session"),
            ("sod_exception", "SoD Exception"),
        ],
        ondelete={
            "access_request": "cascade",
            "privileged_session": "cascade",
            "sod_exception": "cascade",
        },
    )
