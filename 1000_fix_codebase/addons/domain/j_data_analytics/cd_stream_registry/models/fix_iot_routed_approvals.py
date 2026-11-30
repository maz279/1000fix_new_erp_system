# M48 maintenance windows through the approval engine (owner decision 4,
# 30 Nov 2026: every approve button goes through the M63 engine).
#
# A maintenance window suppresses alerts for a device, so it needs a named
# approver other than the requester (BRU-IOT-16). Requesting it now routes the
# request to the IoT Managers (never the requester or the creator); the manager
# decides from the M63 inbox and action_approve runs there in the manager's
# environment, so its role and requester checks still apply. No money: the
# engine's single-tier path (the coded `_approval_group`) decides who is asked.
from odoo import fields, models

from .fix_iot_ops import IOT_MANAGER


class FixIotMaintenanceWindowRouted(models.Model):
    _name = "fix.iot.maintenance.window"
    # the approvable mixin FIRST: it sits in front of the guard mixin the model
    # already carries (after it, Python finds no consistent method order)
    _inherit = ["fix.approvable.mixin", "fix.iot.maintenance.window"]

    _approval_domain = "iot_maintenance_window"
    _approval_apply_method = "action_approve"
    _approval_group = IOT_MANAGER
    _approval_routed = True

    def _approval_needed(self) -> bool:
        self.ensure_one()
        return self.state == "requested"

    def _approval_excluded(self):
        return super()._approval_excluded() | self.sudo().requested_by

    def action_request(self):
        """Requesting a window IS asking for its approval: routed in the same step."""
        result = super().action_request()
        for rec in self:
            if rec.state == "requested" and rec.approval_state != "pending":
                rec.action_request_approval()
        return result

    def action_approve(self):
        self._approval_assert_routed()
        return super().action_approve()

    def _approval_on_rejected(self, comment):
        for rec in self.sudo().filtered(lambda r: r.state == "requested"):
            rec._guarded().write(
                {
                    "state": "cancelled",
                    "cancelled_by": self.env.uid,
                    "cancel_reason": ("Rejected in the approval inbox: %s" % (comment or ""))[:250],
                }
            )
        return super()._approval_on_rejected(comment)


class FixApprovalMatrixIotWindow(models.Model):
    _inherit = "fix.approval.matrix"

    decision_domain = fields.Selection(
        selection_add=[("iot_maintenance_window", "IoT Maintenance Window")],
        ondelete={"iot_maintenance_window": "cascade"},
    )
