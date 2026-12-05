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

from .fix_approval_engine import TIER_GROUP, TIER_ORDER

# Round 6 (owner decision "own tier + branch"): the DOFA tiers no longer read
# every request company-wide - 68 tier-1 holders read all payroll, settlement
# and leave approvals. A tier holder reads a request routed at or below their
# tier on a record of one of their operating units (`_approval_tier_scope`).
APPROVAL_READ_ALL_GROUPS = (
    "base.group_system",
    "cd_workflow_engine.group_doa_administrator",
    "cd_entity_config.group_platform_admin",
    # finance
    "account.group_account_manager",
    # compliance
    "cd_grc.group_grc_officer",
    # internal / external / security audit
    "cd_qms_process.group_qms_auditor",
    "cd_gl_ext.group_external_auditor",
    "cd_rbac_ext.group_security_auditor",
)


# Round 6 (PLAT4-2): groups that are capabilities, not roles (the P03 read
# scope's _NOT_A_ROLE): holding one does not make a user a reader "by role".
CAPABILITY_GROUPS = (
    "base.group_partner_manager",
    "base.group_allow_export",
    "base.group_multi_company",
    "base.group_multi_currency",
    "base.group_no_one",
    "base.group_sanitize_override",
    "base.group_private_addresses",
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
            # Round 6 (PLAT4-2): a register every employee reads (a reference
            # list, a self-service row) does not open its approvals to everyone
            if not self._approval_reads_model_by_role(model_name):
                continue
            try:
                readable = Model.with_context(active_test=False)._search([])
            except AccessError:
                continue
            domain |= Domain("res_model", "=", model_name) & Domain("res_id", "any!", readable)
        tiered = self._approval_tier_scope()
        if tiered is not None:
            domain |= tiered
        return domain

    @api.model
    def _approval_reads_model_by_role(self, model_name) -> bool:
        """The user reads `model_name` through an ACL row of a group beyond
        base.group_user (and what it implies): a role, not the read every
        employee has of a reference list or self-service register."""
        base = self.env.ref("base.group_user")
        everyone = set((base | base.sudo().all_implied_ids).ids)
        # capabilities every internal user may carry are not roles
        for xmlid in CAPABILITY_GROUPS:
            group = self.env.ref(xmlid, raise_if_not_found=False)
            if group:
                everyone.add(group.id)
        # Round 7 (PPL5-1 / SVC5-2): a DOFA tier is an approval limit, not a
        # role that reads the record - Tier 1 alone read 149 models' approvals
        everyone |= set(self._approval_tier_group_ids())
        roles = [g for g in self.env.user.sudo().all_group_ids.ids if g not in everyone]
        if not roles:
            return False
        self.env.cr.execute(
            SQL(
                """SELECT 1 FROM ir_model_access a JOIN ir_model m ON m.id = a.model_id
                    WHERE m.model = %s AND a.active AND a.perm_read AND a.group_id = ANY(%s)
                    LIMIT 1""",
                model_name,
                roles,
            )
        )
        return bool(self.env.cr.fetchone())

    @api.model
    def _approval_tier_group_ids(self):
        """Every cd_entity_config.group_dofa_tier_* group."""
        data = (
            self.env["ir.model.data"]
            .sudo()
            .search(
                [
                    ("module", "=", "cd_entity_config"),
                    ("model", "=", "res.groups"),
                    ("name", "=like", "group_dofa_tier_%"),
                ]
            )
        )
        return data.mapped("res_id")

    @api.model
    def _approval_user_tier(self):
        """The highest DOFA tier the current user holds, or None."""
        groups = self.env.user.sudo().all_group_ids
        best = None
        for tier in TIER_ORDER:
            group = TIER_GROUP.get(tier) and self.env.ref(
                TIER_GROUP[tier], raise_if_not_found=False
            )
            if group and group in groups:
                best = tier
        return best

    @api.model
    def _approval_head_office_units(self):
        """{company id: head-office operating unit} - the unit of a record
        that carries no operating unit (payroll, a company-wide settlement):
        the company's head-office branch (cd_gl_ext.default_branch_code)."""
        Branch = self.env.get("fix.branch")
        if Branch is None or "operating_unit_id" not in Branch._fields:
            return {}
        code = (
            self.env["ir.config_parameter"].sudo().get_param("cd_gl_ext.default_branch_code")
            or "HO"
        )
        out = {}
        for branch in Branch.sudo().with_context(active_test=False).search([("code", "=", code)]):
            if branch.operating_unit_id and branch.company_id:
                out.setdefault(branch.company_id.id, branch.operating_unit_id.id)
        return out

    @api.model
    def _approval_tier_units(self, head_office_units):
        """Round 7 (PPL5-1): the operating units of the tier clause. Every
        user is assigned the head-office unit (finance holds all of them), so
        "assigned units" is no branch at all: a holder's units are their
        default unit plus the assigned units other than the head office - the
        head office counts only for head-office staff (default = head office)."""
        user = self.env.user.sudo()
        if "operating_unit_ids" not in user._fields:
            return []
        default = (
            user.default_operating_unit_id.id
            if "default_operating_unit_id" in user._fields
            else False
        )
        assigned = set(user.operating_unit_ids.ids)
        if default and default in head_office_units:
            units = assigned | {default}
        else:
            units = assigned - set(head_office_units)
            if default:
                units.add(default)
        return sorted(units)

    @api.model
    def _approval_tier_scope(self):
        """Owner decision "own tier + branch" (round 6, narrowed in round 7):
        a DOFA tier holder reads a request routed WITH a tier at or below
        their highest tier whose record belongs to one of their own units
        (`_approval_tier_units`). An untiered request (group-routed access
        requests, SoD exceptions, IT / MDM changes) and a record that carries
        no operating unit (payroll, leave, contracts, exits) are never read
        through this clause. None when the user holds no tier."""
        tier = self._approval_user_tier()
        if not tier:
            return None
        units = self._approval_tier_units(set(self._approval_head_office_units().values()))
        if not units:
            return None
        allowed = TIER_ORDER[: TIER_ORDER.index(tier) + 1]
        at_tier = Domain("tier", "in", allowed)
        Request = self.env["fix.approval.request"].sudo()
        query = Request._search(at_tier)
        query.order = None
        self.env.cr.execute(
            query.select(SQL("DISTINCT %s", SQL.identifier(query.table, "res_model")))
        )
        by_record = Domain.FALSE
        for (model_name,) in self.env.cr.fetchall():
            Model = self.env.get(model_name)
            if Model is None or Model._abstract:
                continue
            Model = Model.sudo().with_context(active_test=False)
            ou_field = Model._fields.get("operating_unit_id")
            branch_field = Model._fields.get("branch_id")
            if ou_field is not None and ou_field.comodel_name == "operating.unit":
                path = "operating_unit_id"
            elif branch_field is not None and branch_field.comodel_name == "fix.branch":
                path = "branch_id.operating_unit_id"
            else:
                continue  # no unit on the record: not readable by tier
            try:
                local = Model._search([(path, "in", units)])
            except (ValueError, KeyError):
                continue
            by_record |= Domain("res_model", "=", model_name) & Domain("res_id", "any!", local)
        return at_tier & by_record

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
