# fix_qms_qc_chain — A10 deep audit (2026-11-22): the Quality Gates register
# was decorative. Two blocking gates (QG-01 "Job creation", QG-02 "Before
# customer handover") configured on live governed nothing: no M01 flow read
# fix.qms.gate, and the M23 checklist templates (applicability rules, per-item
# acceptance criteria, evidence requirements, reportable items) never reached
# the bench — fix.qc.checklist had no template link at all (A1-F01/F02, A5-F06).
#
# This file closes the chain, all inside cd_qms_process (which already depends
# on cd_service_order — no new dependency, no M01 file touched):
#
#   * fix.qms.gate gains a CHECKPOINT (where it bites) and is enforced through
#     fix.service.order._check_qc_gate — the same choke point M01's own hard
#     gate uses, so every path to Ready shares it.
#   * fix.qc.checklist links its fix.qms.checklist template and materialises
#     the template's items (criteria, evidence, reportable) for the inspector.
#   * a failed completion raises its NCR through action_fail_with_ncr (the
#     dead takeover method): a MAJOR, checklist-linked non-conformance. The
#     relay consumer's minor NCR dedupes against it (it notes the open
#     source='qc' NCR instead of raising a second one).
from odoo import api, fields, models
from odoo.exceptions import UserError

GATE_QC = "qc_pass"
GATE_JOB = "job_creation"


def _template_problem(template) -> str:
    """ERP readiness D2: why a gate's template cannot run as published, or ''.

    Live data had both gate templates published with ZERO items: the bench
    form had nothing to tick and the gate could never be passed. An empty
    template is a readiness gap (the items are business data the Quality
    Manager writes), never a form that cannot be completed."""
    template = template.sudo()
    if template.state != "published":
        return (
            "Checklist template '%s' is %s, not published: no inspection runs it, so its "
            "gate cannot be passed until the Quality Manager publishes it."
            % (template.name, template.state)
        )
    if not template.item_ids:
        return (
            "Checklist template '%s' has no items: inspections record the four inspection "
            "stages instead until the Quality Manager adds and publishes its items." % template.name
        )
    return ""


class FixQmsGateCheckpoint(models.Model):
    """Where a gate bites. The legacy free-text ``stage`` stays for display;
    the checkpoint is the enforceable contract."""

    _inherit = "fix.qms.gate"

    checkpoint = fields.Selection(
        [
            (GATE_QC, "QC pass — the order may not be Ready/Delivered past it"),
            (GATE_JOB, "Job creation — the intake checklist must exist"),
        ],
        required=True,
        default=GATE_QC,
        help="A10 deep audit 2026-11-22: a gate names WHERE it blocks. "
        "qc_pass is enforced by fix.service.order._check_qc_gate; "
        "job_creation seeds the order's checklist from the mandatory template.",
    )
    readiness_warning = fields.Char(
        string="Readiness",
        compute="_compute_readiness_warning",
        help="ERP readiness D2: what keeps this gate's mandatory checklist from "
        "being completed as published (empty or unpublished template), or empty.",
    )

    @api.depends(
        "state",
        "mandatory_checklist_id",
        "mandatory_checklist_id.state",
        "mandatory_checklist_id.item_ids",
    )
    def _compute_readiness_warning(self):
        for gate in self:
            template = gate.sudo().mandatory_checklist_id
            problem = _template_problem(template) if template and gate.state == "active" else ""
            gate.readiness_warning = ("%s: %s" % (gate.code, problem)) if problem else False

    @api.model
    def m23_readiness_report(self) -> list:
        """Every active gate's readiness gap, one line each (empty = ready)."""
        gates = self.sudo().search([("state", "=", "active")])
        return [gate.readiness_warning for gate in gates if gate.readiness_warning]


class FixQcItemM23(models.Model):
    """The bench item carries its template's criteria and evidence demands."""

    _inherit = "fix.qc.item"

    template_item_id = fields.Many2one("fix.qms.checklist.item", ondelete="set null", index=True)
    name_bn = fields.Char(string="Item (Bengali)")
    acceptance_criteria = fields.Char(
        help="The pass condition this item is judged against (from the template)."
    )
    evidence_required = fields.Selection(
        [
            ("none", "None"),
            ("photo", "Photograph"),
            ("measurement", "Measurement"),
            ("reading", "Reading"),
            ("signature", "Signature"),
        ],
        default="none",
        help="What the inspector must capture for this item to count as evidence.",
    )
    reportable = fields.Boolean(
        string="Failure Raises NCR",
        help="A failed item with this flag raises a non-conformance on completion.",
    )

    def unlink(self):
        # ERP readiness D2: an item copied from the gate's template is what the
        # gate demands; deleting it from the bench form would pass a shorter
        # inspection than the one published.
        if not self.env.su and self.filtered("template_item_id"):
            raise UserError(
                "Items copied from the checklist template are part of the inspection the "
                "quality gate demands: record them as passed or failed, do not remove them."
            )
        return super().unlink()


class FixQcChecklistM23Chain(models.Model):
    """The execution checklist consumes its M23 template."""

    _inherit = "fix.qc.checklist"

    template_id = fields.Many2one(
        "fix.qms.checklist",
        string="Checklist Template (M23)",
        readonly=True,
        ondelete="set null",
        index=True,
        help="The published M23 template this inspection runs: its items, "
        "criteria and evidence demands were materialised for the bench.",
    )
    # ERP readiness D2: the checkpoint this inspection answers. The release
    # inspection (QC Pending -> Ready) is the default; a job-creation
    # inspection is created with checkpoint='job_creation'.
    checkpoint = fields.Selection(
        [(GATE_QC, "QC pass (release inspection)"), (GATE_JOB, "Job creation (intake)")],
        default=GATE_QC,
        required=True,
        readonly=True,
        help="Which quality gate this inspection answers: it runs that gate's mandatory template.",
    )
    template_warning = fields.Char(
        string="Template Readiness",
        compute="_compute_template_warning",
        help="Why this inspection's M23 template cannot be completed as published "
        "(a readiness gap the Quality Manager closes), or empty.",
    )

    @api.depends("template_id", "template_id.item_ids", "template_id.state")
    def _compute_template_warning(self):
        for rec in self:
            template = rec.sudo().template_id
            rec.template_warning = _template_problem(template) if template else False

    # ------------------------------------------------------------------
    # template resolution (A1-F02): the applicability rules finally route
    # ------------------------------------------------------------------
    def _m23_candidate_templates(self):
        return self.env["fix.qms.checklist"].sudo().search([("state", "=", "published")])

    def _m23_template_matches(self, template, order) -> bool:
        sudo_order = order.sudo()
        if template.applies_device_category:
            category = sudo_order.category_id.name if "category_id" in sudo_order._fields else ""
            device_cat = (
                sudo_order.device_id.category_id.name
                if "device_id" in sudo_order._fields and sudo_order.device_id
                else ""
            )
            if template.applies_device_category not in (category or "", device_cat or ""):
                return False
        if template.applies_brand:
            brand = (
                sudo_order.device_id.brand_id.name
                if "device_id" in sudo_order._fields and sudo_order.device_id
                else (sudo_order.brand or "")
            )
            if template.applies_brand != (brand or ""):
                return False
        if template.applies_repair_level and template.applies_repair_level != "any":
            level = sudo_order.repair_level if "repair_level" in sudo_order._fields else ""
            if template.applies_repair_level != (level or ""):
                return False
        if template.applies_value_min or template.applies_value_max:
            value = order._fix_amount_due()
            if template.applies_value_min and value < template.applies_value_min:
                return False
            if template.applies_value_max and value > template.applies_value_max:
                return False
        if template.applies_delivery_mode and template.applies_delivery_mode != "any":
            mode = sudo_order.delivery_mode if "delivery_mode" in sudo_order._fields else ""
            if template.applies_delivery_mode != (mode or ""):
                return False
        if template.applies_customer_type and template.applies_customer_type != "any":
            is_corp = (
                bool(sudo_order.partner_id and sudo_order.partner_id.is_company)
                if "partner_id" in sudo_order._fields
                else False
            )
            kind = "corporate" if is_corp else "retail"
            if template.applies_customer_type != kind:
                return False
        if template.applies_branch_ids:
            branch = (
                sudo_order.branch_id
                if "branch_id" in sudo_order._fields
                else (
                    sudo_order.operating_unit_id
                    if "operating_unit_id" in sudo_order._fields
                    else None
                )
            )
            if branch and branch not in template.applies_branch_ids:
                return False
        return True

    def _m23_gate_templates(self, checkpoint):
        """The published mandatory templates of the active gates at
        ``checkpoint``, blocking gates first (ERP readiness D2, 30 Nov 2026).

        _check_qc_gate demands a gate's mandatory checklist whatever the
        order, so the inspection that answers the gate runs that template
        whatever the order too: picking it only when the applicability rules
        matched left an order the gate blocked with no way to satisfy it."""
        gates = (
            self.env["fix.qms.gate"]
            .sudo()
            .search([("state", "=", "active"), ("checkpoint", "=", checkpoint)])
        )
        ordered = gates.filtered("blocking") | gates.filtered(lambda g: not g.blocking)
        return ordered.mapped("mandatory_checklist_id").filtered(lambda t: t.state == "published")

    def _m23_resolve_template(self, order, checkpoint=GATE_QC):
        """The template this inspection runs: the mandatory checklist of an
        active gate AT THIS INSPECTION'S CHECKPOINT first (the register's
        explicit word), else the best applicability match (most rules
        matched wins).

        ERP readiness D2 (30 Nov 2026): the gates of BOTH checkpoints were
        read, so a QC inspection ran QG-01's job-creation template and QG-02
        (qc_pass) then refused Ready for want of its own template: no order
        reached Ready through the screens while QG-02 was active."""
        gate_templates = self._m23_gate_templates(checkpoint)
        if gate_templates:
            return gate_templates[:1]
        best, best_score = None, -1
        for template in self._m23_candidate_templates():
            if not self._m23_template_matches(template, order):
                continue
            score = (
                sum(
                    1
                    for f in (
                        "applies_device_category",
                        "applies_brand",
                    )
                    if template[f]
                )
                + (
                    1
                    if template.applies_repair_level and template.applies_repair_level != "any"
                    else 0
                )
                + (
                    1
                    if template.applies_delivery_mode and template.applies_delivery_mode != "any"
                    else 0
                )
                + (
                    1
                    if template.applies_customer_type and template.applies_customer_type != "any"
                    else 0
                )
                + (1 if template.applies_branch_ids else 0)
                + (1 if (template.applies_value_min or template.applies_value_max) else 0)
            )
            if score > best_score:
                best, best_score = template, score
        return best

    def _m23_materialise_items(self):
        Item = self.env["fix.qc.item"].sudo()
        for rec in self:
            template = rec.template_id
            if not template or rec.item_ids:
                continue
            for pos, template_item in enumerate(template.item_ids.sorted("sequence"), start=1):
                Item.create(
                    {
                        "checklist_id": rec.id,
                        "name": template_item.name,
                        "name_bn": template_item.name_bn,
                        "sequence": pos * 10,
                        "template_item_id": template_item.id,
                        "acceptance_criteria": template_item.acceptance_criteria,
                        "evidence_required": template_item.evidence_required,
                        "reportable": template_item.reportable,
                    }
                )

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        # An inspection at a checkpoint whose active gate names a mandatory
        # template ALWAYS runs that template, ticked stages or not: the gate
        # demands exactly that template, and the workspace QC form (which
        # ticks the stages) could otherwise never satisfy it (ERP readiness
        # D2). Its items are copied in for the inspector to record.
        # Without such a gate, a checklist born with NEITHER items NOR ticked
        # stages runs the best applicability match (A1-F02); a stage-based
        # checklist keeps its stages as its items.
        stage_fields = (
            "visual_inspection_passed",
            "functional_test_passed",
            "safety_electrical_passed",
            "cleaning_sanitization_passed",
        )
        for rec in recs.filtered(lambda r: not r.item_ids and not r.template_id):
            gate_template = rec._m23_gate_templates(rec.checkpoint)[:1]
            if gate_template:
                template = gate_template
            elif not any(rec[name] for name in stage_fields):
                template = rec._m23_resolve_template(rec.order_id, rec.checkpoint)
            else:
                continue
            if template:
                rec._guarded().write({"template_id": template.id})
                rec._m23_materialise_items()
        return recs

    def action_complete(self):
        stage_fields = (
            "visual_inspection_passed",
            "functional_test_passed",
            "safety_electrical_passed",
            "cleaning_sanitization_passed",
        )
        for rec in self:
            # ERP readiness D2: an empty template is a readiness gap, named as
            # such, and the four stages stand in for its items meanwhile.
            if rec.template_id and not rec.item_ids and not any(rec[name] for name in stage_fields):
                raise UserError(
                    "%s Tick the inspection stages you checked, then complete the "
                    "inspection." % _template_problem(rec.template_id)
                )
        result = super().action_complete()
        # A1-F05: the failed inspection raises its NCR through the takeover
        # method — MAJOR, checklist-linked (the relay's order-level minor NCR
        # dedupes against it: it notes the open source='qc' NCR instead).
        for rec in self:
            if rec.state == "failed" and not rec.ncr_id:
                rec.action_fail_with_ncr()
        return result


class FixServiceOrderQmsGates(models.Model):
    """A1-F01: the gate register is enforced at M01's own Ready choke point.
    super() keeps the hardcoded baseline (a PASSED checklist with items); the
    register adds WHICH checklist (the gate's mandatory template) and the
    independence rule above the gate's threshold."""

    _inherit = "fix.service.order"

    def _check_qc_gate(self) -> None:
        super()._check_qc_gate()
        gates = (
            self.env["fix.qms.gate"]
            .sudo()
            .search(
                [("state", "=", "active"), ("checkpoint", "=", GATE_QC), ("blocking", "=", True)]
            )
        )
        if not gates:
            return
        newest = self._fix_release_checklist()
        for gate in gates:
            if gate.mandatory_checklist_id:
                passed = (
                    self.env["fix.qc.checklist"]
                    .sudo()
                    .search_count(
                        [
                            ("order_id", "=", self.id),
                            ("template_id", "=", gate.mandatory_checklist_id.id),
                            ("state", "=", "passed"),
                        ]
                    )
                )
                if not passed:
                    raise UserError(
                        "Quality gate %s (%s) blocks order %s: its mandatory checklist "
                        "'%s' has no PASSED inspection for this order. Complete that "
                        "checklist first (FR-QMS-015, BRU-QMS-02)."
                        % (gate.code, gate.name, self.name, gate.mandatory_checklist_id.name)
                    )
            if gate.independence_required:
                amount = self._fix_amount_due()
                threshold = gate.independence_value_threshold or 0.0
                if threshold and amount <= threshold:
                    continue  # below the gate's risk band
                if not newest.inspected_by:
                    raise UserError(
                        "Quality gate %s (%s) requires an independent inspection for "
                        "order %s: the passing checklist names no inspector."
                        % (gate.code, gate.name, self.name)
                    )
                if self.repair_completed_by and newest.inspected_by == self.repair_completed_by:
                    raise UserError(
                        "Quality gate %s (%s) blocks order %s: the person who completed "
                        "the repair (%s) may not also pass its inspection above BDT %s."
                        % (
                            gate.code,
                            gate.name,
                            self.name,
                            self.repair_completed_by.name,
                            f"{threshold:,.0f}" if threshold else "0",
                        )
                    )
