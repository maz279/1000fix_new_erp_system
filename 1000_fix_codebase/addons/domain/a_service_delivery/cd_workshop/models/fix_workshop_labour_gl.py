# A02 independent audit, lead gaps (1 Dec 2026): M01-N10 - workshop labour
# cost never reached M53 or the GL.
#
# The job's labour (labour_cost: the work clock at the workshop's hourly rate,
# or the figure a supervisor recorded where the workshop has no rate) and the
# order's cost and margin fields existed (S3), but no journal entry carried
# the labour into the cost of the repair: the order branch's margin showed the
# parts cost only, and payroll stayed a period expense with nothing absorbed.
#
# When the job's labour is complete - the job leaves the bench as Ready, or is
# written off as Unrepairable - the labour is ABSORBED into the cost of
# service, once per job:
#
#   Dr labour cost of service   (cd_workshop.account_code.labour_cost)
#      on the ORDER branch's operating unit and branch (the order's revenue is
#      booked there; the same rule M01-N9 gave the parts cost line)
#   Cr labour absorbed          (cd_workshop.account_code.labour_absorbed)
#      on the workshop's operating unit (whose staff did the work), else the
#      order branch's
#
# through the M19 posting API (post_with_dimensions, source workshop_labour),
# at the Dhaka business date, and M53 (repair cost lines for margin analysis,
# M31 spec 12.2) is fed the event workshop.job.labour_absorbed.
#
# Fail-closed (OWNER): neither account has a default. While either parameter
# is unset, or names an account not in the company's chart, or no journal /
# operating unit resolves, NOTHING is posted: the job records the absorption
# as deferred with the reason, Finance gets one to-do, and the hourly cron
# retries every deferred job once the owner has named the accounts. The job's
# own workflow is never blocked by the books.
from odoo import api, fields, models
from odoo.exceptions import UserError

LABOUR_COST_PARAM = "cd_workshop.account_code.labour_cost"
LABOUR_ABSORBED_PARAM = "cd_workshop.account_code.labour_absorbed"
LABOUR_JOURNAL_PARAM = "cd_workshop.labour_posting.journal_code"
# the general journal automated cost postings already use (cd_inventory)
STOCK_JOURNAL_PARAM = "cd_inventory.stock_posting.journal_code"
STOCK_JOURNAL_DEFAULT = "STJ"
SOURCE = "workshop_labour"
# the job states at which its labour is complete
LABOUR_DONE_STATES = ("ready", "unrepairable")
FINANCE_GROUP = "account.group_account_manager"
DEFERRED_SUMMARY = "Workshop labour not in the GL: %s"


def _param(env, key):
    value = env["ir.config_parameter"].sudo().get_param(key)
    return value.strip() if isinstance(value, str) and value.strip() else None


class FixJournalPostingLogWorkshop(models.Model):
    """Workshop labour absorption as a source in M19's posting log."""

    _inherit = "fix.journal.posting.log"

    source = fields.Selection(
        selection_add=[(SOURCE, "Workshop Labour Absorption (M31)")],
        ondelete={SOURCE: lambda recs: recs.write({"source": "api"})},
    )


class FixWorkshopJobLabourGl(models.Model):
    _inherit = "fix.workshop.job"

    labour_gl_state = fields.Selection(
        [
            ("posted", "Posted to the GL"),
            ("deferred", "Deferred (accounts not set)"),
            ("none", "No labour to absorb"),
        ],
        string="Labour in the GL",
        readonly=True,
        copy=False,
        help="M01-N10: the job's labour absorbed into the cost of service once its labour "
        "is complete (Ready or Unrepairable). Deferred: nothing was posted; the reason says "
        "what Finance must set.",
    )
    labour_gl_move_id = fields.Many2one(
        "account.move", string="Labour Journal Entry", readonly=True, copy=False
    )
    labour_gl_amount = fields.Monetary(
        string="Labour Absorbed (BDT)", currency_field="currency_id", readonly=True, copy=False
    )
    labour_gl_note = fields.Text(string="Labour Posting Note", readonly=True, copy=False)

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {
            "labour_gl_state",
            "labour_gl_move_id",
            "labour_gl_amount",
            "labour_gl_note",
        }

    # ------------------------------------------------------------ the hook
    def _transition(self, new_state: str):
        result = super()._transition(new_state)
        if new_state in LABOUR_DONE_STATES:
            self.filtered(lambda j: j.state == new_state)._m31_absorb_labour()
        return result

    # ------------------------------------------------------------ resolution
    def _m31_labour_ref(self) -> str:
        self.ensure_one()
        return "LAB/%s" % self.name

    def _m31_labour_company(self):
        self.ensure_one()
        job = self.sudo()
        return job.order_id.company_id or job.company_id

    def _m31_labour_order_dims(self, company):
        """The order branch's OU and branch (M01-N9 rule), else the job's OU."""
        self.ensure_one()
        job = self.sudo()
        branch = job.order_id.branch_id if job.order_id else job.order_id.browse()
        ou = branch.operating_unit_id if branch else branch.browse()
        if ou and (not ou.company_id or ou.company_id == company):
            return {"operating_unit_id": ou.id, "branch_id": branch.id}
        if job.operating_unit_id and (
            not job.operating_unit_id.company_id or job.operating_unit_id.company_id == company
        ):
            return {"operating_unit_id": job.operating_unit_id.id}
        return None

    def _m31_labour_absorbed_dims(self, company, cost_dims):
        """The workshop's OU (its staff did the work), else the cost line's."""
        self.ensure_one()
        ou = self.sudo().operating_unit_id
        if ou and (not ou.company_id or ou.company_id == company):
            dims = {"operating_unit_id": ou.id}
            if cost_dims.get("operating_unit_id") == ou.id and cost_dims.get("branch_id"):
                dims["branch_id"] = cost_dims["branch_id"]
            return dims
        return dict(cost_dims)

    @api.model
    def _m31_labour_account(self, company, param, what):
        code = _param(self.env, param)
        if not code:
            raise UserError("No GL account is named for %s (system parameter %s)." % (what, param))
        account = (
            self.env["account.account"]
            .sudo()
            .with_company(company)
            .search([("code", "=", code), ("company_ids", "in", company.id)], limit=1)
        )
        if not account:
            raise UserError(
                "Account %s (%s, system parameter %s) is not in the chart of %s."
                % (code, what, param, company.name)
            )
        return account

    @api.model
    def _m31_labour_journal(self, company):
        code = (
            _param(self.env, LABOUR_JOURNAL_PARAM)
            or _param(self.env, STOCK_JOURNAL_PARAM)
            or STOCK_JOURNAL_DEFAULT
        )
        journal = (
            self.env["account.journal"]
            .sudo()
            .search(
                [("company_id", "=", company.id), ("code", "=", code), ("type", "=", "general")],
                limit=1,
            )
        )
        if not journal:
            raise UserError(
                "No general journal %s in %s for the labour posting (system parameter %s)."
                % (code, company.name, LABOUR_JOURNAL_PARAM)
            )
        return journal

    # ------------------------------------------------------------ posting
    def _m31_absorb_labour(self):
        """Post each job's labour absorption once. Returns {job id: state}."""
        out = {}
        for job in self:
            out[job.id] = job._m31_absorb_labour_one()
        return out

    def _m31_existing_labour_move(self, company):
        self.ensure_one()
        return (
            self.env["account.move"]
            .sudo()
            .search(
                [
                    ("company_id", "=", company.id),
                    ("ref", "=", self._m31_labour_ref()),
                    ("state", "=", "posted"),
                ],
                limit=1,
            )
        )

    def _m31_absorb_labour_one(self):
        self.ensure_one()
        job = self.sudo()
        if job.labour_gl_state in ("posted", "none"):
            return job.labour_gl_state  # once per job: a re-run is a no-op
        amount = round(job.labour_cost or 0.0, 2)
        if amount <= 0.0:
            job._guarded().write(
                {"labour_gl_state": "none", "labour_gl_amount": 0.0, "labour_gl_note": False}
            )
            return "none"
        company = job._m31_labour_company()
        existing = job._m31_existing_labour_move(company)
        if existing:
            # posted by an earlier run whose stamp did not land: adopt it
            job._guarded().write(
                {
                    "labour_gl_state": "posted",
                    "labour_gl_move_id": existing.id,
                    "labour_gl_amount": amount,
                    "labour_gl_note": False,
                }
            )
            return "posted"
        try:
            with self.env.cr.savepoint():
                move = job._m31_post_labour_move(company, amount)
        except UserError as exc:
            job._m31_defer_labour(str(exc.args[0] if exc.args else exc))
            return "deferred"
        job._guarded().write(
            {
                "labour_gl_state": "posted",
                "labour_gl_move_id": move.id,
                "labour_gl_amount": amount,
                "labour_gl_note": False,
            }
        )
        job._m31_close_labour_todo()
        job.message_post(
            body="Labour BDT %.2f absorbed into the cost of service: journal entry %s."
            % (amount, move.name)
        )
        job._m31_publish_labour(move, amount)
        return "posted"

    def _m31_post_labour_move(self, company, amount):
        """One balanced entry through the M19 posting API."""
        from odoo.addons.cd_gl_ext.models.fix_gl_ext import post_with_dimensions
        from odoo.addons.cd_inventory.models.fix_valuation_suspense import dhaka_today

        self.ensure_one()
        cost_account = self._m31_labour_account(
            company, LABOUR_COST_PARAM, "the labour cost of service"
        )
        absorbed_account = self._m31_labour_account(
            company, LABOUR_ABSORBED_PARAM, "labour absorbed (the payroll cost recovered)"
        )
        cost_dims = self._m31_labour_order_dims(company)
        if not cost_dims:
            raise UserError(
                "Job %s has no operating unit: neither its order's branch nor its workshop "
                "names one." % self.name
            )
        absorbed_dims = self._m31_labour_absorbed_dims(company, cost_dims)
        order = self.order_id.sudo()
        label = "Workshop labour %s%s" % (self.name, (" - order %s" % order.name) if order else "")
        su = self.env(su=True)
        move, _dims = post_with_dimensions(
            su(context=dict(su.context, allowed_company_ids=[company.id])),
            {
                "move_type": "entry",
                "company_id": company.id,
                "journal_id": self._m31_labour_journal(company).id,
                "date": dhaka_today(self.completed_at or None),
                "ref": self._m31_labour_ref(),
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "account_id": cost_account.id,
                            "name": label,
                            "debit": amount,
                            "credit": 0.0,
                        },
                    ),
                    (
                        0,
                        0,
                        {
                            "account_id": absorbed_account.id,
                            "name": label,
                            "debit": 0.0,
                            "credit": amount,
                        },
                    ),
                ],
            },
            {0: cost_dims, 1: absorbed_dims},
            source=SOURCE,
            source_ref=self._m31_labour_ref(),
        )
        return move

    def _m31_labour_todo_user(self):
        """Finance (a named finance manager, else the workshop's manager, else
        the administrator who holds the finance role): someone always sees it."""
        self.ensure_one()
        group = self.env.ref(FINANCE_GROUP, raise_if_not_found=False)
        finance = (
            group.sudo().all_user_ids.filtered(lambda u: u.active and not u.share)
            if group
            else self.env["res.users"]
        )
        named = finance.filtered(lambda u: u.id > 2).sorted("id")[:1]
        return named or self.sudo().workshop_id.manager_id.user_id or finance.sorted("id")[:1]

    def _m31_defer_labour(self, reason):
        self.ensure_one()
        job = self.sudo()
        note = (
            "Labour BDT %.2f of %s was NOT posted: %s OWNER - Finance names the accounts in "
            "system parameters %s (Dr, the labour cost of service) and %s (Cr, labour absorbed); "
            "the hourly retry then posts it."
            % (job.labour_cost or 0.0, job.name, reason, LABOUR_COST_PARAM, LABOUR_ABSORBED_PARAM)
        )
        first = job.labour_gl_state != "deferred"
        job._guarded().write(
            {
                "labour_gl_state": "deferred",
                "labour_gl_amount": 0.0,
                "labour_gl_note": note,
            }
        )
        if first:
            job.message_post(body=note)
        job._m31_prompt_once(job._m31_labour_todo_user(), DEFERRED_SUMMARY % job.name, note)

    def _m31_close_labour_todo(self):
        self.ensure_one()
        self.env["mail.activity"].sudo().search(
            [
                ("res_model", "=", self._name),
                ("res_id", "=", self.id),
                ("summary", "=", DEFERRED_SUMMARY % self.name),
            ]
        ).action_done()

    def _m31_publish_labour(self, move, amount):
        """M53 (M31 spec 12.2: repair cost lines for margin analysis)."""
        from libs.py.fix_events import publish

        self.ensure_one()
        job = self.sudo()
        order = job.order_id
        publish(
            self.env,
            "workshop.job.labour_absorbed",
            "fix.workshop.job",
            job.id,
            {
                "job_id": job.id,
                "job_name": job.name,
                "order_id": order.id or False,
                "order_reference": order.name or "",
                "branch_id": order.branch_id.id or False,
                "operating_unit_id": (job._m31_labour_order_dims(move.company_id) or {}).get(
                    "operating_unit_id", False
                ),
                "workshop_id": job.workshop_id.id,
                "labour_cost": amount,
                "parts_cost": round(job.parts_total or 0.0, 2),
                "consumables_cost": round(job._m31_consumables_cost(), 2),
                "total_repair_cost": round(job.total_repair_cost or 0.0, 2),
                "move_id": move.id,
                "move_name": move.name,
                "currency": job.currency_id.name or "BDT",
                "idempotency_key": job._m31_labour_ref(),
            },
        )

    # ------------------------------------------------------------ retry
    @api.model
    def _cron_retry_labour_absorption(self):
        """Hourly: post every deferred job once Finance has named the accounts."""
        jobs = self.sudo().search(
            [("labour_gl_state", "=", "deferred"), ("state", "not in", ("cancelled",))]
        )
        results = jobs._m31_absorb_labour()
        return {
            "posted": sum(1 for s in results.values() if s == "posted"),
            "deferred": sum(1 for s in results.values() if s == "deferred"),
        }

    def action_retry_labour_posting(self):
        """Finance / a workshop supervisor retries a deferred posting now."""
        if not (
            self.env.su
            or self.env.user.has_group(FINANCE_GROUP)
            or self.env.user.has_group("cd_workshop.group_fix_workshop_manager")
        ):
            raise UserError("Only Finance or a Workshop Supervisor retries a labour posting.")
        jobs = self.filtered(lambda j: j.labour_gl_state == "deferred")
        return jobs._m31_absorb_labour()
