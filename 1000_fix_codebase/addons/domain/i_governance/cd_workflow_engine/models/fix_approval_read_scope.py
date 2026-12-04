# ERP readiness round 5 (owner decision 2, read scope role-based): approval
# requests and their history carry amounts, requesters and decisions, and a
# plain employee (base.group_user) used to read every one of them - the ACL row
# stays because every approvable record's form shows `approval_request_id`.
#
# The scope is record-level, not a static domain rule: a user reads a request
# (and its history) only when they
#   * can read the record it approves (res_model / res_id, in their own rights,
#     so every approvable form keeps its approval panel), or
#   * requested it, decided it, are an assignee / delegate of one of its tasks
#     or appear on its history (the requester and the M63 inbox), or
#   * hold an approver / auditor role (DOFA tiers, finance, compliance,
#     internal / external / security audit, DoA administration, admin).
#
# It is enforced in `_search` (search, search_read, read_group, JSON-RPC) and
# in `_check_access` (read by id: fetch, browse().read, web_read).
import functools

from odoo import api, models
from odoo.exceptions import AccessError
from odoo.fields import Domain
from odoo.tools import SQL

APPROVAL_READ_ALL_GROUPS = (
    "base.group_system",
    "cd_workflow_engine.group_doa_administrator",
    "cd_entity_config.group_platform_admin",
    # every DOFA tier (tiers 2-5 imply tier 1)
    "cd_entity_config.group_dofa_tier_1",
    # finance
    "account.group_account_manager",
    # compliance
    "cd_grc.group_grc_officer",
    # internal / external / security audit
    "cd_qms_process.group_qms_auditor",
    "cd_gl_ext.group_external_auditor",
    "cd_rbac_ext.group_security_auditor",
)


class FixApprovalReadScopeMixin(models.AbstractModel):
    _name = "fix.approval.read.scope.mixin"
    _description = "Approval read scope (round 5)"

    @api.model
    def _approval_reads_all(self) -> bool:
        """The current user holds an approver / auditor role (or is the
        superuser / an environment in sudo)."""
        if self.env.su:
            return True
        groups = self.env.user.sudo().all_group_ids
        for xmlid in APPROVAL_READ_ALL_GROUPS:
            group = self.env.ref(xmlid, raise_if_not_found=False)
            if group and group in groups:
                return True
        return False

    @api.model
    def _approval_request_scope(self) -> Domain:
        """The fix.approval.request rows the current user reads, as a domain
        whose sub-queries were built in the user's own rights."""
        uid = self.env.uid
        Task = self.env["fix.workflow.task"].sudo().with_context(active_test=False)
        mine = Task._search(
            Domain("assigned_user_id", "=", uid)
            | Domain("on_behalf_of_id", "=", uid)
            | Domain("assigned_to_id.user_id", "=", uid)
        )
        History = self.env["fix.approval.history"].sudo()
        acted = History._search(Domain("user_id", "=", uid) | Domain("on_behalf_of_id", "=", uid))
        domain = (
            Domain("requested_by_id", "=", uid)
            | Domain("decided_by_id", "=", uid)
            | Domain("on_behalf_of_id", "=", uid)
            | Domain("id", "any!", mine.subselect("request_id"))
            | Domain("id", "any!", acted.subselect("request_id"))
        )
        # the records the user can read, model by model, in their own rights
        self.env["fix.approval.request"].flush_model(["res_model"])
        self.env.cr.execute(SQL("SELECT DISTINCT res_model FROM fix_approval_request"))
        for (model_name,) in self.env.cr.fetchall():
            Model = self.env.get(model_name)
            if Model is None or Model._abstract or not Model.browse().has_access("read"):
                continue
            try:
                readable = Model.with_context(active_test=False)._search([])
            except AccessError:
                continue
            domain |= Domain("res_model", "=", model_name) & Domain("res_id", "any!", readable)
        return domain

    def _approval_scope_check(self, operation, result):
        """Shared `_check_access` tail: the rows of self outside the scope."""
        if result or operation != "read" or self._approval_reads_all():
            return result
        ids = [i for i in self._ids if isinstance(i, int)]
        if not ids:
            return result
        allowed = (
            self.sudo()
            .with_context(active_test=False)
            .search(Domain("id", "in", ids) & self._approval_scope_domain())
        )
        forbidden = self.browse(set(ids) - set(allowed.ids))
        if not forbidden:
            return None
        return forbidden, functools.partial(
            self.env["ir.rule"]._make_access_error, operation, forbidden
        )

    def _approval_scope_domain(self) -> Domain:
        raise NotImplementedError


class FixApprovalRequest(models.Model):
    _name = "fix.approval.request"
    _inherit = ["fix.approval.request", "fix.approval.read.scope.mixin"]

    def _approval_scope_domain(self) -> Domain:
        return self._approval_request_scope()

    @api.model
    def _search(
        self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False
    ):
        if not (self.env.su or bypass_access) and not self._approval_reads_all():
            domain = Domain(domain) & self._approval_request_scope()
        return super()._search(
            domain, offset, limit, order, active_test=active_test, bypass_access=bypass_access
        )

    def _check_access(self, operation):
        return self._approval_scope_check(operation, super()._check_access(operation))


class FixApprovalHistory(models.Model):
    _name = "fix.approval.history"
    _inherit = ["fix.approval.history", "fix.approval.read.scope.mixin"]

    def _approval_scope_domain(self) -> Domain:
        # the history of a request the user reads, or a row they wrote
        Request = self.env["fix.approval.request"].sudo()
        readable = Request._search(self._approval_request_scope())
        uid = self.env.uid
        return (
            Domain("request_id", "any!", readable)
            | Domain("user_id", "=", uid)
            | Domain("on_behalf_of_id", "=", uid)
        )

    @api.model
    def _search(
        self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False
    ):
        if not (self.env.su or bypass_access) and not self._approval_reads_all():
            domain = Domain(domain) & self._approval_scope_domain()
        return super()._search(
            domain, offset, limit, order, active_test=active_test, bypass_access=bypass_access
        )

    def _check_access(self, operation):
        return self._approval_scope_check(operation, super()._check_access(operation))


class FixWorkflowTask(models.Model):
    """ERP readiness round 6 (PPL4 NEW-1): approval tasks carry the request's
    amount, record name, requester and justification as related fields
    (computed in sudo), and every internal user read every task over JSON-RPC.
    A user now reads a task only when they are its assignee or delegate, its
    requester, can read its request (the round-5 scope above), or hold an
    approver / auditor role. The M63 inbox (the caller's own tasks) and the
    approvable forms' task lists keep working."""

    _name = "fix.workflow.task"
    _inherit = ["fix.workflow.task", "fix.approval.read.scope.mixin"]

    def _approval_scope_domain(self) -> Domain:
        uid = self.env.uid
        Request = self.env["fix.approval.request"].sudo()
        readable = Request._search(self._approval_request_scope())
        Task = self.env["fix.workflow.task"].sudo().with_context(active_test=False)
        # built in sudo: the employee path (assigned_to_id.user_id) must not
        # depend on the caller's hr.employee rights
        scope = Task._search(
            Domain("assigned_user_id", "=", uid)
            | Domain("on_behalf_of_id", "=", uid)
            | Domain("assigned_to_id.user_id", "=", uid)
            | Domain("request_id.requested_by_id", "=", uid)
            | Domain("request_id", "any!", readable)
        )
        return Domain("id", "in", scope)

    @api.model
    def _search(
        self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False
    ):
        if not (self.env.su or bypass_access) and not self._approval_reads_all():
            domain = Domain(domain) & self._approval_scope_domain()
        return super()._search(
            domain, offset, limit, order, active_test=active_test, bypass_access=bypass_access
        )

    def _check_access(self, operation):
        return self._approval_scope_check(operation, super()._check_access(operation))
