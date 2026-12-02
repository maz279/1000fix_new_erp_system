# cd_ap_ext — vendor bill approval routed through the M63 approval engine.
#
# ERP readiness round 2 (1 Dec 2026), owner decision 4: every approve button
# goes through the approval engine. fix.vendor.invoice.action_approve still
# read the AP approval matrix directly: an Accounting Administrator pressed
# Approve on the bill and it posted, with no request and no inbox task.
#
# The bill keeps its own workflow field `approval_state` (draft / to_approve /
# approved / rejected), which the AP matrix, the payment runs and many screens
# read, and which clashes with the engine's `approval_state`. So, like a
# journal entry and its fix.journal.approval, the bill's decision is carried by
# a routed companion record: fix.vendor.invoice.approval, one per matrix level.
#
#   * Request Approval on a bill awaiting a level raises an M63 request for
#     that level, routed to the holders of the level's group (or a higher
#     level's, where the matrix policy allows), the makers excluded: the
#     bill's creator and submitter, earlier signers, the vendor's creator and
#     whoever both raised and received its purchase order (SOD-01 / SOD-02).
#   * The approver decides from the inbox; that decision runs the bill's own
#     action_approve (every matrix, match, retention and segregation check),
#     which is refused when called any other way.
#   * The next level, if any, is requested at once for the same requester; the
#     last level posts the bill. A rejection from the inbox rejects the bill.
from odoo import api, fields, models
from odoo.addons.cd_workflow_engine.models.fix_approval_engine import TASK_KEY
from odoo.exceptions import UserError

from .fix_ap_controls import PARAM_HIGHER_SIGNS_LOWER, bool_param

# The in-process token the companion's decision hands the bill's approve.
BILL_DECISION_KEY = "fix_vendor_bill_routed_decision"
_BILL_TOKEN = object()

BILL_DECISION_DOMAIN = [("fin_vendor_bill", "Vendor Bill")]


def bill_decision_context(bill):
    """The bill, allowed to run its approve method (from an inbox decision)."""
    return bill.with_context(**{BILL_DECISION_KEY: _BILL_TOKEN})


def bill_decision_allowed(env) -> bool:
    return env.su or env.context.get(BILL_DECISION_KEY) is _BILL_TOKEN


class FixApprovalMatrixVendorBill(models.Model):
    _inherit = "fix.approval.matrix"

    decision_domain = fields.Selection(
        selection_add=BILL_DECISION_DOMAIN,
        ondelete=dict.fromkeys((k for k, _l in BILL_DECISION_DOMAIN), "cascade"),
    )


class FixVendorInvoiceApproval(models.Model):
    """One matrix level of one vendor bill, decided from the M63 inbox."""

    _name = "fix.vendor.invoice.approval"
    _description = "Vendor Bill Approval (one matrix level)"
    _inherit = ["fix.finance.routed.mixin"]
    _order = "id desc"
    _rec_name = "name"

    _approval_domain = "fin_vendor_bill"
    _approval_apply_method = "action_approve"
    _approval_group = "account.group_account_manager"
    _fin_amount_field = "amount"
    _fin_await_states = ("submitted",)

    name = fields.Char(compute="_compute_name", store=True)
    bill_id = fields.Many2one(
        "fix.vendor.invoice", string="Vendor Bill", required=True, index=True, ondelete="cascade"
    )
    company_id = fields.Many2one(related="bill_id.company_id", store=True, index=True)
    operating_unit_id = fields.Many2one(related="bill_id.operating_unit_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    level = fields.Integer(string="Matrix Level", required=True)
    rule_id = fields.Many2one("fix.ap.approval.rule", string="Matrix Level Rule", required=True)
    amount = fields.Monetary(
        string="Gross (BDT)",
        currency_field="currency_id",
        required=True,
        help="The bill's gross in BDT when the level was requested.",
    )
    state = fields.Selection(
        [
            ("submitted", "Awaiting Decision"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
            ("void", "Withdrawn"),
        ],
        default="submitted",
        required=True,
        index=True,
    )

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {"bill_id", "level", "rule_id", "amount", "state"}

    @api.depends("bill_id.invoice_ref", "level")
    def _compute_name(self):
        for rec in self:
            rec.name = "Bill %s: level %s" % (rec.bill_id.invoice_ref or rec.bill_id.id, rec.level)

    # ---- who decides ----------------------------------------------------------
    def _approval_needed(self) -> bool:
        self.ensure_one()
        bill = self.sudo().bill_id
        return (
            self.state == "submitted"
            and bill.approval_state == "to_approve"
            and bill.approval_level + 1 == self.level
        )

    def _fin_groups_for(self, tier):
        """The level's group, and (where the matrix policy lets a higher level
        sign a lower one) the groups of the higher levels."""
        self.ensure_one()
        rule = self.sudo().rule_id
        groups = rule.group_id
        if bool_param(self.env, PARAM_HIGHER_SIGNS_LOWER, True):
            higher = (
                self.env["fix.ap.approval.rule"]
                .sudo()
                .search([("company_id", "=", rule.company_id.id), ("level", ">", rule.level)])
            )
            groups |= higher.mapped("group_id")
        return groups

    def _fin_maker_users(self):
        self.ensure_one()
        return self.sudo().bill_id._ap_conflicted_users()

    # ---- the decision ---------------------------------------------------------
    def action_approve(self):
        """Run from the approver's inbox only: the bill's own approve (matrix
        level, match, retention, segregation of duties) decides this level."""
        self._fin_check_routed_decision()
        for rec in self:
            if not rec.sudo()._approval_needed():
                raise UserError(
                    "%s no longer awaits this level (the bill moved on)." % rec.display_name
                )
            bill = rec.bill_id.with_env(rec.env)
            bill_decision_context(bill).action_approve()
            # round-3 NEW-1: the routed decision is checked above; the level
            # is stamped as the system (base.group_user no longer writes it)
            rec.sudo()._guarded().write({"state": "approved"})
            bill.invalidate_recordset()
            if bill.sudo().approval_state == "to_approve":
                requester = rec.sudo().approval_request_id.requested_by_id
                bill.sudo()._fix_request_level(requester)
        return True

    def _approval_on_rejected(self, comment):
        """A rejection from the inbox rejects the bill (the approver's own
        reject, with its checks); an expiry rejection (no approver) returns
        the bill to Rejected as the system."""
        for rec in self:
            bill = rec.bill_id.with_env(rec.env)
            rec.sudo()._guarded().write({"state": "rejected"})
            if bill.sudo().approval_state != "to_approve":
                continue
            if rec._approval_task():
                bill.action_reject()
            else:
                bill.sudo()._log("reject", rec.rule_id, note=(comment or "")[:250] or None)
                bill.sudo()._guarded().write({"approval_state": "rejected", "approval_level": 0})
        return None

    def _fix_withdraw(self, reason):
        """The bill left this level (rejected, reset): the request is voided."""
        for rec in self.filtered(lambda r: r.state == "submitted"):
            rec.sudo()._guarded().write({"state": "void"})
            if rec.approval_state == "pending":
                rec._approval_void(reason)


class FixVendorInvoiceRouted(models.Model):
    _inherit = "fix.vendor.invoice"

    routed_approval_ids = fields.One2many(
        "fix.vendor.invoice.approval", "bill_id", string="Approval Requests", readonly=True
    )
    routed_approval_state = fields.Selection(
        [("none", "Not Requested"), ("pending", "Awaiting Inbox Decision")],
        string="Inbox Approval",
        compute="_compute_routed_approval_state",
    )

    @api.depends("routed_approval_ids.approval_state", "routed_approval_ids.state")
    def _compute_routed_approval_state(self):
        for inv in self:
            pending = inv.routed_approval_ids.filtered(
                lambda a: a.state == "submitted" and a.approval_state == "pending"
            )
            inv.routed_approval_state = "pending" if pending else "none"

    def _fix_open_level(self):
        self.ensure_one()
        return self.sudo().routed_approval_ids.filtered(
            lambda a: a.state == "submitted" and a.level == self.approval_level + 1
        )[:1]

    def _fix_request_level(self, requester, justification=None):
        """Raise the M63 request for the bill's next matrix level, as
        `requester` (that user must not be the one who decides it)."""
        self.ensure_one()
        bill = self.sudo()
        if bill.approval_state != "to_approve":
            raise UserError(
                "Bill %s is %s: submit it for approval first."
                % (bill.invoice_ref, bill.approval_state)
            )
        levels = bill._ap_levels()
        rule = levels[bill.approval_level] if bill.approval_level < len(levels) else None
        if not rule:
            raise UserError("Bill %s has no pending approval level" % bill.invoice_ref)
        Approval = self.env["fix.vendor.invoice.approval"]
        current = bill._fix_open_level()
        if current and current.approval_state == "pending":
            raise UserError("%s is already awaiting approval." % current.display_name)
        if not current:
            current = (
                Approval.sudo()
                ._guarded()
                .create(
                    {
                        "bill_id": bill.id,
                        "level": bill.approval_level + 1,
                        "rule_id": rule.id,
                        "amount": bill.gross_amount_bdt,
                    }
                )
            )
        # a clean context: the next level is requested after the previous
        # level's decision, whose deciding task must not travel with it
        ctx = {k: v for k, v in self.env.context.items() if k != TASK_KEY}
        mine = current.with_context(ctx)
        mine = mine.with_user(requester) if requester else mine.with_env(mine.env(su=False))
        mine.action_request_approval(justification=justification)
        return current

    def action_request_approval(self, justification=None):
        """Route the bill's next matrix level to the approver's inbox (M63)."""
        for inv in self:
            inv.check_access("write")
            inv._fix_request_level(self.env.user, justification=justification)
        return True

    def action_recall_approval(self):
        """The requester withdraws the bill's pending level request."""
        for inv in self:
            current = inv._fix_open_level()
            if not current or current.approval_state != "pending":
                raise UserError("Bill %s has no pending approval request." % inv.invoice_ref)
            current.with_env(self.env).action_recall_approval()
            current._guarded().write({"state": "void"})
        return True

    def action_approve(self):
        """Owner decision 4: the bill is approved from the approver's inbox
        (its level request), never by pressing Approve on the bill."""
        if not bill_decision_allowed(self.env):
            raise UserError(
                "Vendor bill %s is approved from the approver's inbox, not directly. Use "
                "Request Approval: the approval engine (M63) routes the bill's matrix level "
                "to someone who holds its authority."
                % ", ".join(i.invoice_ref or str(i.id) for i in self)
            )
        return super().action_approve()

    def action_reject(self):
        res = super().action_reject()
        self.sudo().routed_approval_ids._fix_withdraw("the bill was rejected")
        return res

    def action_reset_draft(self):
        res = super().action_reset_draft()
        self.sudo().routed_approval_ids._fix_withdraw("the bill returned to draft")
        return res
