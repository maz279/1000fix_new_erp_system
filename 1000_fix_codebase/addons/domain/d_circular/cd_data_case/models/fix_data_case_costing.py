# A02 lead gaps (1 Dec 2026): M06-N7 - FR-DTS-026 and FR-DTS-030.
#
# FR-DTS-026 (P3) "Track use of specialist recovery equipment and consumables
# against the case"; M06 spec 10.2 names the M45 register as the identity of
# that equipment and the attempt (fix.recovery.attempt.equipment_ids) as where
# it is used. FR-DTS-030 (P2) "Track labour, consumables, equipment time and
# partner cost per case"; the spec's Case profitability report is "revenue
# against labour, consumables, equipment and partner cost". Neither existed:
# a case had a typed donor cost and nothing else.
#
#   fix.data.case.tool.use   an M45 instrument used on the case (optionally on
#                            one attempt), with the hours it ran. It passes
#                            M45's fitness gate (calibrated, in service, held
#                            by the user) and writes M45's own usage row, so
#                            a calibration found bad later reaches the case
#                            through M45's impact assessment. Its hourly rate
#                            is stamped when recorded.
#   fix.data.case.cost.line  a consumable, a partner-laboratory charge or
#                            another direct cost, with its source document.
#                            Recorded by the case's staff; once recorded only
#                            a Lab Manager corrects it.
#   case roll-up             labour (hours of the finished attempts x the
#                            labour rate), equipment time, donor media (the
#                            case's donor procurement cost), consumables,
#                            partner and other cost; the billed fee (the
#                            case's billable lines, before VAT) and the
#                            margin. Lab managers read it.
#
# Fail-closed (OWNER): the labour and equipment rates have no default
# (cd_data_case.labour_rate_per_hour, cd_data_case.equipment_rate_per_hour).
# Hours with no rate are never costed at zero: the roll-up says the costing is
# incomplete, names the missing parameter and shows no margin.
import json

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .fix_data_case import GROUP_LAB_MANAGER

LABOUR_RATE_PARAM = "cd_data_case.labour_rate_per_hour"
EQUIPMENT_RATE_PARAM = "cd_data_case.equipment_rate_per_hour"
# the spec's Case profitability readers (Technical Services Head = Lab Manager);
# Finance (R26) reads it once cd_data_case depends on account (it does not)
COST_READERS = "cd_data_case.group_data_lab_manager"
TOOL_CASE_STATES = ("recovering", "recovered")


def _rate_from(raw, key=None):
    """A BDT/hour rate from a parameter: a plain number, or a JSON object
    {"<equipment code>": rate, "default": rate}. None when not set."""
    if raw in (None, False, ""):
        return None
    text = str(raw).strip()
    try:
        if text.startswith("{"):
            table = json.loads(text)
            value = table.get(key) if key and key in table else table.get("default")
        else:
            value = text
        value = float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None
    return value if value is not None and value >= 0 else None


def _param(env, key):
    return env["ir.config_parameter"].sudo().get_param(key)


class FixDataCaseToolUse(models.Model):
    """FR-DTS-026: an M45 instrument used on a recovery case."""

    _name = "fix.data.case.tool.use"
    _description = "Recovery Equipment Used on a Case"
    _inherit = ["fix.guarded.mixin"]
    _order = "case_id, used_on desc, id desc"

    case_id = fields.Many2one(
        "fix.data.recovery.case",
        string="Recovery Case",
        required=True,
        ondelete="cascade",
        index=True,
    )
    attempt_id = fields.Many2one(
        "fix.data.recovery.attempt",
        string="Recovery Attempt",
        ondelete="set null",
        domain="[('case_id', '=', case_id)]",
    )
    company_id = fields.Many2one(
        "res.company", related="case_id.company_id", store=True, readonly=True, index=True
    )
    operating_unit_id = fields.Many2one(
        "operating.unit", related="case_id.operating_unit_id", store=True, readonly=True
    )
    equipment_id = fields.Many2one(
        "fix.equipment",
        string="Equipment (M45)",
        required=True,
        ondelete="restrict",
        index=True,
        help="The specialist recovery equipment from the M45 register (imager, PC-3000, "
        "head-swap tools, cleanroom bench...). It must be fit for use.",
    )
    used_on = fields.Date(
        string="Used On", required=True, default=lambda self: fields.Date.context_today(self)
    )
    hours = fields.Float(string="Equipment Hours", required=True, default=1.0)
    notes = fields.Char()
    currency_id = fields.Many2one(
        "res.currency", required=True, default=lambda self: self.env.ref("base.BDT")
    )
    rate_per_hour = fields.Monetary(
        string="Rate per Hour (stamped)",
        currency_field="currency_id",
        readonly=True,
        help="The equipment rate in force when the use was recorded "
        "(cd_data_case.equipment_rate_per_hour); empty when none was set.",
    )
    cost = fields.Monetary(
        string="Equipment Cost",
        currency_field="currency_id",
        compute="_compute_cost",
        help="Hours x the stamped rate, else the rate in force now; empty while no rate "
        "is set (the case costing is then incomplete).",
    )
    rate_missing = fields.Boolean(compute="_compute_cost")
    usage_id = fields.Many2one(
        "fix.equipment.usage", string="M45 Usage Record", readonly=True, ondelete="set null"
    )
    recorded_by_id = fields.Many2one("res.users", string="Recorded By", readonly=True)

    _hours_positive = models.Constraint("CHECK (hours > 0)", "Equipment hours must be positive")

    def _fix_guarded_fields(self) -> set:
        guarded = super()._fix_guarded_fields() | {"rate_per_hour", "usage_id", "recorded_by_id"}
        if self:
            # what was used, on which case and for how long is cost evidence
            guarded |= {"case_id", "equipment_id", "used_on", "hours"}
        return guarded

    @api.depends("hours", "rate_per_hour", "equipment_id")
    def _compute_cost(self):
        for rec in self:
            rate = rec.rate_per_hour or rec._current_rate()
            rec.rate_missing = rate is None
            rec.cost = round((rec.hours or 0.0) * rate, 2) if rate is not None else 0.0

    def _current_rate(self):
        self.ensure_one()
        return _rate_from(
            _param(self.env, EQUIPMENT_RATE_PARAM), self.equipment_id.sudo().code or None
        )

    @api.model_create_multi
    def create(self, vals_list):
        Case = self.env["fix.data.recovery.case"]
        Equipment = self.env["fix.equipment"].sudo()
        for vals in vals_list:
            case = Case.browse(vals.get("case_id") or 0).exists()
            if not case:
                raise UserError("Name the recovery case the equipment was used on.")
            if case.sudo().state not in TOOL_CASE_STATES:
                raise UserError(
                    "Equipment use is recorded while case %s is in recovery (it is '%s')."
                    % (case.sudo().name, case.sudo().state)
                )
            case._z4_assert_assigned("Recording equipment used on a case")
            equipment = Equipment.browse(vals.get("equipment_id") or 0).exists()
            if not equipment:
                raise UserError("Name the M45 equipment that was used.")
            # M45 BRU-EAM-02: only a fit instrument is put to work
            problem = equipment._m45_fitness_problem(holder=self.env.user.sudo().employee_ids)
            if problem:
                raise UserError(problem)
            attempt = (
                self.env["fix.data.recovery.attempt"].sudo().browse(vals.get("attempt_id") or 0)
            )
            if attempt and attempt.case_id != case:
                raise UserError(
                    "Attempt %s is not an attempt of case %s." % (attempt.id, case.name)
                )
        records = super().create(vals_list)
        for rec in records:
            su = rec.sudo()
            usage = (
                self.env["fix.equipment.usage"]
                .sudo()
                .create(
                    {
                        "equipment_id": su.equipment_id.id,
                        "job_ref": su.case_id.name,
                        "used_on": su.used_on,
                        "uses": 1,
                        "qc_result": "na",
                        "notes": "Data recovery case %s (%.2f h)" % (su.case_id.name, su.hours),
                    }
                )
            )
            usage._guarded().write(
                {"source_model": "fix.data.recovery.case", "source_res_id": su.case_id.id}
            )
            rate = rec._current_rate()
            su._guarded().write(
                {
                    "rate_per_hour": rate or 0.0,
                    "usage_id": usage.id,
                    "recorded_by_id": self.env.uid,
                }
            )
        return records


class FixDataCaseCostLine(models.Model):
    """FR-DTS-030: a direct cost of a case other than labour and equipment."""

    _name = "fix.data.case.cost.line"
    _description = "Recovery Case Cost Line"
    _inherit = ["fix.guarded.mixin"]
    _order = "case_id, id"

    case_id = fields.Many2one(
        "fix.data.recovery.case",
        string="Recovery Case",
        required=True,
        ondelete="cascade",
        index=True,
    )
    company_id = fields.Many2one(
        "res.company", related="case_id.company_id", store=True, readonly=True, index=True
    )
    operating_unit_id = fields.Many2one(
        "operating.unit", related="case_id.operating_unit_id", store=True, readonly=True
    )
    cost_type = fields.Selection(
        [
            ("consumable", "Consumable"),
            ("partner", "Partner Laboratory Charge"),
            ("other", "Other Direct Cost"),
        ],
        string="Cost Type",
        required=True,
        default="consumable",
        help="Donor media is the case's Donor Media Procurement Cost; labour and equipment "
        "time are costed from the attempts and the equipment used.",
    )
    description = fields.Char(required=True)
    reference = fields.Char(
        string="Source Document",
        required=True,
        help="The bill, requisition or partner invoice the amount comes from.",
    )
    currency_id = fields.Many2one(
        "res.currency", required=True, default=lambda self: self.env.ref("base.BDT")
    )
    amount = fields.Monetary(currency_field="currency_id", required=True)
    recorded_by_id = fields.Many2one(
        "res.users", string="Recorded By", readonly=True, default=lambda self: self.env.user
    )

    _amount_positive = models.Constraint("CHECK (amount > 0)", "A cost is a positive amount")

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {"recorded_by_id"}

    @api.model_create_multi
    def create(self, vals_list):
        Case = self.env["fix.data.recovery.case"]
        for vals in vals_list:
            case = Case.browse(vals.get("case_id") or 0).exists()
            if not case:
                raise UserError("Name the recovery case the cost belongs to.")
            if case.sudo().state in ("new",):
                raise UserError("Case %s is not yet in the lab's custody." % case.sudo().name)
            case._z4_assert_assigned("Recording a cost on a case")
            vals["recorded_by_id"] = self.env.uid
        return super().create(vals_list)

    def write(self, vals):
        if (
            {"case_id", "cost_type", "amount", "reference"} & set(vals)
            and not self.env.su
            and not self.env.user.has_group(GROUP_LAB_MANAGER)
        ):
            raise AccessError(
                "A recorded case cost is evidence: only a Data Recovery Lab Manager corrects it."
            )
        return super().write(vals)


class FixDataRecoveryCaseCosting(models.Model):
    _inherit = "fix.data.recovery.case"

    tool_use_ids = fields.One2many("fix.data.case.tool.use", "case_id", string="Equipment Used")
    cost_line_ids = fields.One2many("fix.data.case.cost.line", "case_id", string="Direct Costs")

    cost_labour_hours = fields.Float(
        string="Labour Hours", compute="_compute_case_costing", groups=COST_READERS
    )
    cost_labour = fields.Monetary(
        string="Labour Cost",
        currency_field="cost_currency_id",
        compute="_compute_case_costing",
        groups=COST_READERS,
    )
    cost_equipment_hours = fields.Float(
        string="Equipment Hours", compute="_compute_case_costing", groups=COST_READERS
    )
    cost_equipment = fields.Monetary(
        string="Equipment Cost",
        currency_field="cost_currency_id",
        compute="_compute_case_costing",
        groups=COST_READERS,
    )
    cost_donor = fields.Monetary(
        string="Donor Media Cost",
        currency_field="cost_currency_id",
        compute="_compute_case_costing",
        groups=COST_READERS,
    )
    cost_consumables = fields.Monetary(
        string="Consumables",
        currency_field="cost_currency_id",
        compute="_compute_case_costing",
        groups=COST_READERS,
    )
    cost_partner = fields.Monetary(
        string="Partner Laboratory",
        currency_field="cost_currency_id",
        compute="_compute_case_costing",
        groups=COST_READERS,
    )
    cost_other = fields.Monetary(
        string="Other Direct Cost",
        currency_field="cost_currency_id",
        compute="_compute_case_costing",
        groups=COST_READERS,
    )
    cost_total = fields.Monetary(
        string="Total Case Cost",
        currency_field="cost_currency_id",
        compute="_compute_case_costing",
        groups=COST_READERS,
    )
    cost_billed_fee = fields.Monetary(
        string="Billed Fee (before VAT)",
        currency_field="cost_currency_id",
        compute="_compute_case_costing",
        groups=COST_READERS,
        help="The case's billable lines for its accepted quotation and outcome (recovery fee "
        "and donor fee, D18 applied), before VAT.",
    )
    cost_margin = fields.Monetary(
        string="Margin",
        currency_field="cost_currency_id",
        compute="_compute_case_costing",
        groups=COST_READERS,
    )
    cost_margin_pct = fields.Float(
        string="Margin (%)", compute="_compute_case_costing", groups=COST_READERS
    )
    cost_complete = fields.Boolean(
        string="Costing Complete", compute="_compute_case_costing", groups=COST_READERS
    )
    cost_note = fields.Text(
        string="Costing Note", compute="_compute_case_costing", groups=COST_READERS
    )
    cost_currency_id = fields.Many2one(
        "res.currency", compute="_compute_cost_currency", string="Cost Currency"
    )

    def _compute_cost_currency(self):
        bdt = self.env.ref("base.BDT")
        for rec in self:
            rec.cost_currency_id = bdt

    @api.depends_context("uid")
    def _compute_case_costing(self):
        labour_rate = _rate_from(_param(self.env, LABOUR_RATE_PARAM))
        for rec in self:
            rec.update(rec.sudo()._data_case_costing(labour_rate))

    def _data_case_costing(self, labour_rate):
        """The FR-DTS-030 roll-up of one case (values for the cost fields)."""
        self.ensure_one()
        notes = []
        attempts = self.attempt_ids.filtered("finished_at")
        hours = round(
            sum(
                max((a.finished_at - a.started_at).total_seconds(), 0.0) / 3600.0
                for a in attempts
                if a.started_at
            ),
            2,
        )
        open_attempts = self.attempt_ids.filtered(lambda a: not a.finished_at)
        if open_attempts:
            notes.append("%d attempt(s) still in progress are not costed yet." % len(open_attempts))
        complete = True
        if hours and labour_rate is None:
            complete = False
            notes.append(
                "%.2f labour hour(s) have no rate: OWNER - set system parameter %s (BDT per hour)."
                % (hours, LABOUR_RATE_PARAM)
            )
        labour = round(hours * (labour_rate or 0.0), 2)
        uses = self.tool_use_ids
        missing = uses.filtered("rate_missing")
        if missing:
            complete = False
            notes.append(
                "Equipment %s has no rate: OWNER - set system parameter %s (BDT per hour, or "
                'JSON {"<equipment code>": rate, "default": rate}).'
                % (
                    ", ".join(sorted(set(missing.mapped("equipment_id.code")))),
                    EQUIPMENT_RATE_PARAM,
                )
            )
        equipment = round(sum(uses.mapped("cost")), 2)
        lines = self.cost_line_ids

        def of(kind):
            return round(sum(lines.filtered(lambda ln: ln.cost_type == kind).mapped("amount")), 2)

        donor = round(self.donor_cost_bdt or 0.0, 2)
        consumables, partner, other = of("consumable"), of("partner"), of("other")
        total = round(labour + equipment + donor + consumables + partner + other, 2)
        _quote, fee_lines, outcome = self._data_billable()
        fee = round(sum(amount for _desc, amount in fee_lines), 2)
        if not outcome:
            notes.append("No outcome yet: the billed fee is known once the case is decided.")
        margin = round(fee - total, 2) if complete else 0.0
        return {
            "cost_labour_hours": hours,
            "cost_labour": labour,
            "cost_equipment_hours": round(sum(uses.mapped("hours")), 2),
            "cost_equipment": equipment,
            "cost_donor": donor,
            "cost_consumables": consumables,
            "cost_partner": partner,
            "cost_other": other,
            "cost_total": total,
            "cost_billed_fee": fee,
            "cost_margin": margin,
            "cost_margin_pct": round(margin / fee * 100.0, 2) if complete and fee else 0.0,
            "cost_complete": complete,
            "cost_note": "\n".join(notes) or False,
        }

    @api.constrains("donor_cost_bdt")
    def _check_donor_cost(self):
        for rec in self:
            if (rec.donor_cost_bdt or 0.0) < 0:
                raise ValidationError("The donor media cost cannot be negative.")
