# fix_msp_a02_independent — the A02 independent audit (30 Nov 2026), stream
# S4, for M05.
#
#   M05-N1  an MSP contract sat on a C10 walker (AMC) contract and was in
#           service with 0 subscriptions: the walker billed the AMC value
#           against MSP terms, and nothing billed the MSP fee. An MSP layer now
#           sits only on a contract billed by M39 (billing_engine =
#           subscription), and that contract cannot move to the walker while
#           an MSP layer is on it. The service is entitled only while exactly
#           one live M39 subscription bills it (D8), not only at go-live.
#   M05-N2  the go-live refuses a subscription whose monthly amount is not the
#           MSP fee (M39 auto-creation now takes the MSP fee: cd_subscription).
#   M05-N3  a suspended / paused / ended M39 subscription (service gate
#           closed) left M05 entitled: alert ticketing, sessions and consent
#           went on. The gate is part of the entitlement now.
#   M05-N11 the M22 certification an engineer needs for a specialist client
#           environment (spec M05 §integration "M22 Competency"): a contract
#           may name the competency; a remote session on it starts only for a
#           technician holding a valid M22 certification in it.
#
# Switch (ir.config_parameter): cd_msp_contract.subscription_required, ON by
# default. Off only while a business brings its MSP contracts onto M39.
#
# FILE NAME IS LOAD-BEARING: imported after fix_msp_a02r2.
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .fix_msp_lifecycle import _param_on

SUBSCRIPTION_REQUIRED_PARAM = "cd_msp_contract.subscription_required"
DEAD_SUBSCRIPTION_STATES = ("cancelled", "churned")
CYCLE_MONTHS = {"monthly": 1, "quarterly": 3, "annual": 12}


def _monthly(sub) -> float:
    """A subscription's recurring amount per month."""
    return round(
        (sub.recurring_amount or 0.0) / CYCLE_MONTHS.get(sub.billing_cycle or "monthly", 1), 2
    )


class FixMspContractIndependent(models.Model):
    _inherit = "fix.msp.contract"

    specialist_competency_code = fields.Char(
        string="Required M22 Competency (code)",
        tracking=True,
        help="A specialist client environment: remote sessions on this contract start only "
        "for a technician holding a valid M22 certification in the competency with this "
        "code. Empty: no certification gate.",
    )

    # ---- M05-N1 (a): only on a contract M39 bills -------------------------
    @api.constrains("contract_id")
    def _check_contract_billed_by_m39(self):
        for msp in self:
            contract = msp.contract_id.sudo()
            if (
                contract
                and "billing_engine" in contract._fields
                and contract.billing_engine != "subscription"
            ):
                raise ValidationError(
                    "MSP contract %s cannot sit on M08 contract %s: that contract is billed by "
                    "the M08 contract billing (%s), so the MSP fee would never be billed and "
                    "the contract's own value would be. An MSP layer sits on a contract billed "
                    "by its M39 subscription (Billed By = Subscription)."
                    % (
                        msp.name,
                        contract.display_name,
                        dict(contract._fields["billing_engine"].selection).get(
                            contract.billing_engine, contract.billing_engine
                        ),
                    )
                )

    # ---- M05-N1 (b) / M05-N3: the M39 subscription is part of entitlement --
    def _msp_billing_denial(self) -> str:
        """'' when exactly one live, un-gated M39 subscription bills the
        contract, else why not. Soft: without M39 there is nothing to read."""
        self.ensure_one()
        Sub = self.env.get("fix.subscription")
        contract = self.contract_id
        if Sub is None or not contract:
            return ""
        subs = Sub.sudo().search(
            [("contract_id", "=", contract.id), ("state", "not in", DEAD_SUBSCRIPTION_STATES)]
        )
        if not subs:
            if _param_on(self.env, SUBSCRIPTION_REQUIRED_PARAM):
                return "no live M39 subscription bills its M08 contract %s (D8)" % (
                    contract.sudo().code or contract.sudo().name
                )
            return ""
        if len(subs) > 1:
            return "%d live M39 subscriptions bill its M08 contract (D8: exactly one)" % len(subs)
        if "service_gate" in subs._fields and subs.service_gate == "closed":
            return "its M39 subscription %s is gated (%s)" % (
                subs.name,
                subs.service_gate_reason or subs.state,
            )
        return ""

    def _msp_entitlement_denial(self, day=None) -> str:
        denial = super()._msp_entitlement_denial(day=day)
        return denial or self._msp_billing_denial()

    # ---- M05-N2: the subscription bills the MSP fee ------------------------
    def _msp_fee_mismatch(self) -> str:
        """'' when the live subscription bills the MSP fee a month, else why."""
        self.ensure_one()
        Sub = self.env.get("fix.subscription")
        if Sub is None or not self.contract_id:
            return ""
        subs = Sub.sudo().search(
            [
                ("contract_id", "=", self.contract_id.id),
                ("state", "not in", DEAD_SUBSCRIPTION_STATES),
            ]
        )
        msps = self.sudo().search([("contract_id", "=", self.contract_id.id)])
        fee = round(sum(msps.mapped("monthly_value")), 2)
        billed = round(sum(_monthly(s) for s in subs), 2)
        if subs and abs(billed - fee) > 0.005:
            return (
                "its M39 subscription bills BDT %.2f a month and the MSP fee of contract %s is "
                "BDT %.2f a month" % (billed, self.contract_id.sudo().display_name, fee)
            )
        return ""

    # ---- M05-N11: the M22 certification gate ------------------------------
    def _msp_certification_denial(self, employee) -> str:
        self.ensure_one()
        code = (self.specialist_competency_code or "").strip()
        if not code:
            return ""
        Cert = self.env.get("fix.certification")
        Competency = self.env.get("fix.competency")
        if Cert is None or Competency is None:
            return (
                "contract %s requires the M22 competency %s, and M22 (cd_competency) is not "
                "installed to show the technician holds it" % (self.name, code)
            )
        if not employee:
            return "the session names no technician"
        competency = Competency.sudo().search([("code", "=", code)], limit=1)
        if not competency:
            return "the M22 competency %s the contract requires does not exist" % code
        today = fields.Date.context_today(self)
        valid = Cert.sudo().search_count(
            [
                ("employee_id", "=", employee.id),
                ("competency_id", "=", competency.id),
                ("state", "=", "valid"),
                ("issued_on", "<=", today),
                "|",
                ("expires_on", "=", False),
                ("expires_on", ">=", today),
            ]
        )
        if not valid:
            return "%s holds no valid M22 certification in %s (%s)" % (
                employee.name,
                competency.name,
                code,
            )
        return ""


class FixContractMspEngine(models.Model):
    """M05-N1: a contract with an MSP layer stays billed by M39."""

    _inherit = "fix.contract"

    @api.constrains("billing_engine")
    def _check_msp_stays_on_m39(self):
        Msp = self.env["fix.msp.contract"].sudo()
        for contract in self:
            if contract.billing_engine == "subscription":
                continue
            msps = Msp.search([("contract_id", "=", contract.id)])
            if msps:
                raise ValidationError(
                    "Contract %s carries the MSP layer %s, which M39 bills: it cannot move to "
                    "the M08 contract billing."
                    % (contract.display_name, ", ".join(msps.mapped("name")))
                )


class FixMspOnboardingIndependent(models.Model):
    _inherit = "fix.msp.onboarding"

    def action_go_live(self):
        """M05-N2: the service goes live only when its subscription bills the
        MSP fee (the D8 count is checked by the next override)."""
        for project in self:
            mismatch = project.msp_contract_id._msp_fee_mismatch()
            if mismatch:
                raise UserError(
                    "%s cannot go live: %s. Finance aligns the subscription first (an M39 "
                    "price change)." % (project.name, mismatch)
                )
        return super().action_go_live()


class FixRemoteSessionIndependent(models.Model):
    _inherit = "fix.remote.session"

    def action_start(self):
        """M05-N11: a specialist environment needs the certified engineer."""
        for session in self:
            denial = session.msp_contract_id._msp_certification_denial(session.technician_id)
            if denial:
                raise UserError(
                    "The remote session cannot start: %s (M22 certification for a specialist "
                    "client environment)." % denial
                )
        return super().action_start()
