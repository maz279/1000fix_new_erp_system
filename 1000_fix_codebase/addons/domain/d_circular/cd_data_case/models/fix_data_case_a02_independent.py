# fix_data_case_a02_independent — the A02 independent audit (30 Nov 2026),
# stream S4, for M06.
#
#   M06-N1  owner decision D18, partial recovery under no-data-no-fee: the
#           fee is due only when the customer confirms, at the hand-over
#           counter, that the target data was recovered; otherwise the lab
#           manager sets a REDUCED fee, decided through the M63 inbox. The
#           figure is the deciding lab manager's: nothing here invents it. A
#           partial case invoiced the full fee + donor fee, and nothing
#           recorded the customer's confirmation.
#   M06-N2  a case had no operating unit, so its invoice fell to the
#           company's first unit and its lines carried no branch. The case
#           now records its intake branch, and the unit defaults from it
#           (else the device's branch, else the creating user's own unit);
#           the M20 billing refuses a case with no unit (cd_settlement_ext).
#   M06-N3  the wipe-log FILE could be rewritten after the certificate was
#           verified (only the link was frozen): the bytes of evidence bound
#           to a verified certificate are now frozen too.
#
# FILE NAME IS LOAD-BEARING: imported after fix_data_case_a02r2.
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from libs.py.fix_events import publish

from .fix_data_case import GROUP_LAB_MANAGER, GROUP_OPERATOR, _require_role

CASE = "fix.data.recovery.case"
D18_CONFIRM_MIN = 10
D18_REASON_MIN = 10
FEE_DECIDED_EVENT = "data_case.fee_decided"


class FixApprovalMatrixDataFee(models.Model):
    """The D18 reduced fee as an M63 decision domain."""

    _inherit = "fix.approval.matrix"

    decision_domain = fields.Selection(
        selection_add=[("data_fee_reduction", "Data Recovery Reduced Fee (partial recovery)")],
        ondelete={"data_fee_reduction": "cascade"},
    )


class FixDataRecoveryCaseIndependent(models.Model):
    _inherit = CASE

    # ---- M06-N2: the intake branch and its unit ---------------------------
    branch_id = fields.Many2one(
        "fix.branch",
        string="Intake Branch",
        index=True,
        help="The branch that took the media in. The case's operating unit (and the "
        "unit and branch its invoice posts to) follows it.",
    )
    # ---- M06-N1 (D18) -----------------------------------------------------
    target_data_confirmed_at = fields.Datetime(
        string="Target Data Confirmed At", readonly=True, copy=False
    )
    target_data_confirmed_by_id = fields.Many2one(
        "res.users", string="Confirmation Recorded By", readonly=True, copy=False
    )
    target_data_confirmation = fields.Text(
        string="Customer's Target-Data Confirmation", readonly=True, copy=False
    )
    fee_reduction_ids = fields.One2many(
        "fix.data.fee.reduction", "case_id", string="Reduced Fee Decisions"
    )
    recovery_partial = fields.Boolean(
        compute="_compute_recovery_partial",
        string="Partial Recovery",
        help="Recovered, but no attempt recovered the data in full.",
    )
    d18_pending = fields.Boolean(
        compute="_compute_recovery_partial",
        string="Fee Awaiting Confirmation or Reduced Fee",
        help="A partial recovery under no-data-no-fee: the fee is decided by the "
        "customer's target-data confirmation or the lab manager's reduced fee (D18).",
    )

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {
            "target_data_confirmed_at",
            "target_data_confirmed_by_id",
            "target_data_confirmation",
        }

    # ---- M06-N2 -------------------------------------------------------------
    @api.model
    def _ou_from(self, vals):
        """The unit a new case belongs to: its intake branch's, else its
        device's branch's, else the creating user's own unit."""
        Branch = self.env["fix.branch"].sudo()
        branch = Branch.browse(vals.get("branch_id") or [])
        if not branch and vals.get("device_id"):
            device = self.env["fix.device"].sudo().browse(vals["device_id"])
            branch = device.branch_id if "branch_id" in device._fields else Branch
            if branch:
                vals["branch_id"] = branch.id
        ou = branch.operating_unit_id if branch else False
        if not ou and "default_operating_unit_id" in self.env.user._fields:
            ou = self.env.user.default_operating_unit_id
        return ou

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("operating_unit_id"):
                ou = self._ou_from(vals)
                if ou:
                    vals["operating_unit_id"] = ou.id
        return super().create(vals_list)

    @api.constrains("branch_id", "operating_unit_id")
    def _check_branch_unit(self):
        for rec in self:
            ou = rec.branch_id.sudo().operating_unit_id
            if ou and rec.operating_unit_id and ou != rec.operating_unit_id:
                raise UserError(
                    "Case %s: the intake branch %s belongs to operating unit %s, not %s."
                    % (rec.name, rec.branch_id.name, ou.name, rec.operating_unit_id.name)
                )

    # ---- M06-N1 (D18) -------------------------------------------------------
    def _data_accepted_quote(self):
        self.ensure_one()
        return self.sudo().quote_ids.filtered(lambda q: q.state == "accepted").sorted("id")[-1:]

    def _data_d18_applies(self) -> bool:
        """A recovered case under no-data-no-fee where no attempt recovered
        the data in full (the customer may not have their target data)."""
        self.ensure_one()
        if self._data_outcome() != "recovered":
            return False
        quote = self._data_accepted_quote()
        if not quote or not quote.no_data_no_fee_applies or (quote.amount or 0.0) <= 0.005:
            return False
        attempts = self.sudo().attempt_ids
        return bool(attempts.filtered(lambda a: a.outcome == "partial")) and not attempts.filtered(
            lambda a: a.outcome == "success"
        )

    def _data_fee_reduction(self):
        """The approved reduced-fee decision of this case, if any."""
        self.ensure_one()
        return self.sudo().fee_reduction_ids.filtered(lambda r: r.state == "approved")[-1:]

    def _data_d18_pending(self) -> bool:
        self.ensure_one()
        return bool(
            self._data_d18_applies()
            and not self.target_data_confirmed_at
            and not self._data_fee_reduction()
        )

    @api.depends("state", "attempt_ids.outcome", "target_data_confirmed_at")
    def _compute_recovery_partial(self):
        for rec in self:
            applies = bool(rec.id) and rec._data_d18_applies()
            rec.recovery_partial = applies
            rec.d18_pending = applies and rec._data_d18_pending()

    def _data_billable(self):
        """D18: on a partial recovery under no-data-no-fee, the recovery fee is
        the quoted fee once the customer confirmed the target data, the
        approved reduced fee otherwise, and nothing while neither is decided.
        The donor fee stays (non-refundable)."""
        quote, lines, outcome = super()._data_billable()
        if not quote or not self._data_d18_applies() or self.target_data_confirmed_at:
            return quote, lines, outcome
        fee_label = "Data recovery fee - case %s" % self.name
        kept = [(desc, amount) for desc, amount in lines if not desc.startswith(fee_label)]
        reduction = self._data_fee_reduction()
        if reduction and (reduction.reduced_fee or 0.0) > 0.005:
            kept.insert(
                0,
                (
                    "Data recovery fee (partial recovery, reduced fee %s) - case %s "
                    "(quotation %s)" % (reduction.name, self.name, quote.name),
                    round(reduction.reduced_fee, 2),
                ),
            )
        return quote, kept, outcome

    def _handover_settlement_denial(self) -> str:
        """D18: the fee of a partial recovery is decided before the data goes
        out, unless the whole charge was waived."""
        self.ensure_one()
        if self._data_d18_pending() and self.settlement_exception != "charge_waived":
            return (
                "it is a partial recovery under no-data-no-fee: the customer confirms that the "
                "target data was recovered (Confirm Target Data), or the lab manager's reduced "
                "fee is approved, before hand-over (D18)"
            )
        return super()._handover_settlement_denial()

    def action_confirm_target_data(self, confirmation=None):
        """D18: at the hand-over counter, the customer (the verified recipient)
        confirms that the target data they asked for was recovered: the
        quoted fee is then due. Recorded by the case's named staff, with what
        the customer checked."""
        text = (confirmation or "").strip()
        if len(text) < D18_CONFIRM_MIN:
            raise UserError(
                "Record what the customer checked and confirmed (at least %d characters): "
                "the target data the quotation was for." % D18_CONFIRM_MIN
            )
        for rec in self:
            if rec.state != "recovered":
                raise UserError(
                    "Case %s: the target data is confirmed at hand-over, while the case is "
                    "recovered (it is '%s')." % (rec.name, rec.state)
                )
            if not rec._data_d18_applies():
                raise UserError(
                    "Case %s is not a partial recovery under no-data-no-fee: its quoted fee "
                    "stands without a target-data confirmation." % rec.name
                )
            if rec.target_data_confirmed_at:
                raise UserError("Case %s: the target data is already confirmed." % rec.name)
            open_reductions = rec.sudo().fee_reduction_ids.filtered(
                lambda r: r.state in ("approved",) or r.approval_state == "pending"
            )
            if open_reductions:
                raise UserError(
                    "Case %s has a reduced-fee decision (%s): the fee is decided there. Recall "
                    "the request first if the customer now confirms the target data."
                    % (rec.name, ", ".join(open_reductions.mapped("name")))
                )
            if not rec.handover_recipient_id:
                raise UserError(
                    "Case %s: name the hand-over recipient (the customer or their contact) who "
                    "confirms the target data." % rec.name
                )
            rec._z4_assert_assigned("Recording the customer's target-data confirmation")
            rec._guarded().write(
                {
                    "target_data_confirmed_at": fields.Datetime.now(),
                    "target_data_confirmed_by_id": self.env.uid,
                    "target_data_confirmation": text,
                }
            )
            rec.message_post(
                body="Target data confirmed by %s at hand-over (recorded by %s): %s"
                % (rec.handover_recipient_id.display_name, self.env.user.name, text)
            )
            rec._data_publish_fee_decided("confirmed")
        return True

    def _data_publish_fee_decided(self, how):
        self.ensure_one()
        publish(
            self.env,
            FEE_DECIDED_EVENT,
            CASE,
            self.id,
            {"case": self.name, "decision": how},
        )


class FixDataFeeReduction(models.Model):
    """D18: the reduced fee of a partial recovery. The case's staff asks
    (with the reason); the M63 engine routes it to a Data Recovery Lab
    Manager, who ENTERS the reduced fee (Set Reduced Fee) and approves it
    from the inbox. The figure is the deciding manager's, never a default."""

    _name = "fix.data.fee.reduction"
    _description = "Data Recovery Reduced Fee (D18)"
    _inherit = ["mail.thread", "mail.activity.mixin", "fix.approvable.mixin"]
    _order = "id desc"

    _approval_domain = "data_fee_reduction"
    _approval_apply_method = "action_approve_reduction"
    _approval_group = GROUP_LAB_MANAGER
    _approval_routed = True

    name = fields.Char(required=True, copy=False, readonly=True, default="New")
    case_id = fields.Many2one(CASE, required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(
        "res.company", related="case_id.company_id", store=True, readonly=True, index=True
    )
    operating_unit_id = fields.Many2one(
        "operating.unit", related="case_id.operating_unit_id", store=True, readonly=True
    )
    currency_id = fields.Many2one(
        "res.currency", required=True, default=lambda self: self.env.ref("base.BDT")
    )
    quoted_fee = fields.Monetary(
        string="Quoted Recovery Fee", currency_field="currency_id", readonly=True, copy=False
    )
    reason = fields.Text(
        required=True, help="Why the recovery is partial: what was and was not recovered."
    )
    reduced_fee = fields.Monetary(
        string="Reduced Fee (set by the deciding lab manager)",
        currency_field="currency_id",
        readonly=True,
        copy=False,
    )
    reduced_fee_set_by_id = fields.Many2one(
        "res.users", string="Reduced Fee Set By", readonly=True, copy=False
    )
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
        ],
        default="draft",
        required=True,
        readonly=True,
        tracking=True,
    )
    decided_by_id = fields.Many2one("res.users", string="Decided By", readonly=True, copy=False)
    decided_at = fields.Datetime(string="Decided At", readonly=True, copy=False)

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {
            "case_id",
            "quoted_fee",
            "reduced_fee",
            "reduced_fee_set_by_id",
            "state",
            "decided_by_id",
            "decided_at",
        }

    def _fix_form_locked_fields(self) -> set:
        """The case is chosen once, on the new request (the empty recordset
        is the new form); a saved request never changes case."""
        locked = super()._fix_form_locked_fields()
        if not self:
            locked = locked - {"case_id"}
        return locked

    def _approval_pinned_fields(self) -> set:
        return super()._approval_pinned_fields() | {"case_id"}

    def _approval_excluded(self):
        """The case's own staff never decide its fee (as for a waiver)."""
        excluded = super()._approval_excluded()
        return (excluded | self.sudo().case_id._z4_staff()).sudo()

    @api.model_create_multi
    def create(self, vals_list):
        _require_role(
            self.env, GROUP_OPERATOR, "Data Recovery Operator", "Asking for a reduced fee"
        )
        Case = self.env[CASE].sudo()
        for vals in vals_list:
            case = Case.browse(vals.get("case_id") or [])
            if not case:
                raise UserError("A reduced fee is asked for on a data recovery case.")
            if case.state != "recovered" or not case._data_d18_applies():
                raise UserError(
                    "Case %s: a reduced fee is decided only for a recovered case where no "
                    "attempt recovered the data in full, under no-data-no-fee (D18)." % case.name
                )
            if case.target_data_confirmed_at:
                raise UserError(
                    "Case %s: the customer confirmed the target data; the quoted fee is due."
                    % case.name
                )
            # one decision per case: an open (draft / pending) or approved one
            live = case.fee_reduction_ids.filtered(lambda r: r.state in ("draft", "approved"))
            if live:
                raise UserError(
                    "Case %s already has a reduced-fee decision (%s)."
                    % (case.name, ", ".join(live.mapped("name")))
                )
            if len((vals.get("reason") or "").strip()) < D18_REASON_MIN:
                raise UserError(
                    "Give the reason (at least %d characters): what was and was not recovered."
                    % D18_REASON_MIN
                )
            if not self.env.su:
                case.with_env(self.env)._z4_assert_assigned("Asking for a reduced fee")
            vals["quoted_fee"] = round(case._data_accepted_quote().amount or 0.0, 2)
            vals["name"] = "D18/%s" % case.name
        records = super(FixDataFeeReduction, self._guarded()).create(vals_list)
        # the guard token must not leave create on the returned records
        return records.with_env(self.env)

    def write(self, vals):
        if not self._fix_guard_open() and any(r.state != "draft" for r in self):
            raise UserError("A decided reduced fee is a closed record.")
        return super().write(vals)

    def unlink(self):
        if any(r.state != "draft" or r.approval_state == "pending" for r in self):
            raise UserError("A reduced-fee decision is evidence and is not deleted.")
        return super().unlink()

    def _approval_needed(self) -> bool:
        return self.state == "draft"

    def action_set_reduced_fee(self, amount=None):
        """The deciding lab manager enters the reduced fee while the request
        waits in their inbox; their approval then covers that figure."""
        _require_role(
            self.env, GROUP_LAB_MANAGER, "Data Recovery Lab Manager", "Setting a reduced fee"
        )
        try:
            fee = round(float(amount), 2)
        except (TypeError, ValueError):
            raise UserError("Give the reduced fee in BDT.") from None
        for rec in self:
            if rec.state != "draft" or rec.approval_state != "pending":
                raise UserError(
                    "%s: the reduced fee is set while the request awaits the lab manager's "
                    "decision (Request Approval first)." % rec.name
                )
            if fee <= 0.005:
                raise UserError(
                    "A reduced fee of BDT 0 is a waiver: the lab manager waives the charge on the "
                    "case (Waive Charge) instead."
                )
            if fee >= (rec.quoted_fee or 0.0) - 0.005:
                raise UserError(
                    "%s: a reduced fee is below the quoted BDT %.2f." % (rec.name, rec.quoted_fee)
                )
            blocked = (
                rec.create_uid
                | rec.sudo().approval_request_id.requested_by_id
                | rec.sudo().case_id._z4_staff()
            )
            if not self.env.su and self.env.user in blocked:
                raise UserError(
                    "Segregation of duties: %s asked for, or works, case %s; another lab "
                    "manager sets and decides its fee." % (self.env.user.name, rec.case_id.name)
                )
            rec._guarded().write({"reduced_fee": fee, "reduced_fee_set_by_id": self.env.uid})
            rec.message_post(
                body="Reduced fee set to BDT %.2f by %s (quoted BDT %.2f)."
                % (fee, self.env.user.name, rec.quoted_fee)
            )
        return True

    def action_approve_reduction(self):
        """The M63 apply method: runs only from a lab manager's inbox task,
        and only for the figure that same manager entered."""
        self._approval_assert_routed()
        for rec in self:
            if rec.state != "draft":
                raise UserError("%s is already decided." % rec.name)
            authority = rec._approval_authority_user()
            if not self.env.su and not authority.has_group(GROUP_LAB_MANAGER):
                raise AccessError(
                    "Deciding a reduced fee needs the Data Recovery Lab Manager role, which %s "
                    "does not hold." % authority.name
                )
            acting = rec._approval_acting_users()
            if not self.env.su and not (acting & rec.reduced_fee_set_by_id):
                raise UserError(
                    "%s: the deciding lab manager enters the reduced fee (Set Reduced Fee) "
                    "before approving it; the figure on the request is not yours." % rec.name
                )
            raisers = rec.create_uid | rec.approval_request_id.requested_by_id
            if not self.env.su and acting & (raisers | rec.sudo().case_id._z4_staff()):
                raise UserError(
                    "Segregation of duties: the reduced fee of case %s is decided by a lab "
                    "manager who neither asked for it nor works the case." % rec.case_id.name
                )
            fee = rec.reduced_fee or 0.0
            if fee <= 0.005 or fee >= (rec.quoted_fee or 0.0) - 0.005:
                raise UserError(
                    "%s: the reduced fee must be above BDT 0 and below the quoted BDT %.2f."
                    % (rec.name, rec.quoted_fee)
                )
            if rec.case_id.sudo().target_data_confirmed_at:
                raise UserError(
                    "Case %s: the customer confirmed the target data; the quoted fee is due."
                    % rec.case_id.name
                )
            rec._guarded().write(
                {
                    "state": "approved",
                    "decided_by_id": self.env.uid,
                    "decided_at": fields.Datetime.now(),
                }
            )
            case = rec.case_id.sudo()
            case.message_post(
                body="Reduced fee BDT %.2f approved by %s (%s, quoted BDT %.2f): %s"
                % (fee, self.env.user.name, rec.name, rec.quoted_fee, rec.reason)
            )
            case._data_publish_fee_decided("reduced")
        return True

    def _approval_on_rejected(self, comment):
        self.sudo()._guarded().write(
            {
                "state": "rejected",
                "decided_by_id": self.env.uid,
                "decided_at": fields.Datetime.now(),
            }
        )
        return None


class IrAttachmentWipeEvidence(models.Model):
    """M06-N3: the wipe log of a VERIFIED certificate is evidence: its bytes,
    name and owner are frozen (the certificate link already was)."""

    _inherit = "ir.attachment"

    _M06_FROZEN = frozenset(
        {
            "raw",
            "datas",
            "db_datas",
            "store_fname",
            "checksum",
            "file_size",
            "name",
            "res_model",
            "res_id",
            "type",
            "url",
            "mimetype",
        }
    )

    def _m06_verified_evidence(self):
        if not self.ids or "fix.data.wipe.certificate" not in self.env:
            return self.browse()
        certs = (
            self.env["fix.data.wipe.certificate"]
            .sudo()
            .search(
                [
                    ("wipe_log_attachment_id", "in", self.ids),
                    ("sanitization_status", "=", "verified"),
                ]
            )
        )
        return certs.mapped("wipe_log_attachment_id")

    def write(self, vals):
        if not self.env.su and self._M06_FROZEN & set(vals):
            frozen = self._m06_verified_evidence()
            if frozen:
                raise UserError(
                    "%s is the wipe log of a verified wipe certificate: the evidence is frozen "
                    "and cannot be changed." % ", ".join(frozen.mapped("name"))
                )
        return super().write(vals)

    def unlink(self):
        if not self.env.su:
            frozen = self._m06_verified_evidence()
            if frozen:
                raise UserError(
                    "%s is the wipe log of a verified wipe certificate and is not deleted."
                    % ", ".join(frozen.mapped("name"))
                )
        return super().unlink()
