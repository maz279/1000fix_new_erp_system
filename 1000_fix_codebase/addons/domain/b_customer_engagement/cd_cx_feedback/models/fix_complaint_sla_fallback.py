# ERP readiness D11 (30 Nov 2026): a complaint whose severity no SLA binding
# rule (and no policy of the matching priority) covers ran with NO clock, and
# nobody was told: on the audited copy of fix_real there were no complaint SLA
# rules at all, so every complaint was unpromised.
#
# The fallback is the business's choice, never a duration invented here:
# system parameter cd_cx_feedback.fallback_sla_policy_code names the
# fix.sla.policy (by its SLA code) a complaint takes when nothing more specific
# matches. While it is unset or names no active policy:
#   * the complaint says so on its chatter at intake (and the server log warns);
#   * readiness_warnings() lists every severity left without a promise, for the
#     M34 escalation report and the readiness check.
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)

PARAM_FALLBACK_SLA_CODE = "cd_cx_feedback.fallback_sla_policy_code"
SEVERITIES = ("minor", "major", "critical")


class FixComplaintSlaFallback(models.Model):
    _inherit = "fix.complaint"

    @api.model
    def _fallback_sla_policy(self):
        code = (
            self.env["ir.config_parameter"].sudo().get_param(PARAM_FALLBACK_SLA_CODE) or ""
        ).strip()
        if not code:
            return self.env["fix.sla.policy"]
        return (
            self.env["fix.sla.policy"]
            .sudo()
            .search([("code", "=", code), ("active", "=", True)], limit=1)
        )

    def _resolve_sla_policy(self):
        policy = super()._resolve_sla_policy()
        return policy or self._fallback_sla_policy()

    def _start_sla_clocks(self, kpis=("first_response", "resolution"), started_at=None):
        result = super()._start_sla_clocks(kpis=kpis, started_at=started_at)
        if self.env.get("fix.sla.kpi.instance") is None:
            return result
        for rec in self.filtered(lambda r: not r.sla_policy_id):
            text = (
                "No SLA clock is running on complaint %s: no SLA rule or policy covers "
                "severity '%s', and no fallback SLA policy is configured (system parameter "
                "%s). Configure a complaint SLA rule for this severity or the fallback."
                % (rec.name, rec.severity or "?", PARAM_FALLBACK_SLA_CODE)
            )
            _logger.warning(text)
            rec.message_post(body=text)
        return result

    @api.model
    def readiness_warnings(self):
        """One line per complaint severity that would run with no SLA clock."""
        problems = []
        fallback = self._fallback_sla_policy()
        code = (
            self.env["ir.config_parameter"].sudo().get_param(PARAM_FALLBACK_SLA_CODE) or ""
        ).strip()
        if code and not fallback:
            problems.append(
                "System parameter %s names SLA code '%s', which is not an active SLA "
                "policy." % (PARAM_FALLBACK_SLA_CODE, code)
            )
        if fallback:
            return problems
        Rule = self.env["fix.complaint.sla.rule"].sudo()
        Policy = self.env["fix.sla.policy"].sudo()
        for severity in SEVERITIES:
            if Rule.search_count([("severity", "=", severity), ("policy_id.active", "=", True)]):
                continue
            priority = self._SEVERITY_PRIORITY.get(severity, "normal")
            if Policy.search_count([("active", "=", True), ("priority", "=", priority)]):
                continue
            problems.append(
                "A %s complaint runs with no SLA clock: no complaint SLA rule or %s-priority "
                "SLA policy, and no fallback (%s)." % (severity, priority, PARAM_FALLBACK_SLA_CODE)
            )
        return problems
