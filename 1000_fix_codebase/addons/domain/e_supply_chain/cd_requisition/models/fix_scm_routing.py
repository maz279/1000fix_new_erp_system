# fix_scm_routing - the supply-chain approvals go through the M63 approval
# engine (ERP readiness wave, 30 Nov 2026, owner decision 4: every approve
# button is a routed request).
#
# The procurement, demand-planning, import and supplier-register records were
# approved by whoever held the group and pressed the button: no request, no
# named approver, no SLA, no delegate, no history. A record that mixes this in
# is requested (by its submit step, or Request Approval), routed by the engine
# to the coded approver group minus the creator, the requester and whoever
# last changed the amount, and decided from the approver's M63 inbox. The
# record's own approve method still runs, in the approver's environment, so
# its role and segregation-of-duties checks stay.
#
# This is shared plumbing only: each model names its own approve method,
# coded group, open states and the terms the approval covers.
from odoo import fields, models
from odoo.exceptions import UserError


class FixScmRoutedMixin(models.AbstractModel):
    """A supply-chain record whose approval is a routed M63 request."""

    _name = "fix.scm.routed.mixin"
    _description = "Supply-Chain Routed Approval (M63)"
    _inherit = ["fix.approvable.mixin"]

    _approval_routed = True
    # the states in which the decision waits, and the terms the approval covers
    # (with a capture mixin's _inputs where the record has them)
    _approval_open_states = ("draft",)
    _approval_terms = frozenset()

    def _approval_needed(self) -> bool:
        self.ensure_one()
        return self.state in self._approval_open_states

    def _approval_pinned_fields(self) -> set:
        """A change of these terms voids a pending or granted approval: the
        approver decided these terms, not the next ones."""
        terms = set(self._approval_terms) | set(getattr(self, "_inputs", ()))
        return super()._approval_pinned_fields() | {
            n for n in terms if n in self._fields and self._fields[n].store
        }

    def _approval_amount_bdt(self, amount, currency, company=None, on_date=None):
        """An amount in the company currency (BDT on the estate), for the
        request's figure."""
        company = company or getattr(self, "company_id", False) or self.env.company
        if not amount or not currency or currency == company.currency_id:
            return amount or 0.0
        return currency._convert(
            amount, company.currency_id, company, on_date or fields.Date.context_today(self)
        )

    def _routed_justification(self):
        """What the request was raised with: the reason an approve method that
        asks for one (an advance above its cap) reads when it runs from the
        inbox."""
        self.ensure_one()
        return (self.sudo().approval_request_id.justification or "").strip()

    def _routed_refuse_pending(self):
        """A record awaiting its routed decision is decided in the inbox: a
        direct reject or decision would leave the request open beside it."""
        if self.env.su or self._approval_task():
            return
        pending = self.filtered(lambda r: r.approval_state == "pending")
        if pending:
            raise UserError(
                "%s awaits a decision in the approver's inbox (%s): decide it there, or "
                "recall the request first."
                % (pending[0].display_name, pending[0].sudo().approval_request_id.name)
            )

    def _routed_request(self, justification=None):
        """The submit step requests the approval for the records that need it
        (one click for the requester). Trusted superuser code (seeds, service
        calls) decides directly, as the guard trusts it, and raises no
        request."""
        if self.env.su:
            return True
        todo = self.filtered(lambda r: r.approval_state != "pending" and r._approval_needed())
        if todo:
            todo.action_request_approval(justification=justification)
        return True

    def _routed_withdraw(self, reason):
        """A cancelled or withdrawn record takes its open request with it."""
        self.sudo().filtered(lambda r: r.approval_state == "pending")._approval_void(reason)

    def _approval_on_rejected(self, comment):
        return self._routed_apply_reject(comment)

    def _routed_apply_reject(self, comment):
        """Hook: what an inbox rejection does to the record (its own reject
        action, where it has one). Without one the record stays open to be
        corrected and requested again."""
        return None
