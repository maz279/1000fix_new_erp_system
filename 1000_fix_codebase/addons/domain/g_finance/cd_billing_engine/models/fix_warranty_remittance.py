# An OEM warranty remittance reaches AR (A02 ERP audit X-10, 19 Nov 2026).
#
# A Claim Decision Officer records the brand's payment against its bank
# reference (cd_warranty_claims action_record_remittance). That wrote the
# amount on the claim and published warranty_claim.remitted, which nothing
# consumes: the brand's M20 invoice for the claim stayed open on AR after the
# claim was remitted and closed, aged and chased for money already received.
#
# A remittance is now booked: a confirmed M20 bank receipt on the brand
# (Dr bank / Cr AR) applied to the claim's OEM invoice up to its residual. The
# money is collected against the receivable the books hold, so a remittance
# that arrives BEFORE finance has issued that invoice waits on the claim and
# is booked the moment the invoice is issued (the claim already cannot close
# without the invoice, E3-07).
#
# ERP readiness round 2 (N2, 1 Dec 2026): a remittance is a bank transfer, and
# a bank transfer posts to the ONE bank account it landed in (D5). The claim
# asked only for the amount and the reference, so on a company with several
# bank journals every booking was refused (fix_ar_engine
# _fix_receiving_bank_journal) and the brand's money never reached AR. The
# officer now names the receiving bank journal (required when the company
# keeps more than one); it is kept on the claim, so a remittance recorded
# before the OEM invoice is issued is booked into that bank when it is.
from odoo import api, fields, models
from odoo.addons.cd_warranty_claims.models.fix_warranty_claims import OFFICER_GROUP, _assert_role
from odoo.exceptions import UserError, ValidationError

from .fix_billing_engine import dhaka_date

# a remittance matched from a brand-remittance batch names its bank there
_CTX_BANK = "fix_remittance_bank_journal_id"


def _company_banks(env, company):
    return (
        env["account.journal"]
        .sudo()
        .search([("company_id", "=", company.id), ("type", "=", "bank")], order="name, id")
        .filtered("default_account_id")
    )


def _bank_choices(banks):
    return ", ".join("%s = %s" % (bank.id, bank.name) for bank in banks)


def _resolve_bank_journal(env, company, bank_journal_id, what):
    """The bank journal the brand's transfer landed in: the one named, or the
    company's only bank journal. Refused when the company keeps several and
    none is named, or when the one named is not a bank account of the
    company. Empty when the company keeps no bank journal (the AR 'bank'
    role then stands, as on any receipt)."""
    try:
        journal_id = int(bank_journal_id or 0)
    except (TypeError, ValueError) as exc:
        raise UserError("%s: the bank account is a bank journal id." % what) from exc
    banks = _company_banks(env, company)
    if journal_id:
        journal = env["account.journal"].sudo().browse(journal_id).exists()
        if not journal or journal not in banks:
            raise UserError(
                "%s: journal %s is not a bank account of %s. Name one of: %s."
                % (what, journal_id, company.name, _bank_choices(banks) or "none")
            )
        return journal
    if len(banks) > 1:
        raise UserError(
            "%s is a bank transfer: name the bank account it landed in (bank journal id): %s."
            % (what, _bank_choices(banks))
        )
    return banks


class FixWarrantyClaimRemittanceReceipt(models.Model):
    _inherit = "fix.warranty.claim"

    remittance_receipt_ids = fields.Many2many(
        "fix.ar.receipt",
        "fix_warranty_claim_remittance_receipt_rel",
        "claim_id",
        "receipt_id",
        string="Remittance Receipts (M20)",
        readonly=True,
        copy=False,
    )
    remittance_bank_journal_id = fields.Many2one(
        "account.journal",
        string="Remittance Received Into (Bank)",
        readonly=True,
        copy=False,
        help="The company bank account the brand's transfer was credited to; the remittance "
        "receipt debits that bank's own account.",
    )

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {
            "remittance_receipt_ids",
            "remittance_bank_journal_id",
        }

    def action_record_remittance(self, amount: float, bank_ref: str, bank_journal_id=None):
        """Record the brand's money (cd_warranty_claims) and book it on AR, into
        the bank account it landed in (N2)."""
        _assert_role(self.env, OFFICER_GROUP, "Recording an OEM remittance")
        bank_journal_id = bank_journal_id or self.env.context.get(_CTX_BANK)
        journals = {
            claim.id: _resolve_bank_journal(
                self.env,
                claim.company_id,
                bank_journal_id,
                "Claim %s's remittance" % claim.claim_no,
            )
            for claim in self
        }
        result = super().action_record_remittance(amount, bank_ref)
        for claim in self:
            if journals[claim.id]:
                claim._guarded().write({"remittance_bank_journal_id": journals[claim.id].id})
            claim._fix_book_pending_remittance()
        return result

    def action_book_remittance(self, bank_journal_id=None):
        """A recorded remittance not on AR yet (recorded before the receiving
        bank was asked for, on a company with several bank journals): the
        Claim Decision Officer names the bank, and it is booked now, or when
        finance issues the OEM invoice."""
        _assert_role(self.env, OFFICER_GROUP, "Booking an OEM remittance")
        for claim in self:
            if claim._fix_remittance_unbooked() <= 0.005:
                raise UserError("Claim %s has no remittance waiting to be booked." % claim.claim_no)
            journal = _resolve_bank_journal(
                self.env,
                claim.company_id,
                bank_journal_id,
                "Claim %s's remittance" % claim.claim_no,
            )
            claim._guarded().write({"remittance_bank_journal_id": journal.id or False})
            claim._fix_book_pending_remittance()
        return True

    def _fix_remittance_unbooked(self) -> float:
        self.ensure_one()
        booked = sum(
            self.remittance_receipt_ids.filtered(lambda r: r.state == "confirmed").mapped("amount")
        )
        return round((self.remittance_amount or 0.0) - booked, 2)

    def _fix_book_pending_remittance(self):
        """Book what the brand remitted and the books do not hold yet, once
        the claim's OEM invoice is issued; until then say so on the claim."""
        self.ensure_one()
        pending = self._fix_remittance_unbooked()
        if pending <= 0.005:
            return self.env["fix.ar.receipt"]
        invoice = self._oem_invoice()
        if not invoice or invoice.state not in ("issued", "paid"):
            self.message_post(
                body="Remittance of BDT %.2f is recorded but not yet on AR: it is booked against "
                "the brand's OEM invoice when finance issues it." % pending
            )
            return self.env["fix.ar.receipt"]
        booked_refs = {
            (r.reference or "").strip()
            for r in self.remittance_receipt_ids
            if r.state == "confirmed"
        }
        refs = [
            r.strip()
            for r in (self.remittance_ref or "").split(",")
            if r.strip() and r.strip() not in booked_refs
        ]
        # finance may already have booked the brand's bank deposit by hand:
        # the remittance is then that receipt, never a second Dr bank
        existing = self._fix_remittance_receipt_on_books(invoice, refs)
        if existing:
            return self._fix_link_remittance_receipt(invoice, existing)
        invoice.invalidate_recordset(["amount_residual"])
        if invoice.state == "paid" or invoice.amount_residual <= 0.005:
            self.message_post(
                body="Remittance of BDT %.2f (%s) is not booked: OEM invoice %s is already paid, "
                "so finance has booked this money. Reconcile the bank deposit with the receipt "
                "that paid the invoice." % (pending, ", ".join(refs) or "-", invoice.name)
            )
            return self.env["fix.ar.receipt"]
        return self._fix_book_remittance(
            invoice, pending, ", ".join(refs) if refs else self.claim_no
        )

    def _fix_remittance_receipt_on_books(self, invoice, refs):
        """A confirmed receipt of the brand carrying one of the remittance's
        bank references, not yet tied to a claim."""
        if not refs:
            return self.env["fix.ar.receipt"]
        brand = invoice.customer_id.commercial_partner_id
        Claim = self.env["fix.warranty.claim"].sudo()
        candidates = (
            self.env["fix.ar.receipt"]
            .sudo()
            .search([("state", "=", "confirmed"), ("reference", "in", refs)])
            .filtered(lambda r: r.customer_id.commercial_partner_id == brand)
        )
        for receipt in candidates:
            if receipt in self.remittance_receipt_ids:
                continue
            if Claim.search_count([("remittance_receipt_ids", "in", receipt.ids)]):
                continue
            return receipt
        return self.env["fix.ar.receipt"]

    def _fix_link_remittance_receipt(self, invoice, receipt):
        self.ensure_one()
        self._guarded().write({"remittance_receipt_ids": [(4, receipt.id)]})
        invoice.invalidate_recordset(["amount_residual"])
        receipt.invalidate_recordset(["unapplied_amount"])
        applied = round(min(receipt.unapplied_amount, invoice.amount_residual), 2)
        if invoice.state == "issued" and applied > 0.005:
            self.env["fix.ar.allocation"].sudo().create(
                {"receipt_id": receipt.id, "invoice_id": invoice.id, "amount": applied}
            )
        self.message_post(
            body="Remittance matched to receipt %s already on the books; BDT %.2f applied to OEM "
            "invoice %s." % (receipt.name, max(applied, 0.0), invoice.name)
        )
        return receipt

    def _fix_book_remittance(self, invoice, amount, bank_ref):
        self.ensure_one()
        Receipt = self.env["fix.ar.receipt"].sudo().with_company(invoice.company_id)
        receipt = Receipt.create(
            {
                "company_id": invoice.company_id.id,
                "operating_unit_id": invoice.operating_unit_id.id or False,
                "branch_id": invoice.branch_id.id or False,
                "customer_id": invoice.customer_id.id,
                "amount": amount,
                "method": "bank_transfer",
                "bank_journal_id": self.remittance_bank_journal_id.id or False,
                "reference": (bank_ref or "").strip() or self.claim_no,
                "receipt_date": dhaka_date(fields.Datetime.now()),
            }
        )
        receipt.action_confirm()
        self._guarded().write({"remittance_receipt_ids": [(4, receipt.id)]})
        invoice.invalidate_recordset(["amount_residual"])
        applied = round(min(receipt.amount, invoice.amount_residual), 2)
        if invoice.state == "issued" and applied > 0.005:
            self.env["fix.ar.allocation"].sudo().create(
                {"receipt_id": receipt.id, "invoice_id": invoice.id, "amount": applied}
            )
        self.message_post(
            body="Remittance %s of BDT %.2f booked as receipt %s; BDT %.2f applied to OEM "
            "invoice %s." % (bank_ref, amount, receipt.name, max(applied, 0.0), invoice.name)
        )
        return receipt


class FixArInvoiceBooksClaimRemittance(models.Model):
    _inherit = "fix.ar.invoice"

    def action_issue(self):
        result = super().action_issue()
        Claim = self.env["fix.warranty.claim"].sudo()
        for invoice in self.filtered(
            lambda i: i.source_model == "fix.warranty.claim" and i.state in ("issued", "paid")
        ):
            claim = Claim.browse(invoice.source_id).exists()
            if not claim:
                continue
            # N2: the invoice is issued whatever the claim's booking says. A
            # remittance recorded before the bank was asked for, on a company
            # with several bank journals, waits on the claim, which says so
            # (Book Remittance names the bank).
            try:
                with self.env.cr.savepoint():
                    claim._fix_book_pending_remittance()
            except UserError as exc:
                claim.message_post(
                    body="OEM invoice %s is issued, but the remittance of BDT %.2f is not on AR "
                    "yet: %s Use Book Remittance to name the bank account it landed in."
                    % (
                        invoice.name,
                        claim._fix_remittance_unbooked(),
                        exc.args[0] if exc.args else exc,
                    )
                )
        return result


class FixBrandRemittanceBank(models.Model):
    """A brand payment split across claims landed in ONE bank account: the
    batch names it, and each claim's remittance is booked into it (N2)."""

    _inherit = "fix.brand.remittance"

    bank_journal_id = fields.Many2one(
        "account.journal",
        string="Received Into (Bank)",
        domain="[('type', '=', 'bank'), ('company_id', '=', company_id)]",
        help="The company bank account the brand's payment was credited to. Required when the "
        "company keeps more than one bank account.",
    )

    def _fix_form_locked_fields(self) -> set:
        locked = super()._fix_form_locked_fields()
        if len(self) == 1 and self.id and self.state != "draft":
            locked |= {"bank_journal_id"}
        return locked

    @api.constrains("bank_journal_id", "company_id")
    def _check_bank_journal(self):
        for rec in self.filtered("bank_journal_id"):
            journal = rec.bank_journal_id.sudo()
            if journal.type != "bank" or journal.company_id != rec.company_id:
                raise ValidationError(
                    "Received Into must be a bank account of %s." % rec.company_id.name
                )

    def write(self, vals):
        if "bank_journal_id" in vals and any(rec.state != "draft" for rec in self):
            raise UserError("A matched remittance is a record of what the bank received.")
        return super().write(vals)

    def action_match(self):
        for rec in self:
            super(
                FixBrandRemittanceBank, rec.with_context(**{_CTX_BANK: rec.bank_journal_id.id})
            ).action_match()
        return True
