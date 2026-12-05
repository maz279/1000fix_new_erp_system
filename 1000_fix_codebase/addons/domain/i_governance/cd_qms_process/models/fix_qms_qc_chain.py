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
            problem = ""
            if template and gate.state == "active":
                # the gate follows its checklist to the newest published
                # version (A02-AUD1 M01-N1): that version is what must be ready
                problem = _template_problem(gate._m23_effective_template() or template)
            gate.readiness_warning = ("%s: %s" % (gate.code, problem)) if problem else False

    @api.model
    def m23_readiness_report(self) -> list:
        """Every active gate's readiness gap, one line each (empty = ready)."""
        gates = self.sudo().search([("state", "=", "active")])
        return [gate.readiness_warning for gate in gates if gate.readiness_warning]

    def _m23_effective_template(self):
        """The template this gate holds the floor to: the newest PUBLISHED
        version of its mandatory checklist (A02-AUD1 M01-N1). A Quality
        Manager changes a published template by publishing a new version
        (BRU-QMS-03); the gate kept pointing at the old one, so loading the
        items on a new version could never open it."""
        self.ensure_one()
        template = self.sudo().mandatory_checklist_id
        return template._m23_effective_version() if template else template

    def _m23_owner_problem(self, order) -> str:
        """Why NO inspection can satisfy this gate today, or ''. The live
        templates were published with 0 items (their item count was typed);
        every order then hit "no PASSED inspection" with nothing a user could
        do. The gate now says what is missing and whose it is.

        Merge of the ERP readiness wave (D2) and A02-AUD1 (M01-N1): a
        published template with NO items does not block here. It is a named
        readiness gap (readiness_warning, m23_readiness_report) and the four
        inspection stages stand in for its items until the Quality Manager
        publishes a version with items; only a gate with no published
        version at all can be satisfied by nobody."""
        self.ensure_one()
        template = self.sudo().mandatory_checklist_id
        if not template:
            return ""
        effective = self._m23_effective_template()
        if not effective:
            return (
                "Quality gate %s (%s) blocks order %s: its mandatory checklist '%s' has no "
                "published version, so no inspection can satisfy it. OWNER - the Quality "
                "Manager (M23): publish a version of that checklist with its items, or retire "
                "the gate (FR-QMS-011/015, BRU-QMS-02)."
                % (self.code, self.name, order.name, template.name)
            )
        return ""


class FixQmsChecklistVersionChain(models.Model):
    """A template's versions (previous_version_id) read as one chain."""

    _inherit = "fix.qms.checklist"

    def _m23_version_chain(self):
        """Every version of this checklist: its ancestors and successors."""
        self.ensure_one()
        Checklist = self.sudo().with_context(active_test=False)
        root = self.sudo()
        seen = root
        while root.previous_version_id and root.previous_version_id not in seen:
            root = root.previous_version_id
            seen |= root
        chain = root
        frontier = root
        while frontier:
            successors = Checklist.search(
                [("previous_version_id", "in", frontier.ids), ("id", "not in", chain.ids)]
            )
            chain |= successors
            frontier = successors
        return chain

    def _m23_effective_version(self):
        """The newest published version of this checklist's chain (empty when
        none is published)."""
        self.ensure_one()
        published = self._m23_version_chain().filtered(lambda t: t.state == "published")
        return published.sorted("id")[-1:]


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

    # A02-AUD1 M01-N1: the P03 inspector ticks the template's items on the
    # checklist grid. What the item IS comes from the M23 template; only its
    # result is recorded at the bench.
    _M23_TEMPLATE_FIELDS = frozenset(
        {
            "name",
            "name_bn",
            "template_item_id",
            "acceptance_criteria",
            "evidence_required",
            "reportable",
            "checklist_id",
        }
    )

    def write(self, vals):
        if not self.env.su and set(vals) & self._M23_TEMPLATE_FIELDS:
            from_template = self.filtered("template_item_id")
            if from_template:
                raise UserError(
                    "'%s' is an item of the M23 checklist template: record only its result "
                    "(Passed, Notes). The Quality Manager changes the item on a new template "
                    "version." % from_template[:1].name
                )
        return super().write(vals)

    def unlink(self):
        if not self.env.su:
            from_template = self.filtered("template_item_id")
            if from_template:
                raise UserError(
                    "'%s' is an item of the M23 checklist template the inspection runs: it "
                    "cannot be removed. Record it as not passed if it fails."
                    % from_template[:1].name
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

    def _m23_order_profile(self, order):
        """(device categories, brand, repair level) of an order, from the
        fields that exist. Round 7 (SETUP-3): the router read
        order.category_id, order.brand and order.repair_level - none of which
        a service order carries - so a device-category template was never
        selected (and an order with no device raised on order.brand). Now:
          * category: the device's type (its model's), key and label - e.g.
            "smartphone" / "Smartphone", "appliance_ac" / "Air Conditioner";
          * brand: the device's brand, else its model's;
          * repair level: the highest level of the order's workshop jobs."""
        sudo_order = order.sudo()
        device = sudo_order.device_id if "device_id" in sudo_order._fields else None
        model = device.device_model_id if device and "device_model_id" in device._fields else None
        categories = set()
        dtype = (device.device_type if device and "device_type" in device._fields else False) or (
            model.device_type if model and "device_type" in model._fields else False
        )
        if dtype:
            labels = dict(self.env["fix.device.model"]._fields["device_type"].selection or [])
            categories = {dtype.lower(), str(labels.get(dtype, dtype)).lower()}
        brand = (device.brand_id.name if device and device.brand_id else "") or (
            model.brand_id.name if model and "brand_id" in model._fields and model.brand_id else ""
        )
        level = ""
        Job = self.env.get("fix.workshop.job")
        if Job is not None and {"order_id", "repair_level"} <= set(Job._fields):
            levels = Job.sudo().search([("order_id", "=", sudo_order.id)]).mapped("repair_level")
            level = max((lv for lv in levels if lv), default="")
        return categories, brand or "", level

    def _m23_template_matches(self, template, order) -> bool:
        sudo_order = order.sudo()
        categories, brand, level = self._m23_order_profile(order)
        if template.applies_device_category:
            wanted = {
                c.strip().lower() for c in template.applies_device_category.split(",") if c.strip()
            }
            if not wanted & categories:
                return False
        if template.applies_brand and (
            template.applies_brand.strip().lower() != brand.strip().lower()
        ):
            return False
        if template.applies_repair_level not in (False, "any", level):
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
            # round 7 (SETUP-3): a service order's party is customer_id
            party_field = "customer_id" if "customer_id" in sudo_order._fields else "partner_id"
            party = sudo_order[party_field] if party_field in sudo_order._fields else None
            is_corp = bool(party and party.is_company)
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

    # the order states before the repair: a checklist made then is the intake
    # (job creation) inspection; from the repair on it is the release one
    _M23_PRE_REPAIR = (
        "draft",
        "intake",
        "diagnostic",
        "estimate_pending",
        "estimate_sent",
        "awaiting_approval",
        "approved",
    )
    # template kinds an inspection may fall back to (an internal-audit or
    # safety-walk template is never a bench checklist)
    _M23_BENCH_TYPES = ("qc", "handover")

    def _m23_gate_templates(self, checkpoint):
        """The effective templates (newest published version) of the active
        gates at ``checkpoint``, blocking gates first.

        ERP readiness D2 (30 Nov 2026): _check_qc_gate demands a gate's
        mandatory checklist whatever the order, so the inspection that answers
        the gate runs that template whatever the order too: picking it only
        when the applicability rules matched left an order the gate blocked
        with no way to satisfy it. A02-AUD1 M01-N1: a gate follows its
        checklist to the newest published version."""
        Gate = self.env["fix.qms.gate"].sudo()
        out = self.env["fix.qms.checklist"]
        for gate in Gate.search(
            [("state", "=", "active"), ("checkpoint", "=", checkpoint)],
            order="blocking desc, sequence, id",
        ):
            template = gate._m23_effective_template()
            if template and template not in out:
                out |= template
        return out

    def _m23_default_checkpoint(self, order) -> str:
        """The checkpoint an inspection answers when its creator did not say:
        before the repair the job-creation (intake) one, from the repair on
        the QC-pass (release) one (A02-AUD1 M01-N1)."""
        if order and order.sudo().state in self._M23_PRE_REPAIR:
            return GATE_JOB
        return GATE_QC

    def _m23_resolve_template(self, order, checkpoint=None):
        """The template this inspection runs.

        An active gate's mandatory checklist AT THIS INSPECTION'S CHECKPOINT
        first (ERP readiness D2: the gates of BOTH checkpoints were read in
        register order, so a QC inspection ran QG-01's job-creation template
        and QG-02 then refused Ready), else the other checkpoint's gate, else
        the best applicability match among the published bench templates
        (most rules matched wins). A gate follows its checklist to the newest
        published version (A02-AUD1 M01-N1)."""
        checkpoint = checkpoint or self._m23_default_checkpoint(order)
        other = GATE_JOB if checkpoint == GATE_QC else GATE_QC
        for point in (checkpoint, other):
            templates = self._m23_gate_templates(point)
            if templates:
                return templates[:1]
        best, best_score = None, -1
        for template in self._m23_candidate_templates().filtered(
            lambda t: t.checklist_type in self._M23_BENCH_TYPES
        ):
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
        # the checkpoint the creator did not name follows the order's stage:
        # intake before the repair, release from the repair on (M01-N1)
        Order = self.env[self._fields["order_id"].comodel_name]
        for vals in vals_list:
            if not vals.get("checkpoint") and vals.get("order_id"):
                vals["checkpoint"] = self._m23_default_checkpoint(Order.browse(vals["order_id"]))
        recs = super().create(vals_list)
        # ERP readiness D2 + A02-AUD1 M01-N1: an inspection at a checkpoint
        # whose active gate names a mandatory template ALWAYS runs that
        # template, ticked stages or not: the gate demands exactly that
        # template, and the workspace QC form (which ticks the stages) could
        # otherwise never satisfy it. Its items are copied in for the
        # inspector to record. Without such a gate, a checklist born with
        # NEITHER items NOR ticked stages runs the register's / applicability
        # rules' template (A1-F02); a stage-based checklist keeps its stages
        # as its items. A checklist created with its own items (trusted code)
        # keeps them; one created with a template gets the template's items.
        stage_fields = (
            "visual_inspection_passed",
            "functional_test_passed",
            "safety_electrical_passed",
            "cleaning_sanitization_passed",
        )
        for rec in recs.filtered(lambda r: not r.item_ids):
            if not rec.template_id:
                template = rec._m23_gate_templates(rec.checkpoint)[:1]
                if not template and not any(rec[name] for name in stage_fields):
                    template = rec._m23_resolve_template(rec.order_id, rec.checkpoint)
                if not template:
                    continue
                rec._guarded().write({"template_id": template.id})
            rec._m23_materialise_items()
        return recs

    def _m23_assert_template_covered(self) -> None:
        """A checklist that names a template with items runs ALL of them: a
        template stamped onto a checklist with other items passed the gate on
        whatever was typed (A02-AUD1 p05 path C)."""
        for rec in self:
            template = rec.sudo().template_id
            if not template or not template.item_ids:
                continue
            missing = template.item_ids - rec.sudo().item_ids.mapped("template_item_id")
            if missing:
                raise UserError(
                    "QC checklist of %s runs the template '%s' but lacks its item(s) %s. "
                    "Start a new QC checklist: it is opened with every item of the template."
                    % (
                        rec.order_id.name,
                        template.name,
                        ", ".join("'%s'" % name for name in missing.mapped("name")),
                    )
                )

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
        self._m23_assert_template_covered()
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

    def _m23_release_gates(self):
        return (
            self.env["fix.qms.gate"]
            .sudo()
            .search(
                [("state", "=", "active"), ("checkpoint", "=", GATE_QC), ("blocking", "=", True)]
            )
        )

    def _m23_gate_passed(self, gate) -> bool:
        """A PASSED inspection of this QC round ran a version (with items) of
        the gate's mandatory checklist, or, while the newest published
        version has no items, that version on the four stages (ERP readiness
        D2: a readiness gap, not a dead form)."""
        self.ensure_one()
        chain = gate.sudo().mandatory_checklist_id._m23_version_chain().filtered("item_ids")
        effective = gate._m23_effective_template()
        if effective and not effective.item_ids:
            chain |= effective
        current = self.qc_round
        return bool(
            self.sudo().qc_checklist_ids.filtered(
                lambda c: c.state == "passed"
                and c.template_id in chain
                and (not current or c.qc_round == current)
            )
        )

    def _check_qc_gate(self) -> None:
        super()._check_qc_gate()
        gates = self._m23_release_gates()
        if not gates:
            return
        newest = self._fix_release_checklist()
        for gate in gates:
            if gate.mandatory_checklist_id:
                # A02-AUD1 M01-N1: an item-less (or unpublished) mandatory
                # template can be satisfied by nobody: say so, and whose it is
                problem = gate._m23_owner_problem(self)
                if problem:
                    raise UserError(problem)
                if not self._m23_gate_passed(gate):
                    raise UserError(
                        "Quality gate %s (%s) blocks order %s: its mandatory checklist "
                        "'%s' has no PASSED inspection for this QC round. Complete the QC "
                        "checklist that runs its items (Service Orders > QC Checkpoints) "
                        "first (FR-QMS-015, BRU-QMS-02)."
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

    # ------------------------------------------------------------------
    # A02-AUD1 M01-N1 / M31-N1: the release inspection is opened for the
    # floor when the order enters QC Pending, with the gate's items loaded,
    # so the P03 inspector and the workshop bench tick the same checklist.
    # ------------------------------------------------------------------
    def _on_state_change(self, new_state: str, old_state: str) -> None:
        super()._on_state_change(new_state, old_state)
        if new_state == "qc_pending":
            self._m23_open_release_checklist()

    def _m23_open_release_checklist(self):
        """The order's open inspection that runs the QC gate's template:
        reused when one is open, else created. Only when a blocking QC gate's
        template has items: an item-less template seeds nothing (its
        readiness warning names the gap and the inspector's stage checklist
        stands in), and with no gate M01's four stages are the inspection.
        The gate's template runs whatever the order (ERP readiness D2: the
        gate demands it whatever the order)."""
        self.ensure_one()
        Checklist = self.env["fix.qc.checklist"].sudo()
        templates = self.env["fix.qms.checklist"]
        for gate in self._m23_release_gates():
            template = gate._m23_effective_template()
            if template and template.item_ids:
                templates |= template
        if not templates:
            return Checklist
        template = templates[:1]
        open_one = self.sudo().qc_checklist_ids.filtered(
            lambda c: c.state in ("pending", "in_progress") and c.template_id == template
        )
        if open_one:
            return open_one.sorted("id")[-1:]
        order = self.sudo()
        return Checklist.create(
            {
                "order_id": order.id,
                "company_id": order.company_id.id or self.env.company.id,
                "operating_unit_id": order.operating_unit_id.id or False,
                "template_id": template.id,
                "checkpoint": GATE_QC,
            }
        )
