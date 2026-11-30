# cd_gl_ext — finance approvals routed through the M63 approval engine.
#
# ERP readiness wave (30 Nov 2026), owner decision 4: every approve button goes
# through the approval engine. Thirty-seven finance records (rates, mandates,
# write-offs, refunds, advances, settlements, statutory masters...) were
# approved by pressing Approve on the record: the approver chose themselves,
# no request was raised, nothing reached an inbox and no tier followed the
# amount. fix.finance.routed.mixin gives each of them the routed request:
#
#   * Request Approval raises an M63 request; the record's own approve method
#     runs only from the deciding inbox task (_approval_routed), in the
#     approver's environment, so every check the method already made (role,
#     state, segregation of duties, content) still applies;
#   * the maker never decides: the creator, the requester, whoever last
#     changed the amount and the user fields the model names (preparer,
#     submitter, custodian...) are excluded when routing AND refused when
#     deciding;
#   * where the record carries money the tier follows the amount: at or below
#     the model's direct band (when it has one) a Finance Officer decides,
#     above it the model's finance group, and above the CFO band the decision
#     needs a holder of DOFA Tier 4 (CFO) who also holds the finance group.
#     The CFO band is configuration (CFO_BAND_PARAM); unset, no amount needs
#     the CFO (the band is a DOFA policy the business sets: never invented).
#
# A model mixes it in INSTEAD of fix.guarded.mixin (the approvable mixin brings
# the guard with it), declares its approve method, group, awaiting states and
# makers, and calls self._fin_check_routed_decision() first in that method.
from odoo import fields, models
from odoo.addons.cd_workflow_engine.models.fix_approval_engine import TASK_KEY
from odoo.exceptions import AccessError, UserError

# The engine's own bookkeeping writes (they never change what is decided).
_BOOKKEEPING = frozenset({"approval_state", "approval_request_id", "approval_amount_changed_by_id"})

GROUP_ACCOUNTANT = "account.group_account_user"
GROUP_ADMINISTRATOR = "account.group_account_manager"
CFO_BAND_PARAM = "cd_gl_ext.routed_approval_cfo_band"
CFO_TIERS = ("tier_4", "tier_5")
DOFA_TIER_GROUP = {
    "tier_4": "cd_entity_config.group_dofa_tier_4",
    "tier_5": "cd_entity_config.group_dofa_tier_5",
}
TIER_LABELS = {
    "tier_1": "Finance Officer band",
    "tier_2": "Finance approver",
    "tier_4": "DOFA Tier 4 (CFO)",
    "tier_5": "DOFA Tier 5 (MD)",
}

# fix.approval.matrix decision domains of the routed finance records.
FIN_DECISION_DOMAINS = [
    ("fin_activity_rate", "Planned Activity Rate"),
    ("fin_consignment_settlement", "Brand Consignment Settlement"),
    ("fin_match_tolerance", "AP Match Tolerance"),
    ("fin_vendor_statement", "Vendor Statement Sign-Off"),
    ("fin_ecl_rate", "IFRS 9 Loss-Rate Set"),
    ("fin_ar_refund", "AR Refund"),
    ("fin_depreciation_change", "Depreciation Change"),
    ("fin_verification_variance", "Asset Verification Variance"),
    ("fin_bank_mandate", "Bank Mandate"),
    ("fin_matching_rule", "Bank Matching Rule"),
    ("fin_capex_budget", "Capital Budget"),
    ("fin_capital_project", "Capital Project"),
    ("fin_claim_writeoff", "Warranty Claim Write-Off"),
    ("fin_cod_shortage", "Rider COD Shortage"),
    ("fin_credit_limit", "Credit Limit Change"),
    ("fin_currency_rate", "Exchange Rate"),
    ("fin_employee_advance", "Employee Advance"),
    ("fin_card_transaction", "Card Statement Line"),
    ("fin_expense_claim", "Expense Claim"),
    ("fin_facility_amendment", "Facility Amendment"),
    ("fin_facility_covenant", "Facility Covenant"),
    ("fin_fx_conversion", "FX Conversion"),
    ("fin_posting_rule", "GL Posting Rule"),
    ("fin_imprest_topup", "Petty Cash Top-Up"),
    ("fin_imprest_voucher", "Petty Cash Voucher"),
    ("fin_tax_master", "Statutory Master Row"),
    ("fin_mushak_correction", "VAT Register Correction"),
    ("fin_payment_run", "AP Payment Run"),
    ("fin_revenue_presentation", "Principal / Agent Position"),
    ("fin_settlement_exception", "Settlement Exception"),
    ("fin_vat_amendment", "Mushak 9.1 Amendment"),
    ("fin_vendor_note", "Vendor Debit / Credit Note"),
    ("fin_withholding_correction", "TDS / VDS Correction"),
]


class FixApprovalMatrixFinance(models.Model):
    _inherit = "fix.approval.matrix"

    decision_domain = fields.Selection(
        selection_add=FIN_DECISION_DOMAINS,
        ondelete=dict.fromkeys((k for k, _l in FIN_DECISION_DOMAINS), "cascade"),
    )


def holds_any(user, groups) -> bool:
    """The user holds one of the groups (res.groups records)."""
    held = user.sudo().all_group_ids
    return any(g in held for g in groups)


class FixFinanceRoutedMixin(models.AbstractModel):
    """A finance record whose approval is a routed, amount-tiered M63 request."""

    _name = "fix.finance.routed.mixin"
    _inherit = ["fix.approvable.mixin"]
    _description = "Finance Approval (routed through M63)"

    _approval_routed = True
    _approval_group = GROUP_ADMINISTRATOR

    # Per model ---------------------------------------------------------------
    # Groups any of which may decide (default: _approval_group alone). Odoo 19's
    # Accounting Administrator does not imply the Accountant group, so a method
    # that accepts either names both.
    _fin_route_groups = None
    # The money field the tier derives from; None = no amount (single tier).
    _fin_amount_field = None
    # The states in which an approval can be requested.
    _fin_await_states = ("submitted",)
    # User fields naming who made the record (preparer, submitter...).
    _fin_maker_fields = ()
    # Optional direct band: at or below it the lower groups decide.
    _fin_direct_param = None
    _fin_direct_default = 0.0
    _fin_direct_groups = (GROUP_ACCOUNTANT, GROUP_ADMINISTRATOR)

    # ---- amount and tier ------------------------------------------------------
    def _approval_amount(self) -> float:
        if not self._fin_amount_field or not self:
            return 0.0
        self.ensure_one()
        return abs(self.sudo()[self._fin_amount_field] or 0.0)

    def _fin_is_amount_bearing(self) -> bool:
        return bool(self._fin_amount_field)

    def _fin_band(self, key, default):
        raw = self.env["ir.config_parameter"].sudo().get_param(key) if key else None
        if raw in (None, False, ""):
            return float(default or 0.0)
        try:
            return float(raw)
        except (TypeError, ValueError):
            return float(default or 0.0)

    def _fin_tier_amount(self) -> float:
        """The amount the tier is read from (default: the approval amount)."""
        return self._approval_amount()

    def _approval_tier(self):
        if not self._fin_is_amount_bearing():
            return False
        self.ensure_one()
        amount = self._fin_tier_amount()
        if self._fin_direct_param:
            direct = self._fin_band(self._fin_direct_param, self._fin_direct_default)
            if amount <= direct + 0.005:
                return "tier_1"
        cfo = self._fin_band(CFO_BAND_PARAM, 0.0)
        if cfo > 0 and amount > cfo + 0.005:
            return "tier_4"
        return "tier_2"

    def _approval_needed(self) -> bool:
        self.ensure_one()
        return self.state in self._fin_await_states

    def write(self, vals):
        res = super().write(vals)
        # A pending request whose record left the awaiting state (rejected,
        # cancelled, reset by its own action) no longer has anything to
        # decide: it is voided, with the trail kept, rather than left in an
        # inbox where approving it would fail. The engine's own apply (task in
        # context) is the decision itself and is never voided here.
        if TASK_KEY not in self.env.context and not set(vals) <= _BOOKKEEPING:
            stale = self.filtered(
                lambda r: r.approval_state == "pending" and not r.sudo()._approval_needed()
            )
            if stale:
                stale._approval_void(
                    "the record no longer awaits approval (its status changed); "
                    "request it again if it returns for a decision"
                )
        return res

    # ---- who decides ----------------------------------------------------------
    def _fin_group_xmlids(self, tier):
        if tier == "tier_1":
            return tuple(self._fin_direct_groups)
        return tuple(self._fin_route_groups or (self._approval_group_xmlid(),))

    def _fin_groups_for(self, tier):
        groups = self.env["res.groups"]
        for xmlid in self._fin_group_xmlids(tier):
            group = self.env.ref(xmlid, raise_if_not_found=False) if xmlid else None
            if group and group._name == "res.groups":
                groups |= group
        return groups

    def _approval_authority_group(self, tier):
        """The coded deciding group (the first of the tier's groups); the DOFA
        tier groups narrow the CFO tier in _approval_resolve, they do not
        replace the finance role the approve method checks."""
        return self._fin_groups_for(tier)[:1] or None

    def _fin_cfo_group(self, tier):
        xmlid = DOFA_TIER_GROUP.get(tier)
        return self.env.ref(xmlid, raise_if_not_found=False) if xmlid else None

    def _fin_route_holders(self, rule, tier):
        groups = self._fin_groups_for(tier)
        narrower = rule.approver_group_id if rule else None
        if narrower and any(self._approval_group_narrows(narrower, g) for g in groups):
            groups = narrower
        users = self.env["res.users"]
        for group in groups:
            users |= self._approval_holders(group)
        if tier in CFO_TIERS:
            cfo = self._fin_cfo_group(tier)
            users = users.filtered(lambda u: cfo and cfo in u.sudo().all_group_ids)
        return users

    def _approval_resolve(self, rule, tier):
        # The finance groups are not DOFA tier groups: no "lowest competent
        # tier" narrowing, which reads the DOFA ladder.
        return self._approval_substitutes(self._fin_route_holders(rule, tier))

    def _fin_maker_users(self):
        """Per model: further users who must not decide (custodian, holder...)."""
        return self.env["res.users"]

    def _fin_makers(self):
        self.ensure_one()
        rec = self.sudo()
        users = (
            rec.create_uid
            | rec.approval_amount_changed_by_id
            | rec.approval_request_id.requested_by_id
            | rec._fin_maker_users()
        )
        for name in self._fin_maker_fields:
            value = rec[name]
            if value and value._name == "res.users":
                users |= value
            elif value and "user_id" in value._fields:
                users |= value.user_id
        return users.sudo()

    def _approval_excluded(self):
        return (super()._approval_excluded() | self._fin_makers()).sudo()

    def _fin_check_routed_decision(self):
        """First line of every routed finance approve method: decided from the
        approver's inbox task, by a holder of the tier's group (and of DOFA
        Tier 4 above the CFO band), never by a maker."""
        self._approval_assert_routed()
        if self.env.su:
            return
        for rec in self:
            tier = rec._approval_tier()
            authority = rec._approval_authority_user()
            groups = rec._fin_groups_for(tier)
            if groups and not holds_any(authority, groups):
                raise AccessError(
                    "%s needs %s (%s), which you do not hold."
                    % (
                        rec.display_name,
                        " or ".join(groups.mapped("name")),
                        TIER_LABELS.get(tier, "approving group"),
                    )
                )
            if tier in CFO_TIERS:
                cfo = rec._fin_cfo_group(tier)
                if not cfo or cfo not in authority.sudo().all_group_ids:
                    raise AccessError(
                        "%s is BDT %.2f, above the CFO band: it needs %s."
                        % (rec.display_name, rec._approval_amount(), TIER_LABELS[tier])
                    )
            clash = rec._approval_acting_users() & rec._fin_makers()
            if clash:
                raise UserError(
                    "Segregation of duties: %s made, requested or changed %s and cannot "
                    "approve it." % (", ".join(clash.mapped("name")), rec.display_name)
                )
