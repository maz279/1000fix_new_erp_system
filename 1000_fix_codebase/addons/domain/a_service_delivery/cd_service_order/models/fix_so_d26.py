# A02 lead gaps (1 Dec 2026): M01-N12 - the D26 estimate thresholds come from
# the M63 rule book.
#
# Owner decision D26 (X5-11, 20 Nov 2026): "The M63 DoA register is the single
# source; code values are only the fallback when no register row exists." The
# estimate's two approval thresholds - BRU-SRM-07 documented customer approval
# (default BDT 5,000) and BRU-SRM-08 the branch manager's second key (default
# BDT 25,000) - were read from ir.config_parameter only, so the Approval
# Thresholds screen and every estimate ignored the rule book.
#
# Each threshold is now a rule-book row (fix.approval.matrix) of its own
# decision domain, so neither is confused with the routing rules the engine
# matches (estimate_discount) nor with the dormant generic "estimate" row on
# fix_real (re-pointing that row is an owner decision, A11 D8):
#   estimate_customer_approval  BRU-SRM-07
#   estimate_manager_approval   BRU-SRM-08
# The row in force for the estimate's company in BDT (a row naming the model
# fix.estimate beats a domain-wide row; the latest effective date wins; dated
# rows outside their window and archived rows are ignored) gives the
# threshold. Only when no such row exists does the old parameter apply, then
# the coded default.
from odoo import api, fields, models

D26_DOMAINS = {
    "customer": "estimate_customer_approval",
    "dual": "estimate_manager_approval",
}
D26_PARAMS = {
    "customer": "cd_service_order.estimate_threshold_customer",
    "dual": "cd_service_order.estimate_threshold_dual",
}


class FixApprovalMatrixEstimateThresholds(models.Model):
    _inherit = "fix.approval.matrix"

    decision_domain = fields.Selection(
        selection_add=[
            (D26_DOMAINS["customer"], "Estimate - Customer Approval Threshold (BRU-SRM-07)"),
            (D26_DOMAINS["dual"], "Estimate - Branch-Manager Approval Threshold (BRU-SRM-08)"),
        ],
        ondelete={key: "cascade" for key in D26_DOMAINS.values()},
    )

    @api.depends("res_model", "decision_domain")
    def _compute_matches_any_model(self):
        """A threshold row routes nothing: fix.estimate READS it (D26). It is
        not a dead rule."""
        threshold_rows = self.filtered(lambda r: r.decision_domain in D26_DOMAINS.values())
        super(
            FixApprovalMatrixEstimateThresholds, self - threshold_rows
        )._compute_matches_any_model()
        for row in threshold_rows:
            row.matches_any_model = True
            row.rule_note = "Threshold read by every repair estimate (owner decision D26)."


class FixEstimateD26(models.Model):
    _inherit = "fix.estimate"

    @api.model
    def _d26_rule(self, gate):
        """The M63 rule-book row in force for `gate` ('customer' or 'dual'),
        or an empty recordset."""
        company = (self[:1].company_id if self else False) or self.env.company
        today = fields.Date.context_today(self)
        bdt = self.env.ref("base.BDT")
        rows = (
            self.env["fix.approval.matrix"]
            .sudo()
            .search(
                [
                    ("decision_domain", "=", D26_DOMAINS[gate]),
                    ("res_model", "in", (False, "fix.estimate")),
                    ("currency_id", "=", bdt.id),
                    ("company_id", "=", company.id),
                    ("threshold", "!=", False),
                    "|",
                    ("date_from", "=", False),
                    ("date_from", "<=", today),
                    "|",
                    ("date_to", "=", False),
                    ("date_to", ">=", today),
                ]
            )
        )
        rows = rows.sorted(
            lambda r: (not r.res_model, -(r.date_from.toordinal() if r.date_from else 0), -r.id)
        )
        return rows[:1]

    @api.model
    def _d26_threshold(self, gate):
        """(threshold, source): the rule book first (D26), then the
        parameter, then the coded default."""
        rule = self._d26_rule(gate)
        if rule:
            return float(rule.threshold), "M63 rule book: %s" % rule.display_name
        raw = self.env["ir.config_parameter"].sudo().get_param(D26_PARAMS[gate])
        if raw not in (None, False, ""):
            try:
                return float(raw), "fallback: system parameter %s (no M63 rule)" % D26_PARAMS[gate]
            except (TypeError, ValueError):
                pass
        default = self.APPROVAL_THRESHOLD if gate == "customer" else self.DUAL_APPROVAL_THRESHOLD
        return float(default), "fallback: coded default (no M63 rule, no parameter)"

    @api.model
    def _threshold_customer(self) -> float:
        return self._d26_threshold("customer")[0]

    @api.model
    def _threshold_dual(self) -> float:
        return self._d26_threshold("dual")[0]
