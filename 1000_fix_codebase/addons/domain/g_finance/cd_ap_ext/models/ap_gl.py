# cd_ap_ext — the AP sub-ledger's GL account roles and posting (CD-M52-01).
#
# Every posting goes through M19's hardened engine (post_with_dimensions,
# via the tax engine's post_tax_move). Account roles resolve from system
# parameters cd_ap_ext.account_code.<role>; a role without a configured
# (or default) account FAILS CLOSED with a UserError — nothing is posted to a
# guessed account. Tax roles (input VAT, TDS/VDS payable) are the tax
# engine's, so the AP posting and the VAT sub-ledger reconciliation agree.
from odoo import api, fields, models
from odoo.addons.cd_tax_engine_bd.models.fix_tax_master import tax_account
from odoo.exceptions import UserError


class FixJournalPostingLogAp(models.Model):
    """The AP sub-ledger as a posting source in M19's posting log."""

    _inherit = "fix.journal.posting.log"

    source = fields.Selection(
        selection_add=[("ap_subledger", "AP Sub-ledger (M52)")],
        ondelete={"ap_subledger": lambda recs: recs.write({"source": "api"})},
    )


# role -> (default chart code or None, label)
AP_ACCOUNTS = {
    "ap": ("211000", "Trade payables (control)"),
    # Odoo generic chart: 211100 "Bills to receive" = goods received not invoiced
    "grni": ("211100", "Goods received not invoiced (GRNI clearing)"),
    # A08 M52-F1 (FR-APE-031 P0 / BRU-APE-22 H): the period-end GRNI accrual's
    # own liability seat. Deliberately NOT the `grni` clearing account: receipts,
    # service entries and imports credit the clearing seat live as goods arrive,
    # and the accrual reconciles against that balance — the accrual a second
    # person confirms posts Dr the received-not-invoiced expense accounts / Cr
    # THIS seat at the period end and reverses it the first day of the next
    # period, so it must never pollute the balance it measures. Like
    # supplier_advance there is no default: finance names the account
    # (cd_ap_ext.account_code.grni_accrual) before any posts.
    "grni_accrual": (None, "GRNI period-end accrual liability"),
    "expense": (None, "Default purchase / expense account"),
    "employee_payable": (None, "Employee reimbursements payable"),
    "employee_advance": (None, "Employee advances and floats"),
    # a supplier paid before delivery against its proforma (M16 advance): an
    # asset until the supplier's bill takes it back. No default: finance names
    # the account (cd_ap_ext.account_code.supplier_advance) before any posts.
    "supplier_advance": (None, "Advances to suppliers"),
    # FR-APE-027 / BRU-APE-20: money withheld from a sub-contractor's bill
    # until the contractual release date or certified completion. A liability
    # of its own until the approved release pays it, so the bill's payable and
    # the payable ageing never include it. No default: finance names the
    # account (cd_ap_ext.account_code.retention_payable) before any bill with
    # retention posts; a bill without retention never needs it.
    "retention_payable": (None, "Retention payable (sub-contractors)"),
    # A08 M52-8: an advance recovered through payroll clears against salaries
    # payable; Odoo generic chart: 230000 "Salary Payable"
    "salary_payable": ("230000", "Salaries payable (payroll recovery of advances)"),
    # A06 D2 / D5 (owner decisions 20 Nov 2026, legacy chart): a bill's price
    # difference to the goods' receipt value is purchase price variance 600007;
    # the part caused only by the exchange rate moving between the order's
    # stamped rate and the bill (or payment) date is FX gain/loss 500030.
    "ppv": ("600007", "Purchase price variance"),
    "fx_gain_loss": ("500030", "Foreign exchange gain / loss"),
}
TAX_ROLES = ("vat_input", "tds_payable", "vds_payable")


def ap_account(env, company, role):
    """The company's GL account for an AP role — refused when unconfigured."""
    if role in TAX_ROLES:
        return tax_account(env, company, role)
    default, label = AP_ACCOUNTS[role]
    param = "cd_ap_ext.account_code.%s" % role
    code = env["ir.config_parameter"].sudo().get_param(param) or default
    account = env["account.account"]
    if code:
        account = (
            env["account.account"]
            .with_company(company)
            .search([("code", "=", code), ("company_ids", "in", company.id)], limit=1)
        )
    if not account:
        # round 7 (SETUP-4): name the code that is not in the chart, and say
        # where to set it - the role is refused before any posting starts
        bad = (" - '%s' is not in the chart" % code) if code else ""
        raise UserError(
            "No GL account for %s in %s%s: set the account in configuration (system "
            "parameter %s, an account code of this company's chart). Nothing was posted."
            % (label, company.name, bad, param)
        )
    return account


AP_ACCOUNT_PARAM_PREFIX = "cd_ap_ext.account_code."


class IrConfigParameterApAccounts(models.Model):
    """Round 7 (SETUP-4): an AP account role names an account that exists.
    The setup data set cd_ap_ext.account_code.grni_accrual / retention_payable
    to 990254 / 990255, which no chart holds: nothing said so until a GRNI
    accrual or a retention bill failed at posting. A person setting a role
    to a code no company's chart holds is now refused (an empty value clears
    it), and the documents check their role before they post."""

    _inherit = "ir.config_parameter"

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._fix_check_ap_account_code(vals.get("key"), vals.get("value"))
        return super().create(vals_list)

    def write(self, vals):
        if "value" in vals or "key" in vals:
            for rec in self:
                self._fix_check_ap_account_code(
                    vals.get("key", rec.key), vals.get("value", rec.value)
                )
        return super().write(vals)

    @api.model
    def _fix_check_ap_account_code(self, key, value):
        # a person configuring (settings, the setup loader); the module's own
        # install-time defaults run as the superuser and are not refused here
        # (the documents still refuse an unresolvable role before posting)
        if self.env.su:
            return
        if not key or not str(key).startswith(AP_ACCOUNT_PARAM_PREFIX):
            return
        code = (value or "").strip()
        if not code:
            return
        role = key[len(AP_ACCOUNT_PARAM_PREFIX) :]
        if role not in AP_ACCOUNTS:
            return
        found = (
            self.env["account.account"]
            .sudo()
            .with_context(active_test=False)
            .search_count([("code", "=", code)], limit=1)
        )
        if not found:
            raise UserError(
                "%s: account code %s is not in the chart of accounts. Set the account in "
                "configuration to an existing account code (%s)."
                % (key, code, AP_ACCOUNTS[role][1])
            )


PURCHASE_JOURNAL_PARAM = "cd_ap_ext.bill_journal_code"
# The name the first seed wrote and the databases carry. The reader looked only
# at the name above, so the configured journal was ignored; still honoured.
LEGACY_PURCHASE_JOURNAL_PARAM = "cd_ap_ext.purchase_journal_code"


def ap_journal(env, company, kind):
    """kind 'purchase': the purchase journal configured in
    cd_ap_ext.bill_journal_code (legacy name: cd_ap_ext.purchase_journal_code),
    or the company's only purchase journal — never a guess between several;
    kind 'payment': the bank journal configured in
    cd_ap_ext.payment_journal_code (required — money leaving the company is
    never posted to a guessed bank)."""
    icp = env["ir.config_parameter"].sudo()
    Journal = env["account.journal"]
    if kind == "purchase":
        code = (
            icp.get_param(PURCHASE_JOURNAL_PARAM)
            or icp.get_param(LEGACY_PURCHASE_JOURNAL_PARAM)
            or ""
        ).strip()
        domain = [("company_id", "=", company.id), ("type", "=", "purchase")]
        if code:
            journal = Journal.search([*domain, ("code", "=", code)], limit=1)
            if not journal:
                raise UserError(
                    "No purchase journal with code %s in %s for vendor bill postings (system "
                    "parameter %s). Nothing was posted."
                    % (code, company.name, PURCHASE_JOURNAL_PARAM)
                )
            return journal
        journals = Journal.search(domain, limit=2)
        if not journals:
            raise UserError(
                "No purchase journal in %s for vendor bill postings (system parameter "
                "%s). Nothing was posted." % (company.name, PURCHASE_JOURNAL_PARAM)
            )
        if len(journals) > 1:
            raise UserError(
                "%s has more than one purchase journal: set system parameter %s to the code "
                "of the journal vendor bills post to. Nothing was posted."
                % (company.name, PURCHASE_JOURNAL_PARAM)
            )
        return journals
    code = icp.get_param("cd_ap_ext.payment_journal_code")
    journal = Journal
    if code:
        journal = Journal.search(
            [
                ("company_id", "=", company.id),
                ("code", "=", code),
                ("type", "in", ("bank", "cash")),
            ],
            limit=1,
        )
    if not journal or not journal.default_account_id:
        raise UserError(
            "No payment bank journal configured in %s: set system parameter "
            "cd_ap_ext.payment_journal_code to the code of the bank journal vendor and "
            "employee payments leave from. Nothing was posted." % company.name
        )
    return journal


def _ap_posting_dims(env):
    """Dimensions for every AP-family GL posting (the AR pattern): the
    configured default cost centre and business line, so COA-003 rules on
    tax-payable and expense accounts are satisfied. Values come from config
    params — postings never invent values beyond configured defaults."""
    param = env["ir.config_parameter"].sudo().get_param
    return {
        "cost_centre": param("cd_ap_ext.default_cost_centre")
        or param("cd_billing_engine.default_cost_centre")
        or "CORP",
        "business_line": param("cd_ap_ext.default_business_line")
        or param("cd_billing_engine.default_business_line")
        or "RETAIL",
    }


def _line_vals(account, label, dr, cr, partner, foreign=None, company_currency=None):
    """One journal line. `foreign` = (currency, signed amount in it) for a line
    carried in a foreign currency (A06 P01 / D5: the BDT debit or credit is the
    company's figure, amount_currency the document's)."""
    vals = {
        "account_id": account.id,
        "name": label,
        "debit": round(dr, 2),
        "credit": round(cr, 2),
        "partner_id": partner.id if partner else False,
    }
    if foreign:
        currency, amount = foreign
        if currency and currency != company_currency:
            vals["currency_id"] = currency.id
            vals["amount_currency"] = round(amount, currency.decimal_places)
    return vals


def post_ap_move(
    env, company, journal, entry_date, ref, lines, operating_unit=None, line_dimensions=None
):
    """Post a balanced AP entry; lines: [(account, label, debit, credit, partner)]
    or, for a line in a foreign currency, (account, label, debit, credit,
    partner, (currency, signed amount_currency)).
    Same engine as the tax subledger, plus the AP default cost-centre and
    business-line dimensions on every line (COA-003). line_dimensions: {index
    into `lines`: {dimension: value}} overrides them on one line (an expense
    line's own cost centre, BRU-APE-16)."""
    from odoo.addons.cd_gl_ext.models.fix_gl_ext import post_with_dimensions

    debit = round(sum(line[2] for line in lines), 2)
    credit = round(sum(line[3] for line in lines), 2)
    if abs(debit - credit) > 0.005:
        raise UserError("Unbalanced posting refused (%.2f / %.2f)" % (debit, credit))
    ou = operating_unit or env["operating.unit"].search([("company_id", "=", company.id)], limit=1)
    move_vals = {
        "journal_id": journal.id,
        "company_id": company.id,
        "date": entry_date,
        "ref": ref,
        "move_type": "entry",
        "line_ids": [
            (0, 0, _line_vals(*line, company_currency=company.currency_id))
            for line in lines
            if round(line[2], 2) or round(line[3], 2)
        ],
    }
    line_dims = {"operating_unit_id": ou.id} if ou else {}
    line_dims.update(_ap_posting_dims(env))
    kept = [i for i, line in enumerate(lines) if round(line[2], 2) or round(line[3], 2)]
    overrides = line_dimensions or {}
    dims = {
        position: {**line_dims, **{k: v for k, v in overrides.get(i, {}).items() if v}}
        for position, i in enumerate(kept)
    }
    move, _attached = post_with_dimensions(env, move_vals, dims, source="ap_subledger")
    return move


def reconcile_payables(env, payment_moves, document_moves):
    """ERP readiness D2 (P1): a settlement clears the bills it pays.

    Reconcile the open payable lines of `payment_moves` (a payment-run
    payment, an external settlement) with the open payable lines of the
    documents they settle (`document_moves`: the bills' entries and the debit /
    credit notes netted with them), account by account. A partial settlement
    leaves the residual open, so the AP proof (residual of the bills' payable
    lines) and the GL agree. Lines on a non-reconcilable account are left
    alone (Odoo cannot reconcile them). Runs as the superuser: the
    reconciliation is the posting's consequence, not a separate permission."""
    moves = (payment_moves | document_moves).sudo().filtered(lambda m: m.state == "posted")
    payable_accounts = (payment_moves.sudo().line_ids.mapped("account_id")).filtered(
        lambda a: a.account_type == "liability_payable" and a.reconcile
    )
    for account in payable_accounts:
        lines = moves.line_ids.filtered(
            lambda line, acc=account: line.account_id == acc
            and not line.reconciled
            and abs(line.amount_residual) > 0.005
        )
        if lines.filtered(lambda line: line.balance > 0) and lines.filtered(
            lambda line: line.balance < 0
        ):
            lines.reconcile()
