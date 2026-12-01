# cd_hr_core — the A09 approval spine (A09 workflow audit B3, B4, B5, C1).
#
# The audit found no A09 document routed for approval: leave, attendance,
# transfer, exit, requisition, offer, JSA, certification, incentive, bonus,
# WPPF and off-cycle were approved by whoever pressed the button, usually the
# person who raised them, and a state write skipped even that. This mixin puts
# every A09 approval on the M63 engine (fix.approvable.mixin) with the rules an
# HR system needs on top of it:
#
#   * routed only: the record's approve method runs from an inbox task, never
#     directly (`_approval_routed`);
#   * self, initiator and SUBJECT exclusion: the requester, the creator, the
#     preparer and the employee the record is about never decide it. When
#     everyone is excluded the request is refused, never skipped;
#   * line manager first (`_approval_manager_first`): leave and attendance go
#     to the subject's manager, then to the role group when there is none;
#   * a DOFA tier only once the business has ruled one: until a
#     fix.dofa.ladder is in force for the model, the role approver decides.
#     The amounts that need a director are a policy decision (A09 report §7.2),
#     not something to type into code.
from odoo import fields, models
from odoo.exceptions import UserError

# Decision domains for the M63 rule book (fix.approval.matrix). A row with one
# of these keys sets the SLA, voting policy, escalation and approver group for
# that kind of HR decision without a code change.
PEOPLE_DECISION_DOMAINS = [
    ("hr_master_change", "HR: Sensitive Master-Data Change"),
    ("hr_contract", "HR: Employment Contract"),
    ("hr_movement", "HR: Transfer / Promotion"),
    ("hr_exit", "HR: Exit and Final Settlement"),
    ("hr_disciplinary", "HR: Disciplinary Action"),
    ("hr_leave", "HR: Leave"),
    ("hr_attendance", "HR: Attendance Exception / Overtime"),
    ("hr_payroll_release", "HR: Payroll Release"),
    ("hr_offcycle", "HR: Off-Cycle Payment"),
    ("hr_bonus", "HR: Festival Bonus Run"),
    ("hr_wppf", "HR: WPPF Allocation"),
    ("hr_incentive", "HR: Incentive Run / Recognition"),
    ("hr_review", "HR: Performance Review Calibration"),
    ("hr_requisition", "HR: Job Requisition"),
    ("hr_offer", "HR: Job Offer"),
    ("hr_background_check", "HR: Background Check Clearance"),
    ("hr_certification", "HR: Certification Grant / Waiver"),
    ("hr_hse", "HR: HSE Approval (JSA, Incident Closure)"),
    # ERP readiness (owner decision 4): the approvals routed in this wave
    ("hr_payroll_register", "HR: Payroll Register (PF Membership, Opening Gratuity)"),
    ("hr_referral_reward", "HR: Referral Reward"),
    ("hr_kpi_definition", "HR: KPI Definition"),
]


class FixApprovalMatrixPeople(models.Model):
    _inherit = "fix.approval.matrix"

    decision_domain = fields.Selection(
        selection_add=PEOPLE_DECISION_DOMAINS,
        ondelete={key: "cascade" for key, _label in PEOPLE_DECISION_DOMAINS},
    )


class FixPeopleApprovalMixin(models.AbstractModel):
    """An A09 record whose approval is a routed M63 request."""

    _name = "fix.people.approval.mixin"
    _inherit = ["fix.approvable.mixin"]
    _description = "People & Workforce Routed Approval"

    _approval_routed = True
    # True: the subject employee's line manager decides first.
    _approval_manager_first = False
    # The tier below comes from the ladder ruled for this model, so a DOFA
    # ladder may be ruled for it (cd_entity_config _target_is_dofa_governed).
    _fix_reads_dofa_ladder = True

    # ---- who the record is about and who prepared it ------------------------
    def _approval_subject_employees(self):
        """The employee(s) the record is about. Override when the field differs."""
        if "employee_id" in self._fields:
            return self.mapped("employee_id")
        return self.env["hr.employee"]

    def _approval_preparers(self):
        """Users who prepared or computed the record (never its approver)."""
        return self.env["res.users"]

    def _approval_excluded(self):
        excluded = super()._approval_excluded()
        subjects = self._approval_subject_employees().sudo().mapped("user_id")
        return (excluded | subjects | self._approval_preparers()).sudo()

    # ---- the DOFA tier, once ruled ------------------------------------------
    def _approval_tier(self):
        """The tier a RULED ladder gives this amount; False until one is in force."""
        self.ensure_one()
        if "fix.dofa.ladder" not in self.env:
            return False
        company = self.company_id if "company_id" in self._fields else self.env.company
        ruled = self.env["fix.dofa.ladder"].thresholds_for(self._name, company=company)
        if not ruled:
            return False
        amount = abs(self._approval_amount() or 0.0)
        tier = ruled[-1][1]
        for bound, band_tier in ruled:
            if amount <= bound:
                tier = band_tier
                break
        return False if tier == "tier_0" else tier

    # ---- line manager first -------------------------------------------------
    def _approval_line_managers(self):
        managers = self._approval_subject_employees().sudo().mapped("parent_id.user_id")
        return managers.filtered(lambda u: u.active and not u.share)

    def _approval_resolve(self, rule, tier):
        if self._approval_manager_first and not tier and not rule.approver_group_id:
            managers = self._approval_line_managers() - self._approval_excluded()
            if managers:
                return self._approval_substitutes(managers)
        return super()._approval_resolve(rule, tier)

    def _people_tier_authorises(self, user):
        """True when the routed request carries a DOFA tier (a ruled ladder
        gave this amount one) and `user` holds that tier's authority group:
        the tier holder decides an amount above the role approver's limit."""
        self.ensure_one()
        tier = self.sudo().approval_request_id.tier
        if not tier:
            return False
        from odoo.addons.cd_entity_config.models.fix_dofa import TIER_GROUP

        xmlid = TIER_GROUP.get(tier)
        return bool(xmlid and user.has_group(xmlid))

    # ---- the routed tier holder decides under the engine's authority --------
    def _people_engine_applies(self):
        """True when the inbox decision in progress is the routed DOFA tier
        holder's: the deciding task is pending, assigned to this user and
        bound to this record's pending request, and the request carries a
        tier whose authority group the deciding user (or the absent approver
        a delegate acts for) holds.

        ERP readiness round 2, N1: the engine routes an amount above the role
        approver's limit to the tier holder (a director, the CFO), who holds
        no payroll or HR group and so cannot even read the record. The
        decision then applies under the engine's authority, never under a
        group the holder lacks."""
        self.ensure_one()
        if self.env.su:
            return False
        task = self._approval_task().sudo()
        if not task or task.state != "pending":
            return False
        req = self.sudo().approval_request_id
        if (
            not req
            or req.state != "pending"
            or task.request_id != req
            or task.res_model != self._name
            or task.res_id != self.id
            or (task.assigned_user_id or task.assigned_to_id.user_id) != self.env.user
        ):
            return False
        return self._people_tier_authorises(self._people_decider())

    def _approval_apply(self):
        """The record's approve method. For the routed tier holder it runs as
        the engine (sudo, the real user kept as env.user and the deciding
        task in context), after the self-approval and conflict checks: the
        approve method's own decision-time checks still apply because a
        deciding task is present (`_people_unchecked`)."""
        if len(self) == 1 and self._people_engine_applies():
            engine = self.sudo()
            engine._people_assert_not_conflicted()
            return super(FixPeopleApprovalMixin, engine)._approval_apply()
        return super()._approval_apply()

    def _people_unchecked(self):
        """True only for the system itself: a superuser call with no deciding
        inbox task. A routed decision applied under the engine's authority is
        sudo but carries its task, so a segregation-of-duties check written
        `if not self._people_unchecked()` still applies to the decider."""
        return self.env.su and not self._approval_task()

    # ---- helpers for the record's own approve method --------------------------
    def _people_decider(self):
        """The user whose authority decides (the absent approver for a delegate)."""
        return self._approval_authority_user()

    def _people_conflicted_users(self):
        """Who may never decide this record, judged at DECISION time.

        `_approval_excluded()` includes env.user because it runs when the
        request is raised; inside the approve method env.user is the approver,
        so the requester is taken from the request instead. Read as sudo: the
        routed tier holder may hold no group that reads the record (N1)."""
        self.ensure_one()
        rec = self.sudo()
        req = rec.approval_request_id
        subjects = self._approval_subject_employees().sudo().mapped("user_id")
        return (rec.create_uid | req.requested_by_id | subjects | self._approval_preparers()).sudo()

    def _people_assert_not_conflicted(self):
        """Belt and braces inside the approve method: the requester, creator,
        preparer and subject never decide, even if a task reached them."""
        for rec in self:
            if rec.env.su and not rec._approval_task():
                continue
            if rec._approval_acting_users() & rec._people_conflicted_users():
                raise UserError(
                    "You cannot decide %s: you requested, prepared or are the subject of it."
                    % rec.display_name
                )
