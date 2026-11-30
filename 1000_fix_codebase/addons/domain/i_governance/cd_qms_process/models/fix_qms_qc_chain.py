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
        do. The gate now says what is missing and whose it is."""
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
        if not effective.item_ids:
            return (
                "Quality gate %s (%s) blocks order %s: its mandatory checklist '%s' (version "
                "%s) is published with NO items, so no inspection can satisfy it. OWNER - the "
                "Quality Manager (M23): start a new version of that checklist, author its "
                "inspection items and publish it; the gate follows the new version and the "
                "next QC inspection runs its items (FR-QMS-011/015, BRU-QMS-02)."
                % (self.code, self.name, order.name, effective.name, effective.version or "-")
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

    def _m23_gate_templates(self, order, checkpoint):
        """The effective templates of the active gates at ``checkpoint`` that
        apply to ``order``: blocking gates first."""
        Gate = self.env["fix.qms.gate"].sudo()
        out = self.env["fix.qms.checklist"]
        for gate in Gate.search(
            [("state", "=", "active"), ("checkpoint", "=", checkpoint)],
            order="blocking desc, sequence, id",
        ):
            template = gate._m23_effective_template()
            if template and template not in out and self._m23_template_matches(template, order):
                out |= template
        return out

    def _m23_resolve_template(self, order):
        """The template this inspection runs (A02-AUD1 M01-N1).

        An active gate's mandatory checklist first: from the repair on, the
        QC-pass gate's (the release inspection the Ready gate reads); before
        it, the job-creation gate's. A10 searched both gates in register
        order, so a release checklist ran QG-01's intake template and could
        never satisfy QG-02. A gate follows its checklist to the newest
        published version. Else the best applicability match among the
        published bench templates (most rules matched wins)."""
        if order and order.sudo().state in self._M23_PRE_REPAIR:
            checkpoints = (GATE_JOB, GATE_QC)
        else:
            checkpoints = (GATE_QC, GATE_JOB)
        for checkpoint in checkpoints:
            templates = self._m23_gate_templates(order, checkpoint)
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
        recs = super().create(vals_list)
        # A02-AUD1 M01-N1: every checklist the floor opens runs its template:
        # the gate register and the applicability rules decide WHICH one. The
        # P03 form's checklist ticks the four stages, and A10 left exactly that
        # checklist without a template, so no P03 inspection could ever satisfy
        # the QC gate. A checklist created with its own items (trusted code)
        # keeps them; one created with a template gets the template's items.
        for rec in recs.filtered(lambda r: not r.item_ids):
            if not rec.template_id:
                template = rec._m23_resolve_template(rec.order_id)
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
        the gate's mandatory checklist."""
        self.ensure_one()
        chain = gate.sudo().mandatory_checklist_id._m23_version_chain().filtered("item_ids")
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
        template has items: an item-less template seeds nothing (the gate
        names the OWNER gap instead), and with no gate M01's four stages are
        the inspection."""
        self.ensure_one()
        Checklist = self.env["fix.qc.checklist"].sudo()
        templates = self.env["fix.qms.checklist"]
        for gate in self._m23_release_gates():
            template = gate._m23_effective_template()
            if template and template.item_ids and Checklist._m23_template_matches(template, self):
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
            }
        )
