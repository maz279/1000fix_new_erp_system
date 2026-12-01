# ERP readiness wave (30 Nov 2026): loyalty points in the general ledger, and
# redemption against a real bill.
#
# D3: a published liability run emitted loyalty.liability_published and
#     nothing consumed it, so the points liability never reached the GL. The
#     consumer below posts it through M19 (post_with_dimensions): the run's net
#     liability is TRUED UP against what the loyalty sub-ledger has already
#     put on the liability account for that programme (earlier runs, less the
#     redemptions that settled bills). A plain "post the movement" would count
#     every redemption twice: once when the bill is settled (Dr liability) and
#     again when the next run's lower liability is posted.
#         increase:  Dr loyalty expense  / Cr loyalty liability
#         decrease:  Dr loyalty liability / Cr loyalty expense
# D4: redemption only existed as a discount on a DRAFT invoice, and every
#     service invoice is born issued, so no customer could spend points on a
#     bill; meanwhile an agent could post an off-bill "redemption" ledger line
#     with no approval. Points now SETTLE an issued invoice: a loyalty receipt
#     (Dr loyalty liability / Cr AR, customer on the AR line) allocated to the
#     invoice, with the posted ledger line, in one transaction. A person can
#     no longer key a redemption line, and a manual debit adjustment needs a
#     DOFA approval at every size (fix_loyalty_ledger.py).
#
# ERP readiness round 2 (N4): a CASH customer could not spend points. M04
#     offers Redeem Points at Ready, but the order's invoice is raised only at
#     delivery, after the settlement gate has taken the money, so it is born
#     paid. Points are now applied AT THE COUNTER, before payment: the
#     redemption is HELD on the order (state 'reserved'). The points leave the
#     balance at once (the redemption ledger line posts) and the amount held
#     comes off the order's amount due, so the cashier takes only the rest.
#     When the order's invoice is raised (at delivery, a refused repair, or
#     the close drain), the held redemption settles it first: the same loyalty
#     receipt, Dr loyalty liability / Cr AR, allocated to the invoice. A
#     cancelled order releases its held points (a system reversal line). The
#     liability true-up counts a held redemption as spent (the ledger balance
#     already is), so it is never counted twice.
#
# Both accounts are configurable account ROLES (system parameters
# cd_loyalty.account_code.liability / .expense). Unset or unknown, every
# posting and every redemption REFUSES (nothing is posted, nothing is
# deducted), publishing a run is refused, and readiness_warnings() says what
# is missing. No account code is assumed here.
import logging

from odoo import api, fields, models
from odoo.addons.cd_billing_engine.models.fix_ar_engine import (
    _ar_account,
    _ar_journal,
    _dhaka_today,
    _post_ar_move,
)
from odoo.addons.cd_contact_centre.models.fix_customer_360 import readable
from odoo.addons.cd_gl_ext.models.fix_gl_ext import post_with_dimensions
from odoo.exceptions import AccessError, UserError

_logger = logging.getLogger(__name__)

SOURCE = "loyalty_subledger"

ACCOUNT_ROLES = {
    "liability": "Loyalty points liability (IFRS 15 contract liability)",
    "expense": "Loyalty programme cost (points granted)",
}

# Who may spend a customer's points on their bill: the counter cashier and the
# billing clerk who settle invoices. Referenced by xmlid so the loyalty module
# need not depend on the front desk.
REDEEM_GROUPS = ("cd_front_desk.group_fd_cashier", "account.group_account_invoice")


def account_param(role):
    return "cd_loyalty.account_code.%s" % role


def loyalty_account(env, company, role):
    """The company's GL account for a loyalty role. Refuses, never guesses."""
    key = account_param(role)
    code = (env["ir.config_parameter"].sudo().get_param(key) or "").strip()
    label = ACCOUNT_ROLES[role]
    if not code:
        raise UserError(
            "Loyalty posting refused: no GL account is configured for the %s. Set system "
            "parameter %s to its account code. Nothing was posted." % (label, key)
        )
    account = (
        env["account.account"]
        .sudo()
        .with_company(company)
        .search([("code", "=", code), ("company_ids", "in", company.id)], limit=1)
    )
    if not account:
        raise UserError(
            "Loyalty posting refused: system parameter %s names %s (%s), which is not an "
            "account of %s. Nothing was posted." % (key, code, label, company.name)
        )
    return account


def readiness_warnings(env, company=None):
    """What stops loyalty points reaching the GL for `company`: one line per
    missing or wrong account role. Empty when the module is ready."""
    company = company or env.company
    problems = []
    for role in ACCOUNT_ROLES:
        try:
            loyalty_account(env, company, role)
        except UserError as exc:
            problems.append(str(exc).replace("Loyalty posting refused: ", ""))
    return problems


class FixJournalPostingLogLoyalty(models.Model):
    """The loyalty sub-ledger as an M19 posting source (automated: a line with
    no dimension the chart needs takes the company default)."""

    _inherit = "fix.journal.posting.log"

    source = fields.Selection(
        selection_add=[(SOURCE, "Loyalty Points Sub-ledger (M10)")],
        ondelete={SOURCE: lambda recs: recs.write({"source": "api"})},
    )


# =========================================================================== D3
class FixLoyaltyLiabilityRunGl(models.Model):
    _inherit = "fix.loyalty.liability.run"

    gl_move_id = fields.Many2one(
        "account.move", string="Journal Entry", readonly=True, copy=False, index=True
    )
    gl_amount = fields.Monetary(
        string="Posted to Liability",
        currency_field="currency_id",
        readonly=True,
        copy=False,
        help="What this run's posting added to (+) or took off (-) the loyalty liability "
        "account: the net liability less what the programme already carried there.",
    )
    gl_posted = fields.Boolean(string="Posted to GL", readonly=True, copy=False)
    gl_note = fields.Char(string="GL Note", readonly=True, copy=False)

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {"gl_move_id", "gl_amount", "gl_posted", "gl_note"}

    def _fix_carrying_amount(self):
        """What the loyalty sub-ledger has put on the liability account for
        this run's programme and company so far: earlier runs' postings less
        the redemptions that settled bills."""
        self.ensure_one()
        runs = self.sudo().search(
            [
                ("program_id", "=", self.program_id.id),
                ("company_id", "=", self.company_id.id),
                ("gl_posted", "=", True),
                ("id", "!=", self.id),
            ]
        )
        redeemed = (
            self.env["fix.loyalty.bill.redemption"]
            .sudo()
            .search(
                [
                    ("program_id", "=", self.program_id.id),
                    ("company_id", "=", self.company_id.id),
                    # N4: a redemption held at the counter has left the points
                    # balance already; its GL posting follows with the invoice
                    ("state", "in", ("reserved", "posted")),
                ]
            )
        )
        return round(sum(runs.mapped("gl_amount")) - sum(redeemed.mapped("amount")), 2)

    def action_publish(self):
        # D3: a run that cannot reach the GL is not published (fail closed).
        for rec in self:
            problems = readiness_warnings(rec.env, rec.company_id)
            if problems:
                raise UserError(
                    "Run %s cannot be published: its liability would not reach the general "
                    "ledger. %s" % (rec.name, " ".join(problems))
                )
        return super().action_publish()

    def _fix_post_liability(self):
        """Post this published run's true-up. Idempotent: a run posts once."""
        self.ensure_one()
        run = self.sudo()
        if run.state != "published" or run.gl_posted:
            return run.gl_move_id
        company = run.company_id
        liability = loyalty_account(run.env, company, "liability")
        expense = loyalty_account(run.env, company, "expense")
        adjust = round((run.net_liability or 0.0) - run._fix_carrying_amount(), 2)
        if abs(adjust) < 0.005:
            run._guarded().write(
                {
                    "gl_posted": True,
                    "gl_amount": 0.0,
                    "gl_note": "Nothing to post: the ledger already carries the net liability.",
                }
            )
            return run.env["account.move"]
        journal = _ar_journal(run.env, company)
        if not journal:
            raise UserError(
                "Loyalty posting refused: company %s has no general journal." % company.name
            )
        ref = "LOY %s - %s points liability %s" % (
            run.name,
            run.program_id.display_name,
            run.period_end,
        )
        if adjust > 0:
            lines = [(expense, "Points liability increase", adjust), (liability, ref, -adjust)]
        else:
            lines = [(liability, "Points liability release", -adjust), (expense, ref, adjust)]
        dims = run.env["fix.ar.invoice"]._ar_posting_dims(False)
        move, _dims = post_with_dimensions(
            run.env,
            {
                "journal_id": journal.id,
                "company_id": company.id,
                "date": run.period_end or _dhaka_today(),
                "ref": ref,
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "name": label,
                            "account_id": account.id,
                            "debit": amount if amount > 0 else 0.0,
                            "credit": -amount if amount < 0 else 0.0,
                        },
                    )
                    for account, label, amount in lines
                ],
            },
            {0: dims, 1: dims},
            source=SOURCE,
            source_ref=run.name,
        )
        run._guarded().write(
            {"gl_move_id": move.id, "gl_amount": adjust, "gl_posted": True, "gl_note": False}
        )
        run.message_post(body="Posted to the GL as %s (BDT %.2f)." % (move.name, adjust))
        return move

    @api.model
    def consume_liability_published(self, event: dict) -> dict:
        """R8 consumer of loyalty.liability_published: the run's GL posting."""
        if not self.env.su:
            raise AccessError("Loyalty event consumers run only from the event relay.")
        run = self.browse(int(event.get("aggregate_id") or 0)).exists()
        if not run:
            return {"posted": False, "reason": "no such liability run"}
        move = run._fix_post_liability()
        return {"posted": bool(move), "move": move.name if move else None}


# =========================================================================== D4
class FixLoyaltyBillRedemption(models.Model):
    """Points spent on an issued bill: the settlement record."""

    _name = "fix.loyalty.bill.redemption"
    _description = "Loyalty Points Bill Redemption"
    _inherit = ["mail.thread", "fix.guarded.mixin"]
    _order = "id desc"

    name = fields.Char(default="New", readonly=True, copy=False, index=True)
    company_id = fields.Many2one("res.company", required=True, readonly=True, index=True)
    account_id = fields.Many2one(
        "fix.loyalty.account", string="Loyalty Account", required=True, readonly=True, index=True
    )
    partner_id = fields.Many2one(related="account_id.partner_id", store=True, index=True)
    program_id = fields.Many2one(related="account_id.program_id", store=True, index=True)
    # N4: empty while the redemption is held on the order at the counter
    invoice_id = fields.Many2one(
        "fix.ar.invoice", string="Invoice Settled", readonly=True, index=True
    )
    service_order_id = fields.Many2one("fix.service.order", readonly=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    points = fields.Integer(readonly=True)
    amount = fields.Monetary(
        string="Amount Settled (BDT)", currency_field="currency_id", readonly=True
    )
    receipt_id = fields.Many2one("fix.ar.receipt", string="Loyalty Receipt", readonly=True)
    move_id = fields.Many2one(related="receipt_id.posted_move_id", string="Journal Entry")
    ledger_id = fields.Many2one("fix.loyalty.ledger", string="Points Ledger Line", readonly=True)
    state = fields.Selection(
        [
            ("reserved", "Held on the Order"),
            ("posted", "Posted"),
            ("released", "Released (order cancelled)"),
        ],
        default="posted",
        readonly=True,
        index=True,
    )
    redeemed_by_id = fields.Many2one("res.users", readonly=True)

    @api.constrains("state", "invoice_id", "service_order_id")
    def _check_settles_a_bill(self):
        for rec in self:
            if rec.state == "posted" and not rec.invoice_id:
                raise UserError("A posted points redemption names the invoice it settled.")
            if rec.state in ("reserved", "released") and not rec.service_order_id:
                raise UserError("Points held at the counter are held on a service order.")

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {
            n for n, f in self._fields.items() if f.store and n not in ("id",)
        }

    @api.model_create_multi
    def create(self, vals_list):
        if not self._fix_guard_open():
            raise UserError(
                "A points redemption is made with Redeem Points on the customer's issued "
                "invoice, not typed in."
            )
        return super().create(vals_list)

    def unlink(self):
        raise UserError("A points redemption settled a bill and cannot be deleted.")

    @api.model
    def _fix_assert_may_redeem(self):
        if self.env.su:
            return
        if not any(self.env.user.has_group(x) for x in REDEEM_GROUPS):
            raise AccessError(
                "Spending a customer's points on a bill needs the counter cashier or billing "
                "role."
            )

    @api.model
    def redeem(self, invoice, points):
        """Spend `points` of the invoice customer's loyalty balance on the
        ISSUED invoice: eligibility, a loyalty receipt posted Dr liability /
        Cr AR, its allocation to the invoice and the posted redemption ledger
        line, all in this transaction. Returns the redemption."""
        self._fix_assert_may_redeem()
        invoice = invoice.sudo().exists()
        points = int(points or 0)
        if not invoice:
            raise UserError("Points are redeemed against a customer invoice: name the invoice.")
        if points <= 0:
            raise UserError("State how many points the customer is spending.")
        if invoice.state != "issued":
            raise UserError(
                "Invoice %s is '%s': points settle an issued invoice with an amount still "
                "due." % (invoice.display_name, invoice.state)
            )
        order = (
            self.env["fix.service.order"].browse(invoice.source_id).exists()
            if invoice.source_model == "fix.service.order" and invoice.source_id
            else self.env["fix.service.order"]
        )
        Stub = self.env["fix.loyalty.redemption.stub"].sudo()
        verdict = Stub.check_redemption_eligibility(
            invoice.customer_id.id, order.id or None, points
        )
        if not verdict.get("eligible"):
            raise UserError(verdict.get("reason") or "These points cannot be redeemed.")
        account = self.env["fix.loyalty.account"].sudo().browse(verdict["account_id"])
        amount = round(verdict["discount_bdt"], 2)
        if amount > invoice.amount_residual + 0.005:
            raise UserError(
                "%d points are worth BDT %.2f, more than the BDT %.2f still due on %s."
                % (points, amount, invoice.amount_residual, invoice.display_name)
            )
        receipt = self._fix_settle_invoice(invoice, account, points, amount)
        ledger = (
            self.env["fix.loyalty.ledger"]
            .sudo()
            .create(
                {
                    "account_id": account.id,
                    "company_id": account.company_id.id,
                    "operating_unit_id": account.operating_unit_id.id,
                    "transaction_type": "redemption",
                    "points": -points,
                    "service_order_id": order.id or False,
                    "order_amount_bdt": amount,
                    "notes": "Redeemed %d pts (BDT %.2f) on invoice %s, receipt %s"
                    % (points, amount, invoice.display_name, receipt.name),
                }
            )
        )
        ledger.action_post()
        redemption = (
            self.sudo()
            ._guarded()
            .create(
                {
                    "name": self._fix_next_name(receipt.name),
                    "company_id": invoice.company_id.id,
                    "account_id": account.id,
                    "invoice_id": invoice.id,
                    "service_order_id": order.id or False,
                    "points": points,
                    "amount": amount,
                    "receipt_id": receipt.id,
                    "ledger_id": ledger.id,
                    "redeemed_by_id": self.env.uid,
                }
            )
        )
        invoice.message_post(
            body="%d loyalty points (BDT %.2f) applied by %s: receipt %s."
            % (points, amount, self.env.user.name, receipt.name)
        )
        return self.browse(redemption.id)

    @api.model
    def _fix_next_name(self, fallback):
        name = self.env["ir.sequence"].sudo().next_by_code("fix.loyalty.bill.redemption")
        return name or "LRD/%s" % fallback

    @api.model
    def _fix_settle_invoice(self, invoice, account, points, amount):
        """The GL side of a redemption: a loyalty receipt posted Dr loyalty
        liability / Cr AR (customer on the AR line), confirmed and allocated
        to the ISSUED invoice. Refuses, posting nothing, when an account role
        is missing. Returns the receipt."""
        company = invoice.company_id
        liability = loyalty_account(self.env, company, "liability")
        ar = _ar_account(self.env, company, "ar")
        if not ar:
            raise UserError(
                "Redemption refused: the AR control account is not configured, so the bill "
                "cannot be settled. Nothing was deducted."
            )
        Receipt = self.env["fix.ar.receipt"].sudo()
        receipt = Receipt.create(
            {
                "company_id": company.id,
                "operating_unit_id": invoice.operating_unit_id.id or False,
                "branch_id": invoice.branch_id.id or False,
                "customer_id": invoice.customer_id.id,
                "currency_id": invoice.currency_id.id,
                "amount": amount,
                "method": "adjustment",
                "reference": "LOYALTY %s" % account.name,
                "receipt_date": _dhaka_today(),
                "loyalty_redemption": True,
            }
        )
        dims = self.env["fix.ar.invoice"]._ar_posting_dims(
            invoice.branch_id.id or False, invoice.operating_unit_id.id or False
        )
        move, note = _post_ar_move(
            self.env(su=True),
            company,
            receipt.receipt_date,
            "RCT %s - %s (loyalty points %d)" % (receipt.name, invoice.customer_id.name, points),
            [
                (liability.id, "Points redeemed on %s" % invoice.name, amount, 0.0, False),
                (ar.id, "AR settled by loyalty points", 0.0, amount, invoice.customer_id.id),
            ],
            {0: dims, 1: dims},
            source="receipt",
        )
        if not move:
            raise UserError("Redemption refused: %s. Nothing was deducted." % note)
        receipt._guarded().write(
            {"state": "confirmed", "account_id": liability.id, "posted_move_id": move.id}
        )
        self.env["fix.ar.allocation"].sudo().create(
            {"receipt_id": receipt.id, "invoice_id": invoice.id, "amount": amount}
        )
        return receipt

    # ------------------------------------------------------------------ N4
    @api.model
    def reserve(self, order, points):
        """M04 counter, Ready, before payment: hold `points` of the order
        customer's balance against the order. The same rules as a redemption
        on a bill (role, minimum, balance, the REQ-10.5 labour cap), one held
        redemption per order, worth no more than the amount due. The points
        leave the balance now (the redemption ledger line posts); the amount
        comes off the order's amount due; the GL posting (Dr liability / Cr
        AR) is made on the order's invoice when it is raised. Returns the
        redemption."""
        self._fix_assert_may_redeem()
        order = order.sudo().exists()
        points = int(points or 0)
        if not order:
            raise UserError("Points are applied to a service order: name the order.")
        if points <= 0:
            raise UserError("State how many points the customer is spending.")
        if order.state != "ready":
            raise UserError(
                "Order %s has no issued bill with an amount still due, and it is '%s': points "
                "are applied at the counter when the order is Ready, before the payment is "
                "taken." % (order.display_name, order.state)
            )
        if order.payment_settlement_state != "unpaid":
            raise UserError(
                "Order %s is already '%s': points are applied before the payment is taken."
                % (order.display_name, order.payment_settlement_state)
            )
        held = self.sudo().search(
            [("service_order_id", "=", order.id), ("state", "=", "reserved")], limit=1
        )
        if held:
            raise UserError(
                "%d points (BDT %.2f) are already applied to order %s (%s)."
                % (held.points, held.amount, order.display_name, held.name)
            )
        billed = (
            self.env["fix.ar.invoice"]
            .sudo()
            .search(
                [
                    ("source_model", "=", "fix.service.order"),
                    ("source_id", "=", order.id),
                    ("state", "!=", "cancelled"),
                ],
                limit=1,
            )
        )
        if billed:
            raise UserError(
                "Order %s is billed (%s, %s): points settle that invoice."
                % (order.display_name, billed.display_name, billed.state)
            )
        Stub = self.env["fix.loyalty.redemption.stub"].sudo()
        verdict = Stub.check_redemption_eligibility(order.customer_id.id, order.id, points)
        if not verdict.get("eligible"):
            raise UserError(verdict.get("reason") or "These points cannot be redeemed.")
        account = self.env["fix.loyalty.account"].sudo().browse(verdict["account_id"])
        amount = round(verdict["discount_bdt"], 2)
        due = order._fix_amount_due()
        if amount > due + 0.005:
            raise UserError(
                "%d points are worth BDT %.2f, more than the BDT %.2f due on %s."
                % (points, amount, due, order.display_name)
            )
        # fail closed now, not at delivery: the invoice must be able to post it
        company = order.company_id or self.env.company
        loyalty_account(self.env, company, "liability")
        if not _ar_account(self.env, company, "ar"):
            raise UserError(
                "Redemption refused: the AR control account is not configured, so the bill "
                "cannot be settled. Nothing was deducted."
            )
        ledger = (
            self.env["fix.loyalty.ledger"]
            .sudo()
            .create(
                {
                    "account_id": account.id,
                    "company_id": account.company_id.id,
                    "operating_unit_id": account.operating_unit_id.id,
                    "transaction_type": "redemption",
                    "points": -points,
                    "service_order_id": order.id,
                    "order_amount_bdt": amount,
                    "notes": "Redeemed %d pts (BDT %.2f) at the counter on order %s; settles "
                    "its invoice when raised" % (points, amount, order.display_name),
                }
            )
        )
        ledger.action_post()
        redemption = (
            self.sudo()
            ._guarded()
            .create(
                {
                    "name": self._fix_next_name(order.name),
                    "company_id": company.id,
                    "account_id": account.id,
                    "service_order_id": order.id,
                    "points": points,
                    "amount": amount,
                    "ledger_id": ledger.id,
                    "redeemed_by_id": self.env.uid,
                    "state": "reserved",
                }
            )
        )
        order.message_post(
            body="%d loyalty points (BDT %.2f) applied by %s: BDT %.2f is now due. The points "
            "settle the order's invoice when it is raised."
            % (points, amount, self.env.user.name, order._fix_amount_due())
        )
        return self.browse(redemption.id)

    def _fix_post_on_invoice(self, invoice):
        """Post held redemptions on the order's newly issued invoice."""
        inv = invoice.sudo()
        for rec in self.sudo().filtered(lambda r: r.state == "reserved"):
            if (
                inv.state != "issued"
                or inv.customer_id.commercial_partner_id != rec.partner_id.commercial_partner_id
            ):
                continue
            inv.invalidate_recordset(["amount_residual"])
            if rec.amount > inv.amount_residual + 0.005:
                # the price fell below the points held: finance decides
                rec.service_order_id.message_post(
                    body="Points held (%s, BDT %.2f) exceed the BDT %.2f due on %s: not posted."
                    % (rec.name, rec.amount, inv.amount_residual, inv.name)
                )
                continue
            receipt = self._fix_settle_invoice(inv, rec.account_id, rec.points, rec.amount)
            rec._guarded().write(
                {"invoice_id": inv.id, "receipt_id": receipt.id, "state": "posted"}
            )
            inv.message_post(
                body="%d loyalty points (BDT %.2f) applied at the counter (%s) settle this "
                "invoice: receipt %s." % (rec.points, rec.amount, rec.name, receipt.name)
            )

    def _fix_release(self, reason):
        """Give held points back (the order was cancelled before it was
        billed): a system reversal of the redemption ledger line."""
        Ledger = self.env["fix.loyalty.ledger"].sudo()
        for rec in self.sudo().filtered(lambda r: r.state == "reserved"):
            line = rec.ledger_id
            back = Ledger.create(
                {
                    "account_id": rec.account_id.id,
                    "company_id": line.company_id.id,
                    "operating_unit_id": line.operating_unit_id.id,
                    "transaction_type": "adjustment",
                    "points": rec.points,
                    "service_order_id": rec.service_order_id.id,
                    "reversal_of_id": line.id,
                    "notes": "Points held on %s released: %s" % (rec.name, reason),
                }
            )
            back.action_post()
            rec._guarded().write({"state": "released"})
            rec.service_order_id.message_post(
                body="%d loyalty points held on the order (%s) returned to the customer: %s."
                % (rec.points, rec.name, reason)
            )


class FixArReceiptLoyalty(models.Model):
    _inherit = "fix.ar.receipt"

    loyalty_redemption = fields.Boolean(
        string="Loyalty Points Settlement",
        readonly=True,
        copy=False,
        help="Posted by a points redemption (Dr loyalty liability / Cr AR); confirmed and "
        "allocated by the redemption itself.",
    )

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {"loyalty_redemption"}

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(v.get("loyalty_redemption") for v in vals_list):
            raise UserError("A loyalty settlement receipt is raised by Redeem Points only.")
        return super().create(vals_list)

    def action_confirm(self):
        if self.filtered("loyalty_redemption"):
            raise UserError(
                "A loyalty settlement receipt is confirmed by its redemption, not by hand."
            )
        return super().action_confirm()

    def action_reverse(self, reason):
        if self.filtered("loyalty_redemption"):
            raise UserError(
                "This receipt settled a bill with loyalty points. Correct it with a credit "
                "note on the invoice and a points adjustment, so the points and the books "
                "move together."
            )
        return super().action_reverse(reason)


class FixArInvoiceLoyalty(models.Model):
    _inherit = "fix.ar.invoice"

    loyalty_redemption_ids = fields.One2many(
        "fix.loyalty.bill.redemption", "invoice_id", string="Loyalty Points Applied"
    )

    def action_redeem_loyalty_points(self, points=None):
        """Counter / invoice screen: spend the customer's points on this
        issued invoice (D4)."""
        self.ensure_one()
        # read back as the system: a counter cashier may spend points without
        # holding read access to the redemption register
        redemption = self.env["fix.loyalty.bill.redemption"].redeem(self, points).sudo()
        return {
            "redemption": redemption.name,
            "points": redemption.points,
            "amount": redemption.amount,
            "invoice_residual": self.sudo().amount_residual,
        }

    def _fix_apply_order_settlement(self, order):
        """N4: points held on the order at the counter settle its invoice
        first (it is issued in full; the cash taken was the rest)."""
        if self.state == "issued":
            self.env["fix.loyalty.bill.redemption"].sudo().search(
                [("service_order_id", "=", order.id), ("state", "=", "reserved")], order="id"
            )._fix_post_on_invoice(self)
        return super()._fix_apply_order_settlement(order)


# =========================================================================== D9
class ResPartnerLoyalty360(models.Model):
    _inherit = "res.partner"

    loyalty_account_ids = fields.One2many(
        "fix.loyalty.account", "partner_id", string="Loyalty Accounts"
    )


class FixServiceOrderLoyalty360(models.Model):
    _inherit = "fix.service.order"

    loyalty_ledger_ids = fields.One2many(
        "fix.loyalty.ledger", "service_order_id", string="Loyalty Points"
    )

    def action_redeem_loyalty_points(self, points=None):
        """M04 counter (collection & hand-over): spend the customer's points
        on THIS order's issued bill. The counter works the order, not the
        invoice, so this finds the order's one issued AR invoice with an
        amount still due and redeems on it as the caller (the invoice's
        redemption checks the role, the balance and the amount)."""
        self.ensure_one()
        invoices = (
            self.env["fix.ar.invoice"]
            .sudo()
            .search(
                [
                    ("source_model", "=", "fix.service.order"),
                    ("source_id", "=", self.id),
                    ("state", "=", "issued"),
                ],
                order="id",
            )
            .filtered(lambda i: i.amount_residual > 0.005)
        )
        if not invoices:
            if self.state == "ready":
                # N4: a cash customer at the counter, before paying: the
                # points come off the amount due and settle the invoice the
                # order raises (fix.loyalty.bill.redemption.reserve)
                held = self.env["fix.loyalty.bill.redemption"].reserve(self, points).sudo()
                return {
                    "redemption": held.name,
                    "points": held.points,
                    "amount": held.amount,
                    "amount_due": self.sudo()._fix_amount_due(),
                    "held_until_invoiced": True,
                }
            raise UserError(
                "Order %s has no issued bill with an amount still due: points settle the "
                "customer's issued invoice." % self.display_name
            )
        if len(invoices) > 1:
            raise UserError(
                "Order %s has %d bills still due (%s): redeem the points on the invoice "
                "from the AR invoice screen."
                % (self.display_name, len(invoices), ", ".join(invoices.mapped("display_name")))
            )
        return self.env["fix.ar.invoice"].browse(invoices.id).action_redeem_loyalty_points(points)

    def _fix_advances_held(self) -> float:
        """N4: points spent on the order (held at the counter, or posted on
        its bill) are money received for it, like an advance."""
        held = super()._fix_advances_held()
        if not self.id:
            return held
        spent = (
            self.env["fix.loyalty.bill.redemption"]
            .sudo()
            .search([("service_order_id", "=", self.id), ("state", "in", ("reserved", "posted"))])
        )
        return round(held + sum(spent.mapped("amount")), 2)

    def action_cancel(self, *args, **kwargs):
        result = super().action_cancel(*args, **kwargs)
        cancelled = self.filtered(lambda o: o.state == "cancelled")
        if cancelled:
            self.env["fix.loyalty.bill.redemption"].sudo().search(
                [("service_order_id", "in", cancelled.ids), ("state", "=", "reserved")]
            )._fix_release("order cancelled before it was billed")
        return result


class FixConversationLoyalty360(models.Model):
    _inherit = "fix.conversation"

    @api.model
    def _fix_customer_360_extra(self, partner) -> dict:
        extra = super()._fix_customer_360_extra(partner)
        if readable(self.env, "fix.loyalty.account"):
            extra["loyalty"] = [
                {
                    "account": a.name,
                    "programme": a.program_id.display_name or "",
                    "tier": a.tier_id.name or "",
                    "points_balance": a.points_balance,
                    "state": a.state,
                }
                for a in self.env["fix.loyalty.account"].search(
                    [("partner_id", "=", partner.id)], limit=5
                )
            ]
        return extra
