# cd_front_desk_finance — the drawer's cash-outs reach the GL.
#
# A02 pass 2 (M04-01 / X5-02, P0; owner decision D2, 20 Nov 2026): a petty
# expense, a staff advance or a safe drop posted from the drawer lowered the
# shift's expected cash and nothing else. The drawer account (100108) kept
# cash the drawer no longer held, the expense never reached the P&L, the
# advance was owed by nobody and the safe held nothing on the books; the M50
# deposit then credited the drawer for cash already gone.
#
# Posting a cash-out now posts one entry through M19, as the system on behalf
# of the cashier (she holds no accounting role):
#   petty expense   Dr expense by category / Cr drawer cash
#                     Miscellaneous  cd_front_desk_finance.account_code.petty_expense       500211
#                     Conveyance     cd_front_desk_finance.account_code.petty_conveyance    500002
#                     Entertainment  cd_front_desk_finance.account_code.petty_entertainment 500011
#   staff advance   Dr Advance Loan (Office Employee) with the employee's
#                   partner (cd_front_desk_finance.account_code.staff_advance, 100029)
#                   / Cr drawer cash
#   safe drop       Dr Cash in Safe (cd_cash_position.account_code.branch_safe,
#                   100112) / Cr drawer cash; the M50 deposit may bank the safe
#   field shortage  Dr payroll recovery with the employee's partner
#                   (cd_cash_position.account_code.rider_shortage_payroll, as
#                   the rider COD shortage) / Cr drawer cash (D20)
# on the Bangladesh day it was posted, with the branch's dimensions (the
# branch's operating unit) and the shift's company.
#
# Pending, never lost (the variance-posting pattern): an account that does not
# resolve rolls the entry back on its own savepoint; the cash-out stands, the
# movement is marked pending with the reason, and Retry Posting or the hourly
# job posts it once configured. The movement row is locked while it posts and
# the entry is linked before anything else can run, so nothing posts twice.
# Two refusals happen up front instead, because the cash would otherwise
# leave for a place the books cannot name: a safe drop when no safe account
# exists, and a staff advance whose employee has no partner to owe it.
from __future__ import annotations

import logging

from odoo import api, fields, models
from odoo.addons.cd_billing_engine.models.fix_ar_engine import _ar_journal
from odoo.addons.cd_front_desk.models.fix_cash_movement import CASH_OUT_TYPES
from odoo.exceptions import UserError

from .fix_counter_sale_posting import RETRY_GROUPS, _message, resolve_account
from .fix_engine_ext import MOVEMENT_SOURCE
from .fix_order_cash_receipt import dhaka_today

_logger = logging.getLogger(__name__)

MOVEMENT_POSTING_STATES = [
    ("none", "Nothing to Post"),
    ("pending", "Pending Posting"),
    ("posted", "Posted"),
]
MOVEMENT_POSTING_FIELDS = {
    "posting_state",
    "posting_note",
    "posting_attempted_at",
    "move_id",
    "debit_account_id",
}
CATEGORY_ROLE = {
    "misc": "petty_expense",
    "conveyance": "petty_conveyance",
    "entertainment": "petty_entertainment",
}
# the roles whose line carries the employee as partner
PARTNER_ROLES = ("staff_advance", "payroll_recovery")


class FixCashMovementPosting(models.Model):
    _inherit = "fix.cash.movement"

    posting_state = fields.Selection(
        MOVEMENT_POSTING_STATES,
        string="In GL",
        default="none",
        required=True,
        readonly=True,
        copy=False,
        index=True,
        help="Whether the cash-out reached the GL (Dr expense / staff advance / safe / payroll "
        "recovery, Cr drawer cash). Pending: see the note; Retry Posting and the hourly job "
        "post it once the cause is fixed.",
    )
    posting_note = fields.Text(string="Posting Note", readonly=True, copy=False)
    posting_attempted_at = fields.Datetime(string="Last Posting Run", readonly=True, copy=False)
    move_id = fields.Many2one(
        "account.move", string="GL Entry", readonly=True, copy=False, index=True
    )
    debit_account_id = fields.Many2one(
        "account.account", string="Booked To", readonly=True, copy=False
    )

    def _fix_guarded_fields(self) -> set:
        # the posting outcome is the system's: nobody types it
        return super()._fix_guarded_fields() | MOVEMENT_POSTING_FIELDS

    # ------------------------------------------------------------ roles
    def _cdff_debit_role(self) -> str:
        self.ensure_one()
        kind = self.movement_type
        if kind == "petty_expense":
            return CATEGORY_ROLE.get(self.expense_category or "misc", "petty_expense")
        if kind == "staff_advance":
            return "staff_advance"
        if kind == "safe_drop":
            return "branch_safe"
        if kind == "field_shortage":
            return "payroll_recovery"
        return ""

    def _cdff_partner(self):
        """The employee who owes the advance / shortage, as a ledger party."""
        self.ensure_one()
        employee = self.employee_id.sudo()
        partner = employee.work_contact_id or employee.user_id.partner_id
        if not partner:
            raise UserError(
                "%s has no work contact: an advance or a shortage is booked against the "
                "employee, so give the employee a work contact first."
                % (employee.name or "The staff member")
            )
        return partner

    # ------------------------------------------------------------ transitions
    def action_post(self):
        for rec in self:
            rec._cdff_check_before_cash_leaves()
        return super().action_post()

    def _cdff_check_before_cash_leaves(self):
        """The two cash-outs the books must be able to name before the cash
        leaves: the safe a drop goes into, the employee who owes an advance."""
        self.ensure_one()
        if self.movement_type == "safe_drop":
            company = self.shift_id.company_id
            safe, why = resolve_account(self.env, company, "branch_safe")
            if not safe:
                raise UserError(
                    "Safe drop refused: the branch safe has no GL account, so the cash would "
                    "leave the drawer for nowhere on the books. %s" % why
                )
        elif self.movement_type == "staff_advance" and self.employee_id:
            self._cdff_partner()

    def action_retry_posting(self):
        """Post a cash-out the GL still owes (idempotent)."""
        if not (self.env.su or any(self.env.user.has_group(g) for g in RETRY_GROUPS)):
            raise UserError("Only front-desk or finance staff may retry a cash-out's posting.")
        self._cdff_post_movements()
        return True

    @api.model
    def _cron_retry_movement_postings(self, limit=200):
        """Hourly: post every cash-out still pending (a movement posted before
        this bridge was installed is 'none' and left alone: its day may be in a
        closed period; finance books those by hand)."""
        moves = self.sudo().search(
            [("state", "=", "posted"), ("posting_state", "=", "pending")],
            order="posting_attempted_at asc, id asc",
            limit=limit,
        )
        moves._cdff_post_movements()
        return len(moves)

    # ---------------------------------------------------------------- engine
    def _cdff_owed(self) -> bool:
        self.ensure_one()
        return (
            self.state == "posted"
            and self.movement_type in CASH_OUT_TYPES
            and not self.move_id
            and round(self.amount or 0.0, 2) > 0
        )

    def _cdff_post_movements(self):
        for rec in self:
            if rec.state == "posted" and rec.movement_type in CASH_OUT_TYPES:
                rec._cdff_post_one()

    def _cdff_post_one(self):
        self.ensure_one()
        mv = self.sudo()
        self.env.flush_all()
        # one runner per movement: a concurrent retry waits, then finds nothing
        self.env.cr.execute("SELECT id FROM fix_cash_movement WHERE id = %s FOR UPDATE", [mv.id])
        mv.invalidate_recordset()
        problem = None
        if mv._cdff_owed():
            try:
                with self.env.cr.savepoint():
                    mv._cdff_post_move()
            except Exception as exc:
                if not isinstance(exc, UserError | ValueError):
                    _logger.exception("cash movement %s: posting failed", mv.id)
                problem = _message(exc)
        if mv.move_id:
            new = "posted"
        elif mv._cdff_owed():
            new = "pending"
        else:
            new = "none"
        note = ("GL entry: %s" % problem) if problem else False
        changed = (new, note) != (mv.posting_state, mv.posting_note or False)
        mv._guarded().write(
            {
                "posting_state": new,
                "posting_note": note,
                "posting_attempted_at": fields.Datetime.now(),
            }
        )
        if changed and new != "none":
            label = dict(MOVEMENT_POSTING_STATES)[new]
            shift = mv.shift_id
            shift.message_post(
                body="%s in GL: %s%s" % (mv.name, label, (" — %s" % note) if note else "")
            )

    def _cdff_post_move(self):
        shift = self.shift_id
        company = shift.company_id
        role = self._cdff_debit_role()
        target, target_why = resolve_account(self.env, company, role)
        drawer, drawer_why = resolve_account(self.env, company, "drawer_cash")
        missing = [why for why in (target_why, drawer_why) if why]
        if missing:
            raise UserError(" ".join(missing))
        journal = _ar_journal(self.env, company)
        if not journal:
            raise UserError("No general journal in %s to post the cash-out to." % company.name)
        partner = self._cdff_partner() if role in PARTNER_ROLES else self.env["res.partner"]
        amount = round(self.amount, 2)
        types = dict(self._fields["movement_type"].selection)
        label = "%s — %s" % (types.get(self.movement_type, ""), self.reason or "")
        ref = "Drawer cash-out %s, shift #%s %s — BDT %.2f (%s)" % (
            self.name,
            shift.id,
            shift.shift_date,
            amount,
            shift.branch_id.display_name or "",
        )
        lines = [
            (target, label, amount, 0.0, partner),
            (drawer, "Drawer cash out: %s" % self.name, 0.0, amount, self.env["res.partner"]),
        ]
        dims = self.env["fix.ar.invoice"]._ar_posting_dims(shift.branch_id.id)
        move = self.env["account.move"]._fix_post_via_m19(
            {
                "journal_id": journal.id,
                "company_id": company.id,
                "date": self._cdff_day(),
                "ref": ref,
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "account_id": acc.id,
                            "name": text,
                            "debit": dr,
                            "credit": cr,
                            "partner_id": who.id or False,
                        },
                    )
                    for acc, text, dr, cr, who in lines
                ],
            },
            MOVEMENT_SOURCE,
            source_ref="fix.cash.movement,%s" % self.id,
            dimension_by_line={i: dict(dims) for i in range(len(lines))},
        )
        self._guarded().write({"move_id": move.id, "debit_account_id": target.id})

    def _cdff_day(self):
        """The Bangladesh day the cash left the drawer."""
        if not self.posted_at:
            return dhaka_today()
        return fields.Date.context_today(
            self.with_context(tz="Asia/Dhaka"), timestamp=self.posted_at
        )


class FixCashShiftMovementPosting(models.Model):
    _inherit = "fix.cash.shift"

    def _post_cash_movement(self, field, amount, reference=None, movement=None):
        """A cash-out marked posted is booked in the same transaction."""
        result = super()._post_cash_movement(field, amount, reference=reference, movement=movement)
        if movement:
            movement.sudo()._cdff_post_movements()
        return result

    # ------------------------------------------------ D20: field cash shortage
    def _fix_book_field_cash_shortage(self, employee, amount, reference=None):
        """D20 (A02 pass 2): a technician handed in less field cash than this
        shift's drawer took on his declaration: the shortfall leaves the
        drawer (a field_shortage movement) and posts Dr payroll recovery
        (employee) / Cr drawer cash.

        A02 independent audit M02-N1 (P0): called on the MODEL with a field
        cash reconciliation (cash still with the technician, no drawer ever
        held it), this posted Dr payroll payable / Cr cash shortage: an expense
        account credited, the customer's AR untouched, and a later hand-in
        raised a second receipt while the payroll deduction stood. A counted
        shortage is now booked on the ORDERS whose cash is missing (receipts
        Dr staff receivable / Cr AR, fix.service.order._fdf_book_field_cash_short,
        driven by fix.field.cash.recon._fix_book_shortage), so the model-level
        call is refused."""
        if not self:
            raise UserError(
                "A field cash shortage counted on a reconciliation is booked on the orders whose "
                "cash is missing (Dr staff receivable / Cr the customer's AR): confirm the "
                "reconciliation; nothing is booked to the cash shortage expense."
            )
        recon = employee if employee and "employee_id" in employee._fields else None
        person = recon.employee_id if recon else employee
        ref = (reference or (recon.name if recon else "") or "").strip()
        return super()._fix_book_field_cash_shortage(person, amount, ref)

    # ------------------------------------- M02-N1: a short technician's cash
    def _fdf_post_field_cash_recovery(self, amount, employee, reference):
        """A02 independent audit M02-N1: a technician hands in field cash that
        was already booked as his shortage. The customer's AR was cleared when
        the shortage was booked (Dr staff receivable / Cr AR), so no receipt is
        raised: the cash enters this open drawer and clears what the
        technician owes: Dr drawer cash / Cr staff receivable (employee).
        Idempotent on ``reference``. Returns the GL entry."""
        self.ensure_one()
        partner = _staff_partner(employee)
        return self._fdf_post_staff_cash_in(
            amount,
            reference,
            credit=staff_receivable_account(self.env, self.company_id),
            credit_partner=partner,
            label="Field cash short earlier, handed in by %s" % employee.sudo().name,
            source_key="field_cash_recovery",
        )

    def _fdf_post_field_cash_overage(self, amount, employee, reference):
        """A02 independent audit M02-N10: a technician counted more field
        cash than his jobs explain and hands the surplus in: the cash enters
        this open drawer, Dr drawer cash / Cr cash overage (the drawer
        overage account, cd_front_desk_finance.account_code.cash_overage).
        Idempotent on ``reference``. Returns the GL entry."""
        self.ensure_one()
        overage, why = resolve_account(self.env, self.company_id, "cash_overage")
        if not overage:
            raise UserError("Field cash surplus refused: %s" % why)
        return self._fdf_post_staff_cash_in(
            amount,
            reference,
            credit=overage,
            credit_partner=self.env["res.partner"],
            label="Field cash surplus handed in by %s" % employee.sudo().name,
            source_key="field_cash_overage",
        )

    def _fdf_post_staff_cash_in(self, amount, reference, credit, credit_partner, label, source_key):
        self.ensure_one()
        try:
            amount = round(float(amount or 0.0), 2)
        except (TypeError, ValueError):
            raise UserError("Field cash handed in is an amount.") from None
        if amount <= 0:
            raise UserError("Field cash handed in must be a positive amount.")
        reference = (reference or "").strip()
        if not reference:
            raise UserError("Field cash handed in carries its reference.")
        company = self.company_id
        source_ref = "%s:%s" % (source_key, reference)
        done = (
            self.env["fix.journal.posting.log"]
            .sudo()
            .search([("source", "=", MOVEMENT_SOURCE), ("source_ref", "=", source_ref)], limit=1)
        )
        if done and done.move_id:
            raise UserError("%s is already in a drawer (%s)." % (reference, done.move_id.name))
        drawer, why = resolve_account(self.env, company, "drawer_cash")
        if not drawer:
            raise UserError("Field cash refused: %s" % why)
        journal = _ar_journal(self.env, company)
        if not journal:
            raise UserError("No general journal in %s to post the field cash to." % company.name)
        # the drawer moves first (open shift, float settled), then the books;
        # both in this transaction: a refusal of either leaves neither
        self._post_cash_movement("field_cash_deposited", amount, reference=reference)
        dims = self.env["fix.ar.invoice"]._ar_posting_dims(self.branch_id.id)
        lines = [
            (drawer, "Field cash in: %s" % reference, amount, 0.0, self.env["res.partner"]),
            (credit, label, 0.0, amount, credit_partner),
        ]
        return self.env["account.move"]._fix_post_via_m19(
            {
                "journal_id": journal.id,
                "company_id": company.id,
                "date": dhaka_today(),
                "ref": "%s, shift #%s — BDT %.2f" % (reference, self.id, amount),
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "account_id": acc.id,
                            "name": text,
                            "debit": dr,
                            "credit": cr,
                            "partner_id": who.id or False,
                        },
                    )
                    for acc, text, dr, cr, who in lines
                ],
            },
            MOVEMENT_SOURCE,
            source_ref=source_ref,
            dimension_by_line={i: dict(dims) for i in range(len(lines))},
        )


# ---------------------------------------------------------------------------
# A02 independent audit M02-N1 (P0): a confirmed field cash shortage
# ---------------------------------------------------------------------------
# The customer paid the technician; the technician did not hand the cash in.
# The customer owes nothing: the order's AR is cleared by a receipt on the
# order, and the receivable moves to the technician:
#   Dr staff receivable (employee as partner) / Cr AR (customer)
# The staff receivable is the treasury's staff cash shortage account
# (cd_cash_position.account_code.rider_shortage, 100203 on the live chart:
# the rider COD shortage lands there too). Nothing is credited to an expense.
# A later hand-in of that cash clears it (Dr drawer / Cr staff receivable,
# _fdf_post_field_cash_recovery) and raises no second receipt; a payroll
# deduction clears it through the treasury recovery (Dr payroll / Cr staff
# receivable, fix_field_cash_recon_treasury.action_clear_variance).
STAFF_RECEIVABLE_PARAM = "cd_cash_position.account_code.rider_shortage"
# context of ONE receipt confirm / reversal: the debit (credit on reversal)
# of the staff receivable carries the employee as partner
STAFF_DEBTOR_CTX = "fdf_staff_debtor"


def staff_receivable_account(env, company):
    """The staff cash shortage receivable (fail closed)."""
    code = env["ir.config_parameter"].sudo().get_param(STAFF_RECEIVABLE_PARAM)
    account = env["account.account"]
    if code:
        account = (
            env["account.account"]
            .sudo()
            .with_company(company)
            .search([("code", "=", code), ("company_ids", "in", company.id)], limit=1)
        )
    if not account:
        raise UserError(
            "No staff cash shortage receivable in %s: set the system parameter %s to its account "
            "code (100203 on the live chart). Nothing is booked to a guessed account."
            % (company.name, STAFF_RECEIVABLE_PARAM)
        )
    return account


def _staff_partner(employee):
    employee = employee.sudo()
    partner = employee.work_contact_id or employee.user_id.partner_id
    if not partner:
        raise UserError(
            "%s has no work contact: field cash he owes is booked against the employee, so give "
            "the employee a work contact first." % (employee.name or "The technician")
        )
    return partner


class FixServiceOrderFieldCashShort(models.Model):
    _inherit = "fix.service.order"

    def _fdf_book_field_cash_short(self, amount, employee, reference):
        """M02-N1: ``amount`` of field cash collected for this order is
        missing (a confirmed count). Receipts on the order, Dr staff
        receivable (``employee``) / Cr the customer's AR: the part the order's
        recorded field settlement still lacks in the books settles it (under
        the settlement's own reference, so M01 verifies it); any rest is the
        customer's credit on the order (an advance receipt), as when field
        cash beyond what the order takes is counted in. Returns the receipts."""
        self.ensure_one()
        amount = round(amount or 0.0, 2)
        Receipt = self.env["fix.ar.receipt"]
        if amount <= 0:
            return Receipt
        partner = _staff_partner(employee)
        company = self.company_id or self.env.company
        account = staff_receivable_account(self.env, company)
        recorded = (
            self.payment_settlement_state in ("settled", "partial")
            and self.settlement_source == "field_collection"
            and (self.settlement_tender or "cash") == "cash"
        )
        take = 0.0
        if recorded:
            missing = round((self.amount_settled_bdt or 0.0) - self._fdf_settled_in_books(), 2)
            take = round(min(amount, max(missing, 0.0)), 2)
        receipts = Receipt
        if take > 0.005:
            receipts |= self._fdf_raise_staff_receipt(
                take, partner, account, self.invoice_ref or reference, advance=False
            )
        rest = round(amount - take, 2)
        if rest > 0.005:
            receipts |= self._fdf_raise_staff_receipt(
                rest, partner, account, reference, advance=True
            )
        return receipts

    def _fdf_raise_staff_receipt(self, amount, partner, account, reference, advance):
        self.ensure_one()
        company = self.company_id or self.env.company
        unit = self.operating_unit_id or self.branch_id.operating_unit_id
        check = self.env["fix.cash.id.check"].sudo().search([("order_id", "=", self.id)], limit=1)
        receipt = (
            self.env["fix.ar.receipt"]
            .sudo()
            .with_company(company)
            .create(
                {
                    "company_id": company.id,
                    "operating_unit_id": unit.id or False,
                    "branch_id": self.branch_id.id,
                    "customer_id": self.customer_id.id,
                    "amount": amount,
                    # how the customer paid: cash, to the technician
                    "method": "cash",
                    "reference": reference,
                    "receipt_date": dhaka_today(),
                    "source_order_id": self.id,
                    "is_order_advance": advance,
                    "cash_id_check_id": check.id or False,
                }
            )
        )
        receipt.with_context(
            **{STAFF_DEBTOR_CTX: {"account": account.id, "partner": partner.id}}
        ).action_confirm()
        if not receipt.posted_move_id:
            # unlike the drawer receipts, this one is never left off the books
            raise UserError(
                "Field cash shortage on %s refused: receipt %s could not be posted (%s)."
                % (self.name, receipt.name, receipt.gl_note or "no journal entry")
            )
        if not advance and not self.settlement_receipt_id:
            self._guarded().write({"settlement_receipt_id": receipt.id})
        self.message_post(
            body="BDT %.2f the customer paid on site never reached a drawer: receipt %s clears the "
            "customer's account and %s owes it (staff receivable %s)."
            % (amount, receipt.name, partner.name, account.code)
        )
        return receipt


class FixArReceiptStaffDebtor(models.Model):
    """A receipt whose money a staff member owes: its debit is the staff
    receivable, with the employee as partner (M02-N1)."""

    _inherit = "fix.ar.receipt"

    def _fix_debit_account(self, role):
        staff = self.env.context.get(STAFF_DEBTOR_CTX)
        if staff and self.source_order_id:
            return self.env["account.account"].sudo().browse(staff["account"])
        return super()._fix_debit_account(role)

    def _fdf_staff_debtor(self):
        """{account, partner} when this confirmed receipt debited the staff
        receivable, else None."""
        self.ensure_one()
        if not (self.posted_move_id and self.account_id):
            return None
        try:
            account = staff_receivable_account(self.env, self.company_id)
        except UserError:
            return None
        if self.account_id != account:
            return None
        line = self.posted_move_id.line_ids.filtered(
            lambda ln: ln.account_id == account and ln.debit > 0
        )[:1]
        if not line.partner_id:
            return None
        return {"account": account.id, "partner": line.partner_id.id}

    def action_reverse(self, reason):
        # the mirror credits the staff receivable for the same employee
        for rec in self:
            staff = rec._fdf_staff_debtor() if rec.state == "confirmed" else None
            target = rec.with_context(**{STAFF_DEBTOR_CTX: staff}) if staff else rec
            super(FixArReceiptStaffDebtor, target).action_reverse(reason)
        return True


class AccountMoveStaffDebtor(models.Model):
    _inherit = "account.move"

    @api.model_create_multi
    def create(self, vals_list):
        """Inside one staff-debtor receipt confirm / reversal (and only
        there), the staff receivable line carries the employee as partner:
        M20's receipt posting leaves its money line without one."""
        staff = self.env.context.get(STAFF_DEBTOR_CTX)
        if staff:
            for vals in vals_list:
                for command in vals.get("line_ids") or []:
                    if (
                        isinstance(command, list | tuple)
                        and len(command) == 3
                        and command[0] == 0
                        and isinstance(command[2], dict)
                        and command[2].get("account_id") == staff["account"]
                        and not command[2].get("partner_id")
                    ):
                        command[2]["partner_id"] = staff["partner"]
        return super().create(vals_list)
