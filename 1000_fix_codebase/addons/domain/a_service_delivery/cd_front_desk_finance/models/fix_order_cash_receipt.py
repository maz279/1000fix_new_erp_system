# A service order's money reaches the books (A02 ERP audit, 19 Nov 2026).
#
# On a copy of fix_real a BDT 1,150 counter settlement went into the branch
# drawer (fix.cash.shift cash_payments) and nowhere else: no GL entry, no AR
# receipt. When the order closed, M20 issued its invoice (Dr AR 1,150 /
# Cr revenue 1,000 / Cr VAT 150) and nothing paid it, so the customer who had
# paid showed BDT 1,150 owing, aged and dunned; and the M50 deposit then
# credited the drawer account for cash that had never been debited to it. The
# same held for M02 field cash and for wallet / card payments.
#
# Every VERIFIED counter or field settlement now raises a confirmed M20
# receipt for the order:
#   cash            Dr drawer cash (cd_cash_position.account_code.branch_cash,
#                   the account the M50 deposit credits) / Cr AR control
#   wallet / card   Dr the channel clearing of the receipt method / Cr AR
# posted as the system on the cashier's behalf (she holds no accounting role,
# as with the counter sale). A counter settlement is verified when taken; a
# field collection when a cashier accepts / verifies it (never the technician).
# The receipt is the order's settlement evidence: when the order is invoiced,
# the invoice applies it (fix.ar.invoice._fix_apply_order_settlement).
#
# High-value cash: the statutory NID is the M04 High-Value Cash ID Check on the
# order, which keeps only the last 4 digits; the receipt takes that check as
# its NID evidence instead of a typed number.
import pytz
from odoo import api, fields, models
from odoo.addons.cd_billing_engine.models.fix_ar_engine import _ar_account
from odoo.exceptions import UserError

from .fix_counter_sale_posting import resolve_account

# settlement tender (cd_front_desk SETTLEMENT_TENDERS) -> M20 receipt method
TENDER_RECEIPT_METHOD = {
    "cash": "cash",
    "bkash": "bkash",
    "nagad": "nagad",
    "rocket": "mobile_wallet",
    "upay": "mobile_wallet",
    "card": "card",
    "sslcommerz": "card",
    # A02 pass 2 (D1): the rider's cash on delivery: Dr COD clearing / Cr AR
    "cod": "cod",
}
# money that is counted, not matched by a transaction ID (M04-02)
COUNTED_METHODS = ("cash", "cod")
# counter sale payment_method -> M20 receipt method (M04-N2: one TrxID family)
COUNTER_SALE_METHOD = {
    "bkash": "bkash",
    "nagad": "nagad",
    "rocket": "mobile_wallet",
    "upay": "mobile_wallet",
    "card": "card",
}


def fdf_check_reference_unused(
    env, company, method, reference, what, allow_receipt=None, exclude_sales=None
):
    """M04-02 (A02 pass 2): a wallet / card transaction ID pays once. Refuse
    ``reference`` when a confirmed M20 receipt of the same method in the
    company already carries it (as its number or its reference), unless that
    receipt is ``allow_receipt`` (a field TrxID matched to the customer's own
    receipt booked first). Cash and COD are counted, never matched by ID."""
    ref = (reference or "").strip()
    if not ref or not method or method in COUNTED_METHODS:
        return
    dup = (
        env["fix.ar.receipt"]
        .sudo()
        .search(
            [
                ("company_id", "=", company.id),
                ("state", "=", "confirmed"),
                ("method", "=", method),
                "|",
                ("reference", "=ilike", ref),
                ("name", "=ilike", ref),
            ]
        )
    )
    if allow_receipt:
        dup -= allow_receipt
    if dup:
        raise UserError(
            "%s refused: transaction %s is already on confirmed receipt %s (%s, BDT %.2f). "
            "A wallet or card transaction pays once; ask for the customer's own TrxID."
            % (what, ref, dup[0].name, dup[0].customer_id.display_name or "-", dup[0].amount)
        )
    # A02 independent audit M04-N2: a counter sale is paid by the same TrxID
    # rule, but it books no M20 receipt (it posts straight to the books), so
    # one bKash TrxID paid two counter sales and then a service order. The
    # counter sales of the company are searched too: the sales of one basket
    # share its one payment, and a sale is not its own duplicate.
    families = [k for k, m in COUNTER_SALE_METHOD.items() if m == method]
    if families and "fix.counter.sale" in env:
        domain = [
            ("company_id", "=", company.id),
            ("state", "in", ("confirmed", "refunded")),
            ("payment_method", "in", families),
            ("transaction_ref", "=ilike", ref),
        ]
        if exclude_sales:
            domain.append(("id", "not in", exclude_sales.ids))
            baskets = (
                exclude_sales.mapped("basket_id") if "basket_id" in exclude_sales._fields else None
            )
            if baskets:
                domain += ["|", ("basket_id", "=", False), ("basket_id", "not in", baskets.ids)]
        sale = env["fix.counter.sale"].sudo().search(domain, limit=1)
        if sale:
            raise UserError(
                "%s refused: transaction %s already paid counter sale %s (BDT %.2f). A wallet "
                "or card transaction pays once; ask for the customer's own TrxID."
                % (what, ref, sale.name, sale.total)
            )


class FixServiceOrderSettlementReceipt(models.Model):
    _inherit = "fix.service.order"

    settlement_receipt_id = fields.Many2one(
        "fix.ar.receipt",
        string="Settlement Receipt (M20)",
        readonly=True,
        copy=False,
        index=True,
        help="The M20 receipt raised for the money the counter or a field technician took: "
        "Dr drawer cash or channel clearing / Cr the customer's AR. The order's invoice "
        "applies it.",
    )

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {"settlement_receipt_id"}

    # ------------------------------------------------------------ triggers
    def _fix_record_settlement(self, amount_bdt, reference, source):
        tender = self.env.context.get("fd_settlement_tender")
        if tender and tender not in COUNTED_METHODS and source in ("counter", "field_collection"):
            # M04-02: the TrxID of a wallet / card payment pays once
            for order in self:
                order._fdf_check_trxid(tender, reference, source)
        if source == "counter" and fd_tender(self.env) == "cash":
            # BRU-FRD-04: high-value cash needs the customer's NID first. M04-N8
            # (A02 independent audit): the threshold is the ORDER's cash, not
            # this payment's: 40,000 on site and 40,000 at the counter is
            # 80,000 in cash from one customer for one job.
            Check = self.env["fix.cash.id.check"]
            for order in self:
                Check._hv_require(order, order._fdf_order_cash_total(amount_bdt), True)
        self.ensure_one()
        # A top-up adds to a verified settlement. The receipt books exactly the
        # money THIS call took, by THIS call's tender and reference: the order's
        # settlement_tender / settlement_source / invoice_ref describe the first
        # payment (a bKash settlement topped up in cash booked the cash to the
        # bKash clearing, and a top-up on an order first settled from an M20
        # receipt booked nothing at all; A02 ERP review, 20 Nov 2026).
        before = 0.0
        if source == "cod":
            # interface contract: the COD receipt counts what was recorded
            # before (verified or not), so only this call's money is booked.
            # A02 pass 2 review: this counted it only when the earlier
            # payment was itself COD, so the balance of an order part-paid on
            # site in cash booked the technician's part to COD clearing too.
            before = (
                self.amount_settled_bdt or 0.0
                if self.payment_settlement_state in ("settled", "partial")
                else 0.0
            )
        result = super()._fix_record_settlement(amount_bdt, reference, source)
        if source == "counter":
            # A02 independent audit M04-N1 (P0): counter money is verified when
            # it is taken (only a Service Order Cashier takes it), so its
            # receipt is raised now, for exactly this call's amount, even when
            # an earlier field part of the order is still unverified. The
            # receipt waited for the WHOLE order to be verified: the balance of
            # an order part-paid on site reached no ledger at all.
            taken = round(float(amount_bdt or 0.0), 2)
            if taken > 0.005:
                self._fdf_raise_settlement_receipt(
                    taken, tender=fd_tender(self.env), reference=reference
                )
        elif source == "cod":
            # D1 / interface contract: the rider (or courier) holds the
            # customer's cash: the receipt is raised when the COD settlement
            # is recorded, Dr COD clearing (100204) / Cr the customer's AR; the
            # drawer never moves. The rider's COD settlement (or the courier
            # remittance) relieves the clearing and verifies the order
            taken = round((self.amount_settled_bdt or 0.0) - before, 2)
            if taken > 0.005:
                self._fdf_raise_settlement_receipt(taken, tender="cod", reference=reference)
        return result

    def _fdf_order_cash_total(self, extra=0.0) -> float:
        """M04-N8: the cash this customer has paid for the order, plus
        ``extra`` now: every confirmed cash receipt on the order (settlements
        and advances such as a cash diagnostic fee) and the money recorded on
        the order and not yet booked when its first payment was cash (a field
        part payment still with the technician)."""
        self.ensure_one()
        Receipt = self.env["fix.ar.receipt"].sudo()
        receipts = Receipt.search([("source_order_id", "=", self.id), ("state", "=", "confirmed")])
        booked_cash = sum(receipts.filtered(lambda r: r.method == "cash").mapped("amount"))
        settled_in_books = sum(receipts.filtered(lambda r: not r.is_order_advance).mapped("amount"))
        unbooked = max(round(self._fix_recorded_so_far() - settled_in_books, 2), 0.0)
        if (self.settlement_tender or "cash") != "cash":
            unbooked = 0.0
        try:
            extra = float(extra or 0.0)
        except (TypeError, ValueError):
            extra = 0.0
        return round(booked_cash + unbooked + extra, 2)

    def _fdf_check_trxid(self, tender, reference, source):
        """M04-02: refuse a wallet / card reference another receipt or another
        order's settlement already holds. A field TrxID may match the
        customer's own receipt booked first (_fdf_existing_m20_receipt)."""
        self.ensure_one()
        ref = (reference or "").strip()
        method = TENDER_RECEIPT_METHOD.get(tender)
        if not ref or not method or method in COUNTED_METHODS:
            return
        company = self.company_id or self.env.company
        allow = self.env["fix.ar.receipt"]
        if source == "field_collection":
            allow = self._fix_find_m20_receipt(ref, 0.0) or allow
        fdf_check_reference_unused(
            self.env, company, method, ref, "Payment for %s" % self.name, allow_receipt=allow
        )
        same_method = [t for t, m in TENDER_RECEIPT_METHOD.items() if m == method]
        other = self.sudo().search(
            [
                ("id", "!=", self.id),
                ("company_id", "=", company.id),
                ("invoice_ref", "=ilike", ref),
                ("settlement_tender", "in", same_method),
                ("payment_settlement_state", "in", ("settled", "refund_due")),
            ],
            limit=1,
        )
        if other:
            raise UserError(
                "Payment for %s refused: transaction %s already settled order %s. A wallet or "
                "card transaction pays once." % (self.name, ref, other.name)
            )

    def action_verify_settlement(self):
        result = super().action_verify_settlement()
        self._fdf_receipt_if_verified()
        return result

    def _fdf_receipt_if_verified(self):
        """Raise the receipt for a field collection once a cashier verifies
        it (a counter settlement raises its own when it is taken)."""
        for order in self:
            # interface contract (D3): a verified PART payment is booked too,
            # for the part paid
            # M04-N1: or the counter took the balance of an order whose field
            # part was still unverified (the source is then "counter"; the
            # counter's own money is booked already, the field part is not)
            if not (
                order.payment_settlement_state in ("settled", "partial")
                and order.settlement_verified
                and order.settlement_source in ("field_collection", "counter")
            ):
                continue
            if order._fdf_existing_m20_receipt():
                continue  # a field TrxID verified against a receipt already booked
            missing = round((order.amount_settled_bdt or 0.0) - order._fdf_settled_in_books(), 2)
            if missing > 0.005:
                order._fdf_raise_settlement_receipt(missing)

    def _fdf_settled_in_books(self) -> float:
        """What the order's settlement receipts already hold (not advances)."""
        self.ensure_one()
        receipts = (
            self.env["fix.ar.receipt"]
            .sudo()
            .search(
                [
                    ("source_order_id", "=", self.id),
                    ("state", "=", "confirmed"),
                    ("is_order_advance", "=", False),
                ]
            )
        )
        return sum(receipts.mapped("amount"))

    def _fdf_existing_m20_receipt(self):
        """A field TrxID verified against an M20 receipt already booked."""
        self.ensure_one()
        if self.settlement_source != "field_collection" or not self.invoice_ref:
            return self.env["fix.ar.receipt"]
        # the customer's own receipt only: another customer's receipt carrying
        # the same TrxID must not stand in for this order's money
        partner = self.customer_id.commercial_partner_id
        return (
            self.env["fix.ar.receipt"]
            .sudo()
            .search(
                [
                    ("state", "=", "confirmed"),
                    ("source_order_id", "in", (False, self.id)),
                    ("is_order_advance", "=", False),
                    (
                        "id",
                        "not in",
                        self.env["fix.ar.receipt"]
                        .sudo()
                        .search(
                            [("source_order_id", "=", self.id), ("is_order_advance", "=", False)]
                        )
                        .ids,
                    ),
                    "|",
                    ("name", "=", self.invoice_ref),
                    ("reference", "=", self.invoice_ref),
                ]
            )
            .filtered(lambda r: r.customer_id.commercial_partner_id == partner)[:1]
        )

    # ------------------------------------------------------------ printing
    # A02 independent audit M04-N10: no A02 screen printed the repair's tax
    # invoice or the customer's money receipt. The order's print menu asks for
    # these variants; the documents themselves are M20's (cd_doc_suite).
    ORDER_PRINT_REPORTS = {
        "invoice": ("fix.ar.invoice", "cd_doc_suite.report_invoice"),
        "invoice_80": ("fix.ar.invoice", "cd_doc_suite.report_invoice_receipt"),
        "money_receipt": ("fix.ar.receipt", "cd_doc_suite.report_money_receipt"),
    }

    def _fd_print_document(self, variant):
        """(report name, records) of the order's M20 document for ``variant``:
        its issued tax invoice (A4 or 80 mm), or every confirmed money
        receipt of the order (advances such as the diagnostic fee and the
        settlement). Refused, with the reason, when there is none yet."""
        self.ensure_one()
        self.check_access("read")
        if variant not in self.ORDER_PRINT_REPORTS:
            raise UserError("Unknown document '%s'." % variant)
        model, report = self.ORDER_PRINT_REPORTS[variant]
        if model == "fix.ar.invoice":
            docs = (
                self.env["fix.ar.invoice"]
                .sudo()
                .search(
                    [
                        ("source_model", "=", self._name),
                        ("source_id", "=", self.id),
                        ("state", "not in", ("draft", "cancelled")),
                    ],
                    order="id desc",
                    limit=1,
                )
            )
            if not docs:
                raise UserError(
                    "Order %s has no issued tax invoice yet: M20 issues it when the device is "
                    "delivered." % self.name
                )
        else:
            docs = (
                self.env["fix.ar.receipt"]
                .sudo()
                .search(
                    [("source_order_id", "=", self.id), ("state", "=", "confirmed")],
                    order="id",
                )
            )
            if not docs:
                raise UserError("Order %s has no money receipt: nothing was paid yet." % self.name)
        if not self.env["ir.actions.report"].sudo()._get_report_from_name(report):
            raise UserError("The %s print is not installed on this server." % variant)
        return report, docs

    def action_print_invoice(self, thermal=False):
        """The URL of the order's tax invoice PDF (A4, or 80 mm)."""
        report, docs = self._fd_print_document("invoice_80" if thermal else "invoice")
        return {"print_url": "/report/pdf/%s/%s" % (report, ",".join(map(str, docs.ids)))}

    def action_print_money_receipt(self):
        """The URL of the order's money receipt(s) PDF."""
        report, docs = self._fd_print_document("money_receipt")
        return {"print_url": "/report/pdf/%s/%s" % (report, ",".join(map(str, docs.ids)))}

    # ------------------------------------------------------------ the receipt
    def _fdf_raise_settlement_receipt(self, amount, tender=None, reference=None):
        self.ensure_one()
        amount = round(amount or 0.0, 2)
        if amount <= 0:
            return self.env["fix.ar.receipt"]
        tender = tender or self.settlement_tender or "cash"
        reference = (reference or "").strip() or self.invoice_ref
        method = TENDER_RECEIPT_METHOD.get(tender)
        if not method:
            raise UserError(
                "Order %s: tender '%s' has no M20 receipt method." % (self.name, tender)
            )
        company = self.company_id or self.env.company
        if method == "cash":
            account, why = resolve_account(self.env, company, "drawer_cash")
            if not account:
                # never take cash the books cannot hold: the settlement rolls back
                raise UserError("Settlement of %s refused: %s" % (self.name, why))
        else:
            # M04-02: also for a top-up, a field verification, any caller
            fdf_check_reference_unused(
                self.env, company, method, reference, "Settlement of %s" % self.name
            )
        unit = self.operating_unit_id or self.branch_id.operating_unit_id
        check = (
            self.env["fix.cash.id.check"].sudo().search([("order_id", "=", self.id)], limit=1)
            if method in COUNTED_METHODS
            else self.env["fix.cash.id.check"]
        )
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
                    "method": method,
                    "reference": reference,
                    "receipt_date": dhaka_today(),
                    "source_order_id": self.id,
                    "cash_id_check_id": check.id or False,
                }
            )
        )
        receipt.action_confirm()
        assert_receipt_posted(receipt, "Settlement of %s" % self.name)
        if not self.settlement_receipt_id:
            self._guarded().write({"settlement_receipt_id": receipt.id})
        self.message_post(
            body="Payment of BDT %.2f (%s) posted to the books as receipt %s."
            % (
                amount,
                dict(self._fields["settlement_tender"].selection).get(tender, tender),
                receipt.name,
            )
        )
        return receipt


def fd_tender(env) -> str:
    return env.context.get("fd_settlement_tender") or "cash"


def dhaka_today():
    """The business day in Dhaka (UTC+6), whoever is signed in: a payment
    taken between 00:00 and 06:00 local belongs to that local day."""
    now = fields.Datetime.now().replace(tzinfo=pytz.UTC)
    return now.astimezone(pytz.timezone("Asia/Dhaka")).date()


def assert_receipt_posted(receipt, what):
    """Money taken for an order is on the books or not taken at all. M20
    confirms a receipt with only a gl_note when it cannot post (no AR
    control, no general journal); for counter / field money that would be
    cash in hand with no ledger entry, so the payment rolls back instead.
    A company with no AR control account at all (no GL configured) is the
    one case M20 itself records as 'not posted'."""
    if receipt.posted_move_id:
        return
    if not _ar_account(receipt.env, receipt.company_id, "ar"):
        return
    raise UserError(
        "%s refused: receipt %s could not be posted to the ledger (%s)."
        % (what, receipt.name, receipt.gl_note or "no journal entry")
    )


class FixArReceiptServiceOrder(models.Model):
    _inherit = "fix.ar.receipt"

    cash_id_check_id = fields.Many2one(
        "fix.cash.id.check", string="High-Value Cash ID Check", readonly=True, copy=False
    )

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {"cash_id_check_id"}

    def _fix_debit_account(self, role):
        if self.source_order_id and self.method == "cash":
            # the drawer: the account the M50 deposit credits
            account, why = resolve_account(self.env, self.company_id, "drawer_cash")
            if not account:
                raise UserError(why)
            return account
        return super()._fix_debit_account(role)

    def _fix_nid_evidenced_elsewhere(self) -> bool:
        check = self.cash_id_check_id
        if (
            check
            and self.source_order_id
            and check.order_id == self.source_order_id
            and check.partner_id.commercial_partner_id == self.customer_id.commercial_partner_id
            and check.amount + 0.005 >= self.amount
        ):
            return True
        return super()._fix_nid_evidenced_elsewhere()


class FixCashIdCheckServiceOrder(models.Model):
    """BRU-FRD-04 for a service order's cash: one check per order."""

    _inherit = "fix.cash.id.check"

    _order_unique = models.Constraint("UNIQUE (order_id)", "A service order has one ID check.")

    order_id = fields.Many2one(
        "fix.service.order", string="Service Order", index=True, ondelete="restrict"
    )

    @api.model
    def _hv_order_target(self, order):
        # M04-N8: the order's whole cash (what is due, or more when part of it
        # was already paid in cash), so one check covers every cash leg
        amount = round(max(order._fix_amount_due(), order._fdf_order_cash_total()), 2)
        return order, amount, True

    @api.model
    def _hv_target_from_vals(self, vals):
        order = self.env["fix.service.order"].browse(vals.get("order_id")).exists()
        if order:
            if vals.get("sale_id") or vals.get("basket_id"):
                raise UserError("Choose the service order, the counter sale or the basket: one.")
            return self._hv_order_target(order)
        return super()._hv_target_from_vals(vals)

    @api.model
    def _hv_is_open(self, record):
        if record._name == "fix.service.order":
            # M04-N8: a part-paid order (or one settled with a field claim not
            # yet verified) still takes cash at the counter: its check may be
            # recorded, or the balance above the threshold was a dead end
            if record.state in ("closed", "cancelled"):
                return False
            if record.payment_settlement_state in ("unpaid", "partial"):
                return True
            return record.payment_settlement_state == "settled" and not record.settlement_verified
        return super()._hv_is_open(record)

    @api.model
    def _hv_check_for(self, record):
        if record._name == "fix.service.order":
            return self.sudo().search([("order_id", "=", record.id)], limit=1)
        return super()._hv_check_for(record)

    @api.model
    def _hv_link_vals(self, record):
        if record._name == "fix.service.order":
            return {"order_id": record.id, "sale_id": False}
        return super()._hv_link_vals(record)
