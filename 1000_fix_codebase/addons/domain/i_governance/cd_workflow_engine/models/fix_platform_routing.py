# fix_platform_routing - the two cd_entity_config decisions on the M63 engine
# (ERP readiness, owner decision 4: every approve method goes through the
# approval engine).
#
# fix.org.change (BRU-ADM-08) and fix.dr.drill (BRU-ADM-18) are second-
# Platform-Admin decisions that ran directly on whoever pressed the button.
# cd_entity_config cannot inherit fix.approvable.mixin: this module depends on
# it (a cycle). The engine extends them here instead, as it extends every
# fix.dofa.mixin model: the record is routed as a request when it is raised,
# the maker never decides it, and the decision is taken from the inbox.
from odoo import api, fields, models
from odoo.exceptions import UserError

PLATFORM_ADMIN_GROUP = "cd_entity_config.group_platform_admin"

PLATFORM_DECISION_DOMAINS = [
    ("platform_org_change", "Platform: Organisation Change"),
    ("platform_dr_drill", "Platform: DR Drill Sign-Off"),
]


class FixApprovalMatrixPlatform(models.Model):
    _inherit = "fix.approval.matrix"

    decision_domain = fields.Selection(
        selection_add=PLATFORM_DECISION_DOMAINS,
        ondelete={key: "cascade" for key, _label in PLATFORM_DECISION_DOMAINS},
    )


class FixPlatformRoutedMixin(models.AbstractModel):
    """A platform record raised by one Platform Admin and decided, from the
    inbox, by another."""

    _name = "fix.platform.routed.mixin"
    _inherit = ["fix.approvable.mixin"]
    _description = "Routed Platform Decision (M63)"

    _approval_routed = True
    _approval_group = PLATFORM_ADMIN_GROUP
    # the state in which the record awaits its decision
    _platform_pending_state = None

    def _approval_needed(self) -> bool:
        return all(rec.state == self._platform_pending_state for rec in self)

    def _platform_route_new(self):
        """Raise the request for records a person just created. Superuser code
        (seeds, imports, crons) creates without a request; such a record is
        routed by an explicit Request Approval."""
        if not self.env.su:
            self.action_request_approval()

    def _platform_screen_decide(self):
        """The record's own approve button, outside an inbox task: decide the
        caller's open task for it. True when it did."""
        if self.env.su or self._approval_task():
            return False
        Task = self.env["fix.workflow.task"]
        for rec in self:
            req = rec.sudo().approval_request_id
            task = req.task_ids.filtered(
                lambda t: t.state == "pending"
                and (t.assigned_user_id or t.assigned_to_id.user_id) == self.env.user
            )[:1]
            if rec.approval_state != "pending" or not task or req.state != "pending":
                raise UserError(
                    "%s is decided from the approver's inbox (a second Platform Admin). "
                    "It is not awaiting your decision." % rec.display_name
                )
            Task.browse(task.id).action_approve()
        return True


class FixOrgChangeRouted(models.Model):
    _name = "fix.org.change"
    _inherit = ["fix.platform.routed.mixin", "fix.org.change"]

    _approval_domain = "platform_org_change"
    _approval_apply_method = "action_approve"
    _platform_pending_state = "proposed"

    def _approval_pinned_fields(self) -> set:
        # what the approval covered: the branch, the change and its date
        return super()._approval_pinned_fields() | {
            name
            for name in (
                "branch_id",
                "change_type",
                "new_name",
                "new_name_bn",
                "new_zone_id",
                "new_address_id",
                "effective_from",
            )
            if name in self._fields
        }

    @api.model_create_multi
    def create(self, vals_list):
        changes = super().create(vals_list)
        changes._platform_route_new()
        return changes

    def action_approve(self):
        if self._platform_screen_decide():
            return True
        self._approval_assert_routed()
        return super().action_approve()

    def _approval_on_rejected(self, comment):
        for rec in self.filtered(lambda r: r.state == "proposed"):
            rec.sudo()._guarded().write(
                {"state": "rejected", "reject_reason": (comment or "").strip() or "Rejected"}
            )
            rec.sudo()._audit("org.change_rejected")


class FixDrDrillRouted(models.Model):
    _name = "fix.dr.drill"
    _inherit = ["fix.platform.routed.mixin", "fix.dr.drill"]

    _approval_domain = "platform_dr_drill"
    _approval_apply_method = "action_sign_off"
    _platform_pending_state = "recorded"

    def _approval_pinned_fields(self) -> set:
        # what the sign-off covered: the documented result
        return super()._approval_pinned_fields() | {
            name
            for name in (
                "scenario",
                "drill_date",
                "rpo_met",
                "rto_met",
                "issues_found",
                "rpo_achieved_min",
                "rto_achieved_min",
            )
            if name in self._fields and self._fields[name].store
        }

    @api.model_create_multi
    def create(self, vals_list):
        drills = super().create(vals_list)
        drills._platform_route_new()
        return drills

    def action_sign_off(self):
        if self._platform_screen_decide():
            return True
        self._approval_assert_routed()
        return super().action_sign_off()
