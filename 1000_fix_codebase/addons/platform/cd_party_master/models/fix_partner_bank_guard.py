# ERP readiness round 6 (FIN4 NEW-FIN4-3, security): every employee read every
# res.partner.bank account number - suppliers', customers' and colleagues'
# salary accounts - through the stock ACL (base/security/ir.model.access.csv,
# vendor: not edited here).
#
# Done as a FIELD guard, like the partner personal-field guard
# (fix_partner_personal.py), through res.partner.bank._has_field_access, which
# the ORM asks on every read, write, search leaf and fields_get (Odoo 19). The
# account number (and its sanitized twin and routing number) is read only by
# the finance, treasury, payroll, HR and procurement-steward roles and
# administrators - and by the account's own holder (the user's partner or
# their employee work contact); the company's own accounts stay public.
# Everyone else still reads the row's bank
# (bank_id) and sees it named by its bank, never by its number.
# System steps run sudo (the ORM skips field access for the superuser);
# portal / public users keep their own record rules (a supplier on the vendor
# portal reads their own account).
from odoo import api, models
from odoo.exceptions import AccessError

BANK_NUMBER_FIELDS = frozenset(
    {"acc_number", "sanitized_acc_number", "fix_routing_number", "fix_confirmed_fingerprint"}
)

BANK_NUMBER_READERS = ",".join(
    (
        "base.group_system",
        "base.group_erp_manager",
        # finance, AP / AR, treasury (payment runs, bank reconciliation)
        "account.group_account_invoice",
        "account.group_account_user",
        "account.group_account_manager",
        "account.group_account_readonly",
        # payroll (BEFTN salary file) and HR (the employee master's account)
        "cd_payroll_bd.group_payroll_officer",
        "cd_payroll_bd.group_payroll_manager",
        "cd_payroll_bd.group_payroll_release",
        "cd_hr_core.group_hr_officer",
        "cd_hr_core.group_hr_finance",
        "hr.group_hr_user",
        # procurement: the supplier steward proposes a bank change, the
        # supplier / procurement approver confirms it
        "cd_vendor_portal.group_fix_supplier_steward",
        "cd_vendor_portal.group_fix_supplier_approver",
        "cd_requisition.group_fix_procurement_manager",
        "cd_requisition.group_fix_procurement_approver",
    )
)


class ResPartnerBankNumberGuard(models.Model):
    _inherit = "res.partner.bank"

    @api.model
    def _fix_reads_bank_numbers(self) -> bool:
        env = self.env
        if env.su:
            return True
        user = env.user
        if not user._is_internal():
            return True  # portal / public: their own record rules decide
        return user.has_groups(BANK_NUMBER_READERS)

    def _fix_own_holder_ids(self) -> set:
        user = self.env.user.sudo()
        # the user's own accounts, and the company's own (printed on every
        # invoice and receipt)
        own = {user.partner_id.id, *user.company_ids.partner_id.ids}
        if "employee_ids" in user._fields:
            own |= set(user.employee_ids.mapped("work_contact_id").ids)
        return own

    def _fix_all_own(self) -> bool:
        if not self._ids:
            return False
        holders = set(self.sudo().mapped("partner_id").ids)
        return bool(holders) and holders <= self._fix_own_holder_ids()

    def search_fetch(self, domain, field_names=None, offset=0, limit=None, order=None):
        """Round 7 (PPL5-2): the account holder reads their own number through
        search_read / web_search_read. The ORM checks field access on the
        EMPTY model there (before the rows are known), where "all rows are
        the holder's own" cannot be true - so a holder was refused their own
        salary account. For a user who does not read bank numbers, the rows
        are found first without the number fields; the number fields are then
        fetched for the rows found only when every one is the user's own
        (still refused otherwise, and a search BY a number field stays
        refused at the domain)."""
        numbers = BANK_NUMBER_FIELDS & set(field_names or ())
        if not numbers or self.env.su or self._fix_reads_bank_numbers():
            return super().search_fetch(
                domain, field_names, offset=offset, limit=limit, order=order
            )
        rest = [name for name in field_names if name not in numbers]
        records = super().search_fetch(domain, rest, offset=offset, limit=limit, order=order)
        if records:
            records.fetch(list(numbers))  # field access is checked on the rows found
        return records

    def _has_field_access(self, field, operation):
        if (
            field.name in BANK_NUMBER_FIELDS
            and field.model_name == "res.partner.bank"
            and not self.env.su
            and not self._fix_reads_bank_numbers()
        ):
            return self._fix_all_own()
        return super()._has_field_access(field, operation)

    @api.depends("acc_number", "bank_id")
    @api.depends_context("uid")
    def _compute_display_name(self):
        if self.env.su or self._fix_reads_bank_numbers():
            return super()._compute_display_name()
        own = self._fix_own_holder_ids()
        mine = self.filtered(lambda b: b.sudo().partner_id.id in own)
        if mine:
            super(ResPartnerBankNumberGuard, mine)._compute_display_name()
        for bank in self - mine:
            bank.display_name = "%s account" % (bank.sudo().bank_id.name or "Bank")
        return None

    def _fix_label_for(self, user_env):
        """{id: the name `user_env`'s user may see} - round 7 (SCM5-1).

        Surfaces that read many2one names sudo (the P03 lists, forms and
        pickers) ask the comodel for its label: under sudo this model's
        display name is the full account number. The name is computed in the
        user's own, non-sudo environment (the guard above), and an account
        whose row the user may not read at all is named by its bank."""
        env = user_env(su=False)
        out = {}
        for bank in self.with_env(env):
            try:
                out[bank.id] = bank.display_name
            except AccessError:
                out[bank.id] = "%s account" % (bank.sudo().bank_id.name or "Bank")
        return out
